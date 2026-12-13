from __future__ import annotations

import uuid
from typing import Any

from .clock import CLASSROOM_NOW
from .infrastructure.dependencies import AppDependencies
from .models import Candidate, SearchFilters
from .rules.availability import availability
from .rules.constraints import check_constraints
from .schemas import (
    DiscoveryRequest,
    DiscoveryResponse,
    DiscoveryStatus,
    EligibilityStatus,
    Recommendation,
)
from .search.retrieval import search
from .understanding.request_reading import read_request
from .validation import validate_recommendations


def _build_filters(request: DiscoveryRequest, deps: AppDependencies) -> SearchFilters:
    fallback = SearchFilters(
        topic=request.query.strip(),
        opportunity_types=list(request.constraints.opportunity_types or []),
        cities=list(request.constraints.location_preference or []),
        delivery_modes=list(request.constraints.delivery_modes or []),
        available_from=request.constraints.available_from,
        available_to=request.constraints.available_to,
        max_budget_sar=request.constraints.max_budget_sar,
        max_duration_days=request.constraints.max_duration_days,
    )

    model_client = deps.extras.get("model_client") if isinstance(deps.extras, dict) else None
    api_key = getattr(deps.settings, "openrouter_api_key", None)
    if model_client is None and not api_key:
        return fallback

    try:
        if model_client is None:
            from .llm.client import ModelClient

            model_name = getattr(deps.settings, "fursah_model", None) or getattr(
                deps.settings, "model_name", "openai/gpt-4o-mini"
            )
            timeout = float(getattr(deps.settings, "request_timeout_seconds", 30.0) or 30.0)
            model_client = ModelClient(api_key=str(api_key), model=str(model_name), timeout_seconds=timeout)

        return read_request(
            query=request.query,
            profile=request.profile,
            form=request.constraints,
            model=model_client,
            resolution=request.constraint_resolution,
        )
    except Exception:
        return fallback


def _deadline_str(opp: Any) -> str | None:
    val = opp.value("deadline_instant") or opp.value("deadline_date")
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _to_recommendation(cand: Candidate) -> Recommendation:
    opp = cand.opportunity
    title = str(opp.value("title") or opp.opportunity_id)
    opp_type = opp.value("opportunity_type")
    city = opp.value("city")
    delivery_mode = opp.value("delivery_mode")
    deadline = _deadline_str(opp)
    sids = list(opp.source_ids) or ["unknown"]

    is_uncertain = (cand.availability.can_register is None) or (cand.constraints.verdict == "unknown")
    elig_status = EligibilityStatus.UNCERTAIN if is_uncertain else EligibilityStatus.CONFIRMED

    caveats: list[str] = []
    if cand.availability.can_register is None:
        caveats.append(cand.availability.reason)
    if cand.constraints.unknowns:
        caveats.append(f"بعض التفاصيل غير مذكورة بوضوح: {', '.join(cand.constraints.unknowns)}")

    reason_parts = [cand.availability.reason]
    if cand.constraints.reasons:
        reason_parts.extend(cand.constraints.reasons)
    elif cand.constraints.verdict == "fits":
        reason_parts.append("مطابق للقيود والملف الشخصي.")

    return Recommendation(
        opportunity_id=opp.opportunity_id,
        title=title,
        opportunity_type=str(opp_type) if opp_type is not None else None,
        location=str(city) if city is not None else None,
        delivery_mode=str(delivery_mode) if delivery_mode is not None else None,
        deadline=deadline,
        application_status=cand.availability.state,
        eligibility_status=elig_status,
        reason=" ".join(p for p in reason_parts if p),
        caveats=caveats,
        source_ids=sids,
        relevance_score=min(max(float(cand.score), 0.0), 100.0),
    )


async def discover(request: DiscoveryRequest, deps: AppDependencies) -> DiscoveryResponse:
    req_id = request.request_id or str(uuid.uuid4())
    if not deps.repository or not deps.repository.is_ready():
        return DiscoveryResponse(
            request_id=req_id,
            status=DiscoveryStatus.NO_MATCH,
            message="سجل الفرص غير جاهز حالياً.",
            recommendations=[],
        )

    now = deps.now or CLASSROOM_NOW
    filters = _build_filters(request, deps)

    eligible_candidates: list[Candidate] = []
    for opp in deps.repository.all():
        avail = availability(opp, now)
        if avail.can_register is False:
            continue

        cons = check_constraints(opp, filters, request.profile)
        if cons.verdict == "fails":
            continue
        if filters.max_budget_sar is not None and "fee_sar" in cons.unknowns:
            continue

        eligible_candidates.append(
            Candidate(
                opportunity=opp,
                availability=avail,
                constraints=cons,
                score=0.0,
            )
        )

    if not eligible_candidates:
        return DiscoveryResponse(
            request_id=req_id,
            status=DiscoveryStatus.NO_MATCH,
            message="لم يتم العثور على فرص مطابقة لطلبك الحالي.",
            recommendations=[],
        )

    ranked = search(filters.topic, eligible_candidates, top_k=10)
    if not ranked:
        return DiscoveryResponse(
            request_id=req_id,
            status=DiscoveryStatus.NO_MATCH,
            message="لم يتم العثور على فرص مطابقة لطلبك الحالي.",
            recommendations=[],
        )

    ranked.sort(
        key=lambda c: (
            -float(c.score),
            0 if c.constraints.verdict == "fits" else 1,
            0 if c.availability.state == "open" else 1,
        )
    )
    selected = ranked[:3]
    recs = [_to_recommendation(c) for c in selected]
    try:
        recs = validate_recommendations(recs, selected)
    except Exception:
        pass

    return DiscoveryResponse(
        request_id=req_id,
        status=DiscoveryStatus.OK,
        message=f"تم العثور على {len(recs)} فرصة مناسبة.",
        recommendations=recs,
    )


def application_is_ready(deps: AppDependencies) -> bool:
    return bool(deps.repository and deps.repository.is_ready())