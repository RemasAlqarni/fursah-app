from __future__ import annotations

import uuid
from typing import Any

from .infrastructure.dependencies import AppDependencies
from .schemas import (
    DiscoveryRequest,
    DiscoveryResponse,
    DiscoveryStatus,
    EligibilityStatus,
    Recommendation,
)


def _match_score(opp: Any, request: DiscoveryRequest) -> tuple[bool, float]:
    opp_type = opp.value("opportunity_type")
    city = opp.value("city")
    fee = opp.value("fee_sar")

    if request.constraints.opportunity_types:
        if not opp_type or str(opp_type) not in request.constraints.opportunity_types:
            return False, 0.0

    if request.constraints.location_preference:
        prefs = [p.strip().lower() for p in request.constraints.location_preference if p.strip()]
        city_str = str(city).strip().lower() if city is not None else ""
        if prefs and not any(p in city_str or city_str in p for p in prefs if city_str):
            return False, 0.0

    if request.constraints.max_budget_sar is not None and isinstance(fee, (int, float)):
        if float(fee) > float(request.constraints.max_budget_sar):
            return False, 0.0

    score = 50.0
    q_terms = [t.lower() for t in request.query.split() if len(t) > 2]
    haystack = f"{opp.value('title') or ''} {city or ''} {opp_type or ''}".lower()
    for term in q_terms:
        if term in haystack:
            score += 10.0
    return True, min(score, 100.0)


async def discover(request: DiscoveryRequest, deps: AppDependencies) -> DiscoveryResponse:
    req_id = request.request_id or str(uuid.uuid4())
    opps = deps.repository.all() if deps.repository.is_ready() else []

    scored: list[tuple[float, Any]] = []
    for opp in opps:
        ok, score = _match_score(opp, request)
        if ok:
            scored.append((score, opp))

    scored.sort(key=lambda item: item[0], reverse=True)
    top_opps = [opp for _, opp in scored[:3]]

    if not top_opps:
        return DiscoveryResponse(
            request_id=req_id,
            status=DiscoveryStatus.NO_MATCH,
            message="لم يتم العثور على فرص مطابقة لطلبك الحالي.",
            recommendations=[],
        )

    recs: list[Recommendation] = []
    for opp in top_opps:
        title = str(opp.value("title") or opp.opportunity_id)
        opp_type = opp.value("opportunity_type")
        city = opp.value("city")
        delivery_mode = opp.value("delivery_mode")
        deadline = opp.value("deadline_date") or opp.value("deadline_instant")
        status_val = opp.value("registration_status")
        sids = list(opp.source_ids) or ["unknown"]

        recs.append(
            Recommendation(
                opportunity_id=opp.opportunity_id,
                title=title,
                opportunity_type=str(opp_type) if opp_type is not None else None,
                location=str(city) if city is not None else None,
                delivery_mode=str(delivery_mode) if delivery_mode is not None else None,
                deadline=str(deadline) if deadline is not None else None,
                application_status=str(status_val) if status_val is not None else None,
                eligibility_status=EligibilityStatus.UNCERTAIN,
                reason="مطابقة مبدئية للبيانات المتاحة في السجل.",
                caveats=[],
                source_ids=sids,
                relevance_score=70.0,
            )
        )

    return DiscoveryResponse(
        request_id=req_id,
        status=DiscoveryStatus.OK,
        message=f"تم العثور على {len(recs)} فرصة مناسبة.",
        recommendations=recs,
    )


def application_is_ready(deps: AppDependencies) -> bool:
    return bool(deps.repository and deps.repository.is_ready())
