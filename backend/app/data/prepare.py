from __future__ import annotations

import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
from typing import Any

from ..infrastructure.config import get_settings
from ..models import Announcement, Opportunity, RawAnnouncement
from .extraction import extract_announcement
from .grouping import group_announcements


def _json_safe(val: Any) -> Any:
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, dict):
        return {k: _json_safe(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_json_safe(x) for x in val]
    return val


def _parse_published_at(raw_value: str | None) -> datetime:
    if not raw_value:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    cleaned = raw_value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(raw_value.strip(), fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return datetime.fromtimestamp(0, tz=timezone.utc)


def _serialize_opportunity(opp: Opportunity) -> dict[str, Any]:
    return {
        "opportunity_id": opp.opportunity_id,
        "source_ids": list(opp.source_ids),
        "announcements": [
            {
                "source_id": ann.source_id,
                "published_at": _json_safe(ann.published_at),
                "content": ann.content,
                "facts": {
                    k: {"value": _json_safe(v.value), "quote": v.quote}
                    for k, v in ann.facts.items()
                },
                "warnings": list(ann.warnings),
            }
            for ann in opp.announcements
        ],
        "facts": {
            k: {"value": _json_safe(v.value), "quote": v.quote}
            for k, v in opp.facts.items()
        },
        "conflicts": sorted(opp.conflicts),
        "conflict_values": {k: _json_safe(list(v)) for k, v in opp.conflict_values.items()},
        "warnings": list(opp.warnings),
    }


def prepare(raw_csv: Path, out_dir: Path) -> None:
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    raw_items: list[RawAnnouncement] = []
    with Path(raw_csv).open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader):
            source_id = str(row.get("source_id") or row.get("id") or f"row-{idx}").strip()
            content = row.get("content") if row.get("content") is not None else ""
            raw_items.append(
                RawAnnouncement(
                    source_id=source_id,
                    source_type=str(row.get("source_type") or "unknown"),
                    source_name=str(row.get("source_name") or "unknown"),
                    published_at=str(row.get("published_at") or ""),
                    content=content,
                )
            )

    announcements: list[Announcement] = []
    skipped: dict[str, str] = {}

    for item in raw_items:
        try:
            ann = extract_announcement(item)
            announcements.append(ann)
        except NotImplementedError:
            announcements.append(
                Announcement(
                    source_id=item.source_id,
                    published_at=_parse_published_at(item.published_at),
                    content=item.content,
                    facts={},
                    warnings=[],
                )
            )
        except Exception as exc:
            skipped[item.source_id] = f"extraction error: {exc}"

    try:
        opportunities = group_announcements(announcements)
    except NotImplementedError:
        opportunities = []
        for i, ann in enumerate(announcements, start=1):
            opportunities.append(
                Opportunity(
                    opportunity_id=f"opp-{ann.source_id}-{i}",
                    source_ids=[ann.source_id],
                    announcements=[ann],
                    facts=dict(ann.facts),
                    conflicts=set(),
                    conflict_values={},
                    warnings=list(ann.warnings),
                )
            )

    seen_sids: set[str] = set()
    clean_opportunities: list[Opportunity] = []
    for idx, opp in enumerate(opportunities, start=1):
        unique_anns: list[Announcement] = []
        unique_sids: list[str] = []
        for ann in opp.announcements:
            if ann.source_id not in seen_sids:
                seen_sids.add(ann.source_id)
                unique_anns.append(ann)
                unique_sids.append(ann.source_id)
        if unique_anns:
            opp_id = opp.opportunity_id or f"opp-{idx}"
            clean_opportunities.append(
                Opportunity(
                    opportunity_id=opp_id,
                    source_ids=unique_sids,
                    announcements=unique_anns,
                    facts=dict(opp.facts),
                    conflicts=set(opp.conflicts),
                    conflict_values={k: list(v) for k, v in opp.conflict_values.items()},
                    warnings=list(opp.warnings),
                )
            )

    for item in raw_items:
        if item.source_id not in seen_sids and item.source_id not in skipped:
            skipped[item.source_id] = "not grouped into an opportunity"

    store_payload = {
        "opportunities": [_serialize_opportunity(o) for o in clean_opportunities],
        "skipped": skipped,
    }
    (out_path / "store.json").write_text(
        json.dumps(store_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    data_dir = get_settings().data_dir
    prepare(data_dir / "raw" / "raw_opportunities.csv", data_dir / "prepared")
