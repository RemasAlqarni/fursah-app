from __future__ import annotations

import hashlib
from typing import Any

from ..models import Announcement, Fact, Opportunity

_SETTLEABLE_ON_UPDATE = {
    "registration_status",
    "start_date",
    "end_date",
    "duration_days",
    "city",
    "delivery_mode",
    "physical_attendance_required",
    "remote_participation_allowed",
    "opportunity_type",
    "organizer",
    "application_url",
}


def _norm_text(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).strip().lower().split())


def _group_key(ann: Announcement) -> str:
    url = _norm_text(ann.value("application_url"))
    title = _norm_text(ann.value("title"))
    org = _norm_text(ann.value("organizer"))
    if url and title:
        return f"url+title:{url}|{title}"
    if url:
        return f"url:{url}"
    if title and org:
        return f"title+org:{title}|{org}"
    if title:
        return f"title:{title}"
    return f"single:{ann.source_id}"


def _make_opp_id(source_ids: list[str]) -> str:
    raw = "|".join(sorted(source_ids))
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    return f"opp-{digest}"


def _has_explicit_disagreement(key: str, entries: list[tuple[Announcement, Fact]]) -> bool:
    if key not in ("fee_sar", "deadline_date", "deadline_instant"):
        return False
    later_text = f"{entries[-1][0].content} {entries[-1][1].quote}".lower()
    if any(w in later_text for w in ("تحديث", "تمديد", "تعديل", "تم تحديد", "updated", "extended", "revised")):
        return False
    combined = " ".join(f"{a.content} {f.quote}" for a, f in entries).lower()
    return any(m in combined for m in ("مختلف", "تعارض", "تختلف", "different", "conflict"))


def _merge_cluster(anns: list[Announcement]) -> Opportunity:
    ordered = sorted(anns, key=lambda a: (a.published_at, a.source_id))
    source_ids = sorted(a.source_id for a in ordered)
    opp_id = _make_opp_id(source_ids)

    all_keys: list[str] = []
    seen_keys: set[str] = set()
    for a in ordered:
        for k in a.facts:
            if k not in seen_keys:
                seen_keys.add(k)
                all_keys.append(k)

    settled_facts: dict[str, Fact] = {}
    conflicts: set[str] = set()
    conflict_values: dict[str, list[Any]] = {}
    warnings: list[str] = []
    for a in ordered:
        warnings.extend(a.warnings)

    for key in all_keys:
        entries: list[tuple[Announcement, Fact]] = [
            (a, a.facts[key]) for a in ordered if key in a.facts
        ]
        if not entries:
            continue
        if len(entries) == 1:
            settled_facts[key] = entries[0][1]
            continue

        distinct_vals: list[Any] = []
        for _, fact in entries:
            if fact.value not in distinct_vals:
                distinct_vals.append(fact.value)

        if len(distinct_vals) == 1:
            settled_facts[key] = entries[-1][1]
        elif key in _SETTLEABLE_ON_UPDATE:
            settled_facts[key] = entries[-1][1]
        elif key in ("fee_sar", "deadline_date", "deadline_instant") and not _has_explicit_disagreement(key, entries):
            settled_facts[key] = entries[-1][1]
        else:
            conflicts.add(key)
            conflict_values[key] = distinct_vals

    return Opportunity(
        opportunity_id=opp_id,
        source_ids=source_ids,
        announcements=list(ordered),
        facts=settled_facts,
        conflicts=conflicts,
        conflict_values=conflict_values,
        warnings=warnings,
    )


def group_announcements(announcements: list[Announcement]) -> list[Opportunity]:
    if not announcements:
        return []

    buckets: dict[str, list[Announcement]] = {}
    bucket_order: list[str] = []
    for ann in announcements:
        gk = _group_key(ann)
        if gk not in buckets:
            buckets[gk] = []
            bucket_order.append(gk)
        buckets[gk].append(ann)

    opportunities = [_merge_cluster(buckets[gk]) for gk in bucket_order]
    opportunities.sort(key=lambda o: o.opportunity_id)
    return opportunities
