from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
from typing import Any

from .models import Announcement, Fact, Opportunity
from .rules.availability import availability
from .schemas import OpportunityDetailsResponse

_DATE_FIELDS = {"start_date", "end_date", "registration_opens_date", "deadline_date"}
_DATETIME_FIELDS = {"deadline_instant"}


def _coerce_fact_value(field_name: str, val: Any) -> Any:
    if isinstance(val, str) and val.strip():
        s = val.strip()
        if field_name in _DATETIME_FIELDS:
            try:
                return datetime.fromisoformat(s)
            except ValueError:
                return val
        if field_name in _DATE_FIELDS:
            try:
                return date.fromisoformat(s[:10])
            except ValueError:
                return val
    return val


def _to_iso_or_str(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, (date, datetime)):
        return val.isoformat()
    return str(val)


def _deserialize_opportunity(payload: dict) -> Opportunity:
    announcements = [
        Announcement(
            source_id=a["source_id"],
            published_at=datetime.fromisoformat(a["published_at"]),
            content=a["content"],
            facts={
                k: Fact(value=_coerce_fact_value(k, v["value"]), quote=v["quote"])
                for k, v in a.get("facts", {}).items()
            },
            warnings=list(a.get("warnings", [])),
        )
        for a in payload.get("announcements", [])
    ]
    return Opportunity(
        opportunity_id=payload["opportunity_id"],
        source_ids=list(payload.get("source_ids", [])),
        announcements=announcements,
        facts={
            k: Fact(value=_coerce_fact_value(k, v["value"]), quote=v["quote"])
            for k, v in payload.get("facts", {}).items()
        },
        conflicts=set(payload.get("conflicts", [])),
        conflict_values={
            k: [_coerce_fact_value(k, item) for item in v]
            for k, v in payload.get("conflict_values", {}).items()
        },
        warnings=list(payload.get("warnings", [])),
    )


class OpportunityRepository:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self._ready = False
        self._opportunities: list[Opportunity] = []
        self._by_id: dict[str, Opportunity] = {}
        self._skipped: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        store_file = self.data_dir / "prepared" / "store.json"
        if not store_file.exists():
            self._ready = False
            return
        try:
            data = json.loads(store_file.read_text(encoding="utf-8"))
            opps = [_deserialize_opportunity(item) for item in data.get("opportunities", [])]
            self._opportunities = opps
            self._by_id = {o.opportunity_id: o for o in opps}
            self._skipped = dict(data.get("skipped", {}))
            self._ready = True
        except Exception:
            self._ready = False
            self._opportunities = []
            self._by_id = {}
            self._skipped = {}

    def is_ready(self) -> bool:
        return self._ready

    def all(self) -> list[Opportunity]:
        return list(self._opportunities)

    def skipped(self) -> dict[str, str]:
        return dict(self._skipped)

    def get(self, opportunity_id: str) -> Opportunity | None:
        return self._by_id.get(opportunity_id)

    def get_details(
        self, opportunity_id: str, now: datetime
    ) -> OpportunityDetailsResponse | None:
        opp = self.get(opportunity_id)
        if opp is None:
            return None

        title = str(opp.value("title") or opp.opportunity_id)
        opp_type = opp.value("opportunity_type")
        city = opp.value("city")
        delivery_mode = opp.value("delivery_mode")
        start_date = _to_iso_or_str(opp.value("start_date"))
        end_date = _to_iso_or_str(opp.value("end_date"))
        deadline = _to_iso_or_str(opp.value("deadline_instant") or opp.value("deadline_date"))
        fee = opp.value("fee_sar")
        app_url = opp.value("application_url")
        avail_state = availability(opp, now).state

        warnings = list(opp.warnings)
        for field_name in sorted(opp.conflicts):
            vals = opp.conflict_values.get(field_name)
            if vals:
                warnings.append(f"تضارب في حقل {field_name} بين المصادر: {vals}")
            else:
                warnings.append(f"تضارب في حقل {field_name} بين المصادر.")

        return OpportunityDetailsResponse(
            opportunity_id=opp.opportunity_id,
            canonical_id=opp.opportunity_id,
            title=title,
            opportunity_type=str(opp_type) if opp_type is not None else None,
            location=str(city) if city is not None else None,
            delivery_mode=str(delivery_mode) if delivery_mode is not None else None,
            start_date=start_date,
            end_date=end_date,
            application_url=str(app_url) if app_url is not None else None,
            deadline=deadline,
            application_status=avail_state,
            cost=float(fee) if isinstance(fee, (int, float)) else None,
            source_ids=list(opp.source_ids),
            last_verified_at=now.isoformat(),
            data_warnings=warnings,
        )