from __future__ import annotations

from datetime import date
from typing import Any

from ..models import ConstraintResult, Opportunity, SearchFilters
from ..schemas import UserProfile


def _norm(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).strip().lower().split())


def _is_conflict(opp: Opportunity, field_name: str) -> bool:
    return field_name in getattr(opp, "conflicts", set())


def _to_date(val: Any) -> date | None:
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            return None
    return None


def _city_matches(opp_city: str, wanted_cities: set[str]) -> bool:
    if not opp_city or not wanted_cities:
        return False
    if opp_city in wanted_cities:
        return True
    for w in wanted_cities:
        if opp_city in w or w in opp_city:
            return True
        if ("مكة" in opp_city and "مكة" in w) or ("المدينة" in opp_city and "المدينة" in w):
            return True
    return False


def check_constraints(
    opportunity: Opportunity,
    filters: SearchFilters,
    profile: UserProfile,
) -> ConstraintResult:
    reasons: list[str] = []
    unknowns: list[str] = []
    missing_profile_fields: list[str] = []

    opp_type = opportunity.value("opportunity_type")
    city = opportunity.value("city")
    delivery_mode = opportunity.value("delivery_mode")
    phys_req = opportunity.value("physical_attendance_required")
    remote_ok = opportunity.value("remote_participation_allowed")
    start_dt = _to_date(opportunity.value("start_date"))
    end_dt = _to_date(opportunity.value("end_date"))
    duration = opportunity.value("duration_days")
    fee = opportunity.value("fee_sar")
    req_skills = opportunity.value("required_skills")

    if filters.opportunity_types:
        if _is_conflict(opportunity, "opportunity_type") or opp_type is None:
            unknowns.append("opportunity_type")
        elif str(opp_type) not in filters.opportunity_types:
            reasons.append("opportunity_type does not match requested types")

    if filters.excluded_types:
        if opp_type is not None and str(opp_type) in filters.excluded_types:
            reasons.append("opportunity_type is excluded")

    if filters.delivery_modes:
        if _is_conflict(opportunity, "delivery_mode") or delivery_mode is None:
            unknowns.append("delivery_mode")
        elif str(delivery_mode) not in filters.delivery_modes:
            reasons.append("delivery_mode does not match requested modes")

    if filters.cities:
        wanted_cities = {_norm(c) for c in filters.cities if _norm(c)}
        mode_norm = _norm(delivery_mode)
        can_join_remotely = (mode_norm == "online") or (
            remote_ok is True and phys_req is not True
        )
        if not can_join_remotely:
            if _is_conflict(opportunity, "city") or city is None or not _norm(city):
                unknowns.append("city")
            elif not _city_matches(_norm(city), wanted_cities):
                reasons.append("city does not match requested cities")

    if filters.available_from is not None:
        if _is_conflict(opportunity, "start_date") or start_dt is None:
            unknowns.append("start_date")
        elif start_dt < filters.available_from:
            reasons.append("start_date is earlier than available_from")

    if filters.available_to is not None:
        if _is_conflict(opportunity, "end_date") or end_dt is None:
            unknowns.append("end_date")
        elif end_dt > filters.available_to:
            reasons.append("end_date is later than available_to")

    if filters.max_budget_sar is not None:
        if _is_conflict(opportunity, "fee_sar") or fee is None:
            reasons.append("fee_sar is unknown while max_budget_sar is requested")
        elif isinstance(fee, (int, float)) and float(fee) > float(filters.max_budget_sar):
            reasons.append("fee_sar exceeds max_budget_sar")

    if filters.max_duration_days is not None:
        if _is_conflict(opportunity, "duration_days") or duration is None:
            unknowns.append("duration_days")
        elif isinstance(duration, (int, float)) and duration > filters.max_duration_days:
            reasons.append("duration_days exceeds max_duration_days")

    if req_skills is None:
        if _is_conflict(opportunity, "required_skills") or (profile.skills and len(profile.skills) > 0):
            unknowns.append("required_skills")
    elif isinstance(req_skills, list) and len(req_skills) > 0:
        if profile.skills is None:
            missing_profile_fields.append("skills")
            unknowns.append("required_skills")
        else:
            user_skill_names = {_norm(s.name) for s in profile.skills}
            missing_req = [
                str(sk) for sk in req_skills if _norm(sk) not in user_skill_names
            ]
            if missing_req:
                reasons.append(f"missing required skills: {', '.join(missing_req)}")

    dedup_reasons = list(dict.fromkeys(reasons))
    dedup_unknowns = list(dict.fromkeys(unknowns))
    dedup_missing_profile = list(dict.fromkeys(missing_profile_fields))

    if dedup_reasons:
        verdict = "fails"
    elif dedup_unknowns:
        verdict = "unknown"
    else:
        verdict = "fits"

    return ConstraintResult(
        verdict=verdict,
        reasons=dedup_reasons,
        unknowns=dedup_unknowns,
        missing_profile_fields=dedup_missing_profile,
    )