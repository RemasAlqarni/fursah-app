from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from .models import Announcement, Fact, Opportunity
from .schemas import OpportunityDetailsResponse


def _deserialize_opportunity(payload: dict) -> Opportunity:
    announcements = [
        Announcement(
            source_id=a["source_id"],
            published_at=datetime.fromisoformat(a["published_at"]),
            content=a["content"],
            facts={
                k: Fact(value=v["value"], quote=v["quote"])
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
            k: Fact(value=v["value"], quote=v["quote"])
            for k, v in payload.get("facts", {}).items()
        },
        conflicts=set(payload.get("conflicts", [])),
        conflict_values={k: list(v) for k, v in payload.get("conflict_values", {}).items()},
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
        deadline = opp.value("deadline_date") or opp.value("deadline_instant")
        fee = opp.value("fee_sar")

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
            deadline=str(deadline) if deadline is not None else None,
            application_status=str(opp.value("registration_status") or "unknown"),
            cost=float(fee) if isinstance(fee, (int, float)) else None,
            source_ids=list(opp.source_ids),
            last_verified_at=now.isoformat(),
            data_warnings=warnings,
        )