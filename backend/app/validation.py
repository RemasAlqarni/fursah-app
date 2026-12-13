from __future__ import annotations

from typing import Iterable

from .infrastructure.errors import EvidenceValidationError
from .models import Candidate
from .schemas import EligibilityStatus, Recommendation


def _expected_deadline(cand: Candidate) -> str | None:
    opp = cand.opportunity
    val = opp.value("deadline_instant") or opp.value("deadline_date")
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _expected_str(cand: Candidate, key: str) -> str | None:
    val = cand.opportunity.value(key)
    if val is None:
        return None
    return str(val)


def validate_recommendations(
    recommendations: list[Recommendation],
    candidates: Iterable[Candidate],
) -> list[Recommendation]:
    cand_by_id: dict[str, Candidate] = {
        c.opportunity.opportunity_id: c for c in candidates
    }

    if len(recommendations) > 3:
        raise EvidenceValidationError(
            f"too many recommendations ({len(recommendations)}); maximum allowed is 3"
        )

    seen_ids: set[str] = set()
    for rec in recommendations:
        oid = rec.opportunity_id
        if oid in seen_ids:
            raise EvidenceValidationError(
                f"{oid}: duplicate opportunity_id in recommendations"
            )
        seen_ids.add(oid)

        cand = cand_by_id.get(oid)
        if cand is None:
            raise EvidenceValidationError(
                f"{oid}: opportunity_id does not match any candidate"
            )

        allowed_sources = set(cand.opportunity.source_ids)
        if not rec.source_ids or not set(rec.source_ids) <= allowed_sources:
            raise EvidenceValidationError(
                f"{oid}: source_ids {rec.source_ids} are not backed by candidate sources {sorted(allowed_sources)}"
            )

        exp_title = _expected_str(cand, "title")
        if rec.title != exp_title:
            raise EvidenceValidationError(
                f"{oid}: title {rec.title!r} does not match expected {exp_title!r}"
            )

        exp_location = _expected_str(cand, "city")
        if rec.location != exp_location:
            raise EvidenceValidationError(
                f"{oid}: location {rec.location!r} does not match expected {exp_location!r}"
            )

        exp_mode = _expected_str(cand, "delivery_mode")
        if rec.delivery_mode != exp_mode:
            raise EvidenceValidationError(
                f"{oid}: delivery_mode {rec.delivery_mode!r} does not match expected {exp_mode!r}"
            )

        exp_deadline = _expected_deadline(cand)
        if rec.deadline != exp_deadline:
            raise EvidenceValidationError(
                f"{oid}: deadline {rec.deadline!r} does not match expected {exp_deadline!r}"
            )

        can_reg = cand.availability.can_register
        if can_reg is False:
            raise EvidenceValidationError(
                f"{oid}: availability state {cand.availability.state!r} cannot be recommended"
            )
        if can_reg is None:
            has_caveat = any(isinstance(c, str) and c.strip() for c in rec.caveats)
            if rec.eligibility_status != EligibilityStatus.UNCERTAIN or not has_caveat:
                raise EvidenceValidationError(
                    f"{oid}: uncertain availability requires eligibility_status='uncertain' and non-empty caveats"
                )

    return list(recommendations)
