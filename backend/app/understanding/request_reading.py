from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from ..infrastructure.errors import InvalidModelOutputError
from ..models import SearchFilters
from ..schemas import SearchConstraints, UserProfile

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "topic": {"type": "string"},
        "opportunity_types": {"type": "array", "items": {"type": "string"}},
        "cities": {"type": "array", "items": {"type": "string"}},
        "delivery_modes": {"type": "array", "items": {"type": "string"}},
        "max_budget_sar": {"type": ["number", "null"]},
        "max_duration_days": {"type": ["integer", "null"]},
        "available_from": {"type": ["string", "null"]},
        "available_to": {"type": ["string", "null"]},
    },
    "required": ["topic"],
}


def _load_allowed_cities() -> set[str]:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "data" / "profile-options.json"
        if candidate.is_file():
            raw = json.loads(candidate.read_text(encoding="utf-8"))
            cities = raw.get("CITIES") or raw.get("cities") or []
            return {str(c).strip() for c in cities if str(c).strip()}
    return set()


_ALLOWED_CITIES = _load_allowed_cities()


def _parse_date(val: Any) -> date | None:
    if val is None:
        return None
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError as exc:
            raise InvalidModelOutputError(f"invalid date value: {val!r}") from exc
    raise InvalidModelOutputError(f"unexpected date type: {type(val).__name__}")


def _parse_payload(raw_text: Any) -> dict[str, Any]:
    if isinstance(raw_text, dict):
        data = raw_text
    elif isinstance(raw_text, str):
        text = raw_text.strip()
        if not text:
            raise InvalidModelOutputError("empty model response")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise InvalidModelOutputError(f"model output is not valid JSON: {exc}") from exc
    else:
        raise InvalidModelOutputError("unsupported model response type")

    if not isinstance(data, dict):
        raise InvalidModelOutputError("model output must be a JSON object")

    for req_key in ("topic", "opportunity_types", "cities", "delivery_modes", "max_budget_sar", "max_duration_days", "available_from", "available_to"):
        if req_key not in data:
            raise InvalidModelOutputError(f"missing required key: {req_key}")

    if not isinstance(data["topic"], str):
        raise InvalidModelOutputError("topic must be a string")

    for list_key in ("opportunity_types", "cities", "delivery_modes"):
        val = data[list_key]
        if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
            raise InvalidModelOutputError(f"{list_key} must be a list of strings")

    budget = data["max_budget_sar"]
    if budget is not None and (isinstance(budget, bool) or not isinstance(budget, (int, float))):
        raise InvalidModelOutputError("max_budget_sar must be a number or null")

    duration = data["max_duration_days"]
    if duration is not None and (isinstance(duration, bool) or not isinstance(duration, int)):
        raise InvalidModelOutputError("max_duration_days must be an integer or null")

    if _ALLOWED_CITIES:
        for c in data["cities"]:
            if c.strip() not in _ALLOWED_CITIES:
                raise InvalidModelOutputError(f"unknown city not in catalog: {c!r}")

    return data


def _merge_list_field(
    field_name: str,
    query_vals: list[str],
    form_vals: list[str] | None,
    resolution: str | None,
    conflicts: list[str],
) -> list[str]:
    q_clean = [v.strip() for v in (query_vals or []) if v and v.strip()]
    f_clean = [v.strip() for v in (form_vals or []) if v and v.strip()]

    if not q_clean and not f_clean:
        return []
    if q_clean and not f_clean:
        return q_clean
    if f_clean and not q_clean:
        return f_clean
    if set(q_clean) == set(f_clean):
        return q_clean

    if resolution == "query":
        return q_clean
    if resolution == "profile":
        return f_clean

    conflicts.append(field_name)
    return q_clean


def _merge_scalar_field(
    field_name: str,
    query_val: Any,
    form_val: Any,
    resolution: str | None,
    conflicts: list[str],
) -> Any:
    if query_val is None and form_val is None:
        return None
    if query_val is not None and form_val is None:
        return query_val
    if form_val is not None and query_val is None:
        return form_val
    if query_val == form_val:
        return query_val

    if resolution == "query":
        return query_val
    if resolution == "profile":
        return form_val

    conflicts.append(field_name)
    return query_val


def _build_readable(filters: SearchFilters) -> list[str]:
    lines: list[str] = []
    if filters.topic:
        lines.append(f"topic: {filters.topic}")
    if filters.opportunity_types:
        lines.append(f"types: {', '.join(filters.opportunity_types)}")
    if filters.delivery_modes:
        lines.append(f"modes: {', '.join(filters.delivery_modes)}")
    if filters.cities:
        lines.append(f"cities: {', '.join(filters.cities)}")
    if filters.max_budget_sar is not None:
        lines.append(f"max_budget_sar: {filters.max_budget_sar}")
    if filters.max_duration_days is not None:
        lines.append(f"max_duration_days: {filters.max_duration_days}")
    if filters.available_from is not None:
        lines.append(f"available_from: {filters.available_from.isoformat()}")
    if filters.available_to is not None:
        lines.append(f"available_to: {filters.available_to.isoformat()}")
    return lines


def read_request(
    query: str,
    profile: UserProfile | None,
    form: SearchConstraints | None,
    model: Any,
    resolution: str | None = None,
) -> SearchFilters:
    form_obj = form or SearchConstraints()
    messages = [
        {
            "role": "system",
            "content": "Extract structured search filters from the user query into the provided JSON schema.",
        },
        {
            "role": "user",
            "content": query,
        },
    ]

    raw_response = model.complete(messages, response_schema=_SCHEMA)
    parsed = _parse_payload(raw_response)

    conflicts: list[str] = []
    topic = parsed["topic"].strip() or query.strip()

    opportunity_types = _merge_list_field(
        "opportunity_types",
        parsed["opportunity_types"],
        form_obj.opportunity_types,
        resolution,
        conflicts,
    )
    delivery_modes = _merge_list_field(
        "delivery_modes",
        parsed["delivery_modes"],
        form_obj.delivery_modes,
        resolution,
        conflicts,
    )
    cities = _merge_list_field(
        "cities",
        parsed["cities"],
        form_obj.location_preference,
        resolution,
        conflicts,
    )

    max_budget_sar = _merge_scalar_field(
        "max_budget_sar",
        parsed["max_budget_sar"],
        form_obj.max_budget_sar,
        resolution,
        conflicts,
    )
    max_duration_days = _merge_scalar_field(
        "max_duration_days",
        parsed["max_duration_days"],
        form_obj.max_duration_days,
        resolution,
        conflicts,
    )
    available_from = _merge_scalar_field(
        "available_from",
        _parse_date(parsed["available_from"]),
        form_obj.available_from,
        resolution,
        conflicts,
    )
    available_to = _merge_scalar_field(
        "available_to",
        _parse_date(parsed["available_to"]),
        form_obj.available_to,
        resolution,
        conflicts,
    )

    filters = SearchFilters(
        topic=topic,
        opportunity_types=opportunity_types,
        excluded_types=list(getattr(form_obj, 'excluded_types', None) or []),
        cities=cities,
        delivery_modes=delivery_modes,
        available_from=available_from,
        available_to=available_to,
        max_budget_sar=max_budget_sar,
        max_duration_days=max_duration_days,
        conflicts=conflicts,
    )
    filters.readable = _build_readable(filters)
    return filters


