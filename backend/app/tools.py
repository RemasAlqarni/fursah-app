"""Block: the actions your code or an agent may take.

Every tool returns plain JSON-ready dicts and names the source_ids behind
what it returns, so a later step (or a grader) can check them. An agent sees
only what a tool returns: put the facts it needs, with their quotes, in the
result.

Spec
----
search_opportunities(repository, filters, profile, now, top_k=10) -> list[dict]
    Run the rules and the ranking: availability (rules.availability),
    constraints (rules.constraints), then search.retrieval on filters.topic.
    Leave out what cannot be registered for or fails a constraint; keep
    "unknown" ones and say so. Each item: opportunity_id, title, source_ids,
    availability state and reason, constraint verdict, unknowns, score. Use
    these exact keys: opportunity_id, title, source_ids, availability_state,
    availability_reason, constraint_verdict, unknowns, score.

get_opportunity_details(opportunity_id, candidates) -> dict
    The settled facts of one candidate, each with its quote and source_id.
    An opportunity_id that is not among `candidates` (the ones this request
    found) raises ToolExecutionError: a tool never reaches outside the search.
    Shape: opportunity_id, source_ids and facts, where facts maps a field name
    to {value, quote, source_id}. Dates are written as ISO text. A field the
    data does not state is left out of facts: an unknown fee is not 0.

check_deadline(repository, opportunity_id, now) -> dict
    opportunity_id, state, reason, can_register, source_ids.
    An unknown ID raises ToolExecutionError.

Check: checks/test_tools.py.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from .infrastructure.errors import ToolExecutionError
from .models import Candidate, SearchFilters
from .repository import OpportunityRepository
from .rules.availability import availability
from .rules.constraints import check_constraints
from .schemas import UserProfile
from .search.retrieval import search


def _serialize_fact_value(val: Any) -> Any:
    if isinstance(val, (date, datetime)):
        return val.isoformat()
    return val


def search_opportunities(
    repository: OpportunityRepository,
    filters: SearchFilters,
    profile: UserProfile,
    now: datetime,
    top_k: int = 10,
) -> list[dict]:
    candidates: list[Candidate] = []
    for opp in repository.all():
        avail = availability(opp, now)
        if avail.can_register is False:
            continue

        cons = check_constraints(opp, filters, profile)
        if cons.verdict == "fails":
            continue

        candidates.append(
            Candidate(
                opportunity=opp,
                availability=avail,
                constraints=cons,
                score=0.0,
            )
        )

    ranked = search(filters.topic, candidates, top_k=top_k)
    results: list[dict] = []
    for cand in ranked:
        opp = cand.opportunity
        title = str(opp.value("title") or opp.opportunity_id)
        results.append(
            {
                "opportunity_id": opp.opportunity_id,
                "title": title,
                "source_ids": list(opp.source_ids),
                "availability_state": cand.availability.state,
                "availability_reason": cand.availability.reason,
                "constraint_verdict": cand.constraints.verdict,
                "unknowns": list(cand.constraints.unknowns),
                "score": float(cand.score),
            }
        )
    return results


def get_opportunity_details(opportunity_id: str, candidates: list[Candidate]) -> dict:
    matched = next(
        (c for c in candidates if c.opportunity.opportunity_id == opportunity_id),
        None,
    )
    if matched is None:
        raise ToolExecutionError(f"Opportunity '{opportunity_id}' is not among the search candidates.")

    opp = matched.opportunity
    facts_out: dict[str, dict[str, Any]] = {}

    for field_name, fact in opp.facts.items():
        if fact is None or fact.value is None:
            continue
        source_id = opp.source_ids[0] if opp.source_ids else ""
        for ann in opp.announcements:
            ann_fact = ann.facts.get(field_name)
            if ann_fact is not None and ann_fact.value == fact.value:
                source_id = ann.source_id
                break
        facts_out[field_name] = {
            "value": _serialize_fact_value(fact.value),
            "quote": fact.quote,
            "source_id": source_id,
        }

    return {
        "opportunity_id": opp.opportunity_id,
        "source_ids": list(opp.source_ids),
        "facts": facts_out,
    }


def check_deadline(repository: OpportunityRepository, opportunity_id: str, now: datetime) -> dict:
    opp = repository.get(opportunity_id)
    if opp is None:
        raise ToolExecutionError(f"Unknown opportunity ID: '{opportunity_id}'.")

    avail = availability(opp, now)
    return {
        "opportunity_id": opp.opportunity_id,
        "state": avail.state,
        "reason": avail.reason,
        "can_register": avail.can_register,
        "source_ids": list(opp.source_ids),
    }