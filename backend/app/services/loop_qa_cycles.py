"""A Loop's QA cycle and its Task.

One active cycle per Loop, the Verification Phase its Task belongs to, the delivery baseline the
cycle was opened against, the activity and the decision a QA step writes, and a cycle as an API
entry. The functions take the id source and the clock as arguments; ``LoopQaService`` hands over
its own.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TypedDict

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc
from ..core.errors import Conflict, NotFound
from ..db.generated.board import (
    CardsRow,
    ListsRow,
    LoopApprovalsRow,
    LoopPhasesRow,
    LoopQaCyclesRow,
    LoopQaResultsRow,
    LoopsRow,
)
from ..repositories.board import BoardRepositories
from .activity import activity_entry
from .loop_identifiers import format_ticket_key
from .loops import QA_OPEN_STATUSES
from .plan_views import delivery_tickets
from .ticket_completion import placement

QA_PHASE_NAME = "Verification"
type Entry = dict[str, object]


class QaResultEntry(TypedDict):
    """A QA result as a cycle answers it: the fields ``QaResultOut`` declares, taken one by one."""

    id: str
    cycle_id: str
    scenario_id: str
    status: str
    reason: str
    evidence: str
    actor_id: str
    actor_type: str
    actor_name: str
    tested_baseline: str
    instruction_revision: int
    disposition_approved_by_actor_id: str | None
    disposition_note: str
    created_at: str


class QaCycleEntry(TypedDict):
    """A QA cycle as the API answers it: the fields ``QaCycleOut`` declares, taken one by one, with
    the instruction and attestation columns parsed under names without ``_json``."""

    id: str
    loop_id: str
    cycle_number: int
    status: str
    card_id: str | None
    instruction_revision: int
    delivery_baseline: str
    generation_run_id: str | None
    created_at: str
    updated_at: str
    decided_at: str | None
    decided_by_actor_id: str | None
    decision_note: str
    ai_instructions: JsonValue
    human_instructions: JsonValue
    attestation: JsonValue
    results: list[QaResultEntry]


@dataclass(frozen=True, slots=True)
class QaStamps:
    """The clock and the id source a QA step writes with: the service's own."""

    clock: Clock
    new_id: Callable[[], str]

    def now(self) -> str:
        return iso_utc(self.clock())


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """A decision on a Loop's implementation or QA, as its approval row records it."""

    scope: str
    decision: str
    feedback: str
    extra: Mapping[str, object]


def _json_object(raw: str) -> JsonValue:
    value: JsonValue = json.loads(raw or "{}")
    return value


def active_cycle(cycles: list[LoopQaCyclesRow]) -> LoopQaCyclesRow | None:
    return next((cycle for cycle in cycles if cycle.status in QA_OPEN_STATUSES), None)


def cycle_by_id(cycles: list[LoopQaCyclesRow], cycle_id: str) -> LoopQaCyclesRow | None:
    return next((cycle for cycle in cycles if cycle.id == cycle_id), None)


def log_loop_activity(
    repos: BoardRepositories,
    actor: ActorContext,
    action: str,
    loop_id: str,
    changes: Mapping[str, object],
    now: str,
    *,
    new_id: Callable[[], str],
) -> None:
    repos.activity.add(
        activity_entry(
            actor,
            action=action,
            entity_type="loop",
            entity_id=loop_id,
            changes=changes,
            entry_id=new_id(),
            timestamp=now,
        )
    )


def _qa_phase(
    repos: BoardRepositories,
    loop_id: str,
    *,
    new_id: Callable[[], str],
    timestamp: Clock,
) -> LoopPhasesRow:
    phases = repos.phases.of_active_plan(loop_id)
    existing = next((phase for phase in phases if phase.is_qa_phase == 1), None)
    if existing is not None:
        return existing
    plan = repos.plans.active(loop_id)
    if plan is None:
        raise Conflict(
            "A QA Task needs an approved plan before implementation can be accepted",
            code="approval_required",
        )
    phase = LoopPhasesRow(
        id=new_id(),
        loop_id=loop_id,
        plan_id=plan.id,
        number=max((other.number for other in phases), default=0) + 1,
        name=QA_PHASE_NAME,
        objective="Verify the delivered work against the approved requirements.",
        entry_conditions_json="[]",
        exit_conditions_json="[]",
        is_qa_phase=1,
        created_at=iso_utc(timestamp()),
    )
    repos.phases.add(phase)
    return phase


def _qa_column(repos: BoardRepositories, loop_id: str) -> ListsRow:
    """The column the QA Task goes to: the Loop's Review column, else its first."""
    columns = repos.lists.for_loop(loop_id, include_archived=False)
    if not columns:
        raise Conflict("The Loop has no column for its QA Task", code="loop_required")
    return next((c for c in columns if c.name.strip().casefold() == "review"), columns[0])


def _qa_task(
    repos: BoardRepositories,
    loop: LoopsRow,
    column: ListsRow,
    phase_id: str,
    *,
    card_id: str,
    key: str,
    now: str,
) -> CardsRow:
    """The QA Task a new cycle opens, a person's Ticket in the Verification Phase."""
    return CardsRow(
        id=card_id,
        list_id=column.id,
        title=f"QA — {loop.name}",
        description=(
            "QA is outstanding. Instructions are generated from the approved plan and "
            "the recorded delivery results."
        ),
        position=repos.cards.highest_position(column.id) + 1024,
        priority="none",
        due_at=None,
        completed_at=None,
        created_at=now,
        updated_at=now,
        archived_at=None,
        version=1,
        assignee_actor_id=None,
        assignee_type=None,
        assignee_name=None,
        assigned_at=None,
        assigned_by_actor_id=None,
        loop_id=loop.id,
        phase_id=phase_id,
        plan_item_id=None,
        ticket_key=key,
        kind="qa",
        required_actor="human",
        execution_mode="normal",
        human_action_reason="",
        human_instructions="",
        human_confirmed_at=None,
        human_confirmed_by_actor_id=None,
        plan_revision_id=loop.current_plan_id,
        summary="",
        summary_source="",
        summary_basis_sha256="",
        workplace="unknown",
        waiting_for="nothing",
        waiting_reason="",
        waiting_set_at=None,
        waiting_set_by=None,
        face="",
        waiting_stop=None,
    )


def _new_cycle(
    repos: BoardRepositories,
    loop_id: str,
    number: int,
    *,
    cycle_id: str,
    card_id: str,
    now: str,
) -> LoopQaCyclesRow:
    """A pending cycle with its Task, opened against the Loop's delivery baseline now."""
    return LoopQaCyclesRow(
        id=cycle_id,
        loop_id=loop_id,
        cycle_number=number,
        status="pending",
        card_id=card_id,
        ai_instructions_json="{}",
        human_instructions_json="{}",
        instruction_revision=0,
        delivery_baseline=delivery_baseline(repos, loop_id),
        generation_run_id=None,
        attestation_json="{}",
        created_at=now,
        updated_at=now,
        decided_at=None,
        decided_by_actor_id=None,
        decision_note="",
    )


def ensure_qa_cycle(
    repos: BoardRepositories,
    loop: LoopsRow,
    actor: ActorContext,
    *,
    new_id: Callable[[], str],
    timestamp: Clock,
) -> LoopQaCyclesRow:
    """One active QA cycle per Loop; repeated attempts reuse it."""
    cycles = repos.qa.cycles(loop.id)
    active = active_cycle(cycles)
    if active is not None:
        return active
    number = max((cycle.cycle_number for cycle in cycles), default=0) + 1
    phase = _qa_phase(repos, loop.id, new_id=new_id, timestamp=timestamp)
    column = _qa_column(repos, loop.id)
    cycle_id = new_id()
    card_id = new_id()
    key = format_ticket_key(loop.key, "QA", phase.number, number)
    now = iso_utc(timestamp())
    repos.cards.add(_qa_task(repos, loop, column, phase.id, card_id=card_id, key=key, now=now))
    cycle = _new_cycle(repos, loop.id, number, cycle_id=cycle_id, card_id=card_id, now=now)
    repos.qa.add(cycle)
    repos.loops.set_active_qa_cycle(loop.id, cycle_id, now=now)
    log_loop_activity(
        repos,
        actor,
        "loop.qa_cycle_created",
        loop.id,
        {"cycle": number, "card_id": card_id, "key": key},
        now,
        new_id=new_id,
    )
    return cycle


def finish_qa_task(repos: BoardRepositories, cycle: LoopQaCyclesRow, now: str) -> None:
    """The decision resolves the task. Its outcome belongs to the cycle."""
    card = repos.cards.get(cycle.card_id) if cycle.card_id else None
    if card is None or card.kind != "qa" or card.loop_id != cycle.loop_id:
        return
    changes = placement(repos, card, done=True)
    changes.update(completed_at=card.completed_at or now, updated_at=now, version=card.version + 1)
    repos.cards.update(card.id, changes)


def delivery_baseline(repos: BoardRepositories, loop_id: str) -> str:
    records = [
        {"ticket_key": card.ticket_key, "completed_at": card.completed_at}
        for card in delivery_tickets(repos, loop_id)
    ]
    return json.dumps(records, sort_keys=True)


def record_decision(
    repos: BoardRepositories,
    loop: LoopsRow,
    actor: ActorContext,
    record: DecisionRecord,
    stamps: QaStamps,
) -> str:
    approval_id = stamps.new_id()
    now = stamps.now()
    repos.approvals.add(
        LoopApprovalsRow(
            id=approval_id,
            loop_id=loop.id,
            scope=record.scope,
            decision=record.decision,
            reviewer_actor_id=actor.actor_id,
            reviewer_name=actor.actor_name,
            feedback=record.feedback,
            revisions_json=json.dumps(dict(record.extra)),
            source_hashes_json=json.dumps(
                {"delivery_baseline": delivery_baseline(repos, loop.id)}
            ),
            loop_version=loop.version,
            superseded_at=None,
            created_at=now,
        )
    )
    repos.approvals.supersede_others(loop.id, record.scope, keep=approval_id, now=now)
    return approval_id


def result_entry(result: LoopQaResultsRow) -> QaResultEntry:
    """A QA result as a cycle answers it: the declared fields, taken one by one."""
    return {
        "id": result.id,
        "cycle_id": result.cycle_id,
        "scenario_id": result.scenario_id,
        "status": result.status,
        "reason": result.reason,
        "evidence": result.evidence,
        "actor_id": result.actor_id,
        "actor_type": result.actor_type,
        "actor_name": result.actor_name,
        "tested_baseline": result.tested_baseline,
        "instruction_revision": result.instruction_revision,
        "disposition_approved_by_actor_id": result.disposition_approved_by_actor_id,
        "disposition_note": result.disposition_note,
        "created_at": result.created_at,
    }


def serialize_cycle(repos: BoardRepositories, cycle: LoopQaCyclesRow) -> QaCycleEntry:
    """A QA cycle as the API answers it: the declared fields, taken one by one, and its results."""
    return {
        "id": cycle.id,
        "loop_id": cycle.loop_id,
        "cycle_number": cycle.cycle_number,
        "status": cycle.status,
        "card_id": cycle.card_id,
        "instruction_revision": cycle.instruction_revision,
        "delivery_baseline": cycle.delivery_baseline,
        "generation_run_id": cycle.generation_run_id,
        "created_at": cycle.created_at,
        "updated_at": cycle.updated_at,
        "decided_at": cycle.decided_at,
        "decided_by_actor_id": cycle.decided_by_actor_id,
        "decision_note": cycle.decision_note,
        "ai_instructions": _json_object(cycle.ai_instructions_json),
        "human_instructions": _json_object(cycle.human_instructions_json),
        "attestation": _json_object(cycle.attestation_json),
        "results": [result_entry(result) for result in repos.qa.results(cycle.id)],
    }


def cycle_entry_for(repos: BoardRepositories, loop_id: str) -> QaCycleEntry | None:
    cycles = repos.qa.cycles(loop_id)
    return serialize_cycle(repos, cycles[-1]) if cycles else None


def latest_cycle_entry(repos: BoardRepositories, loop_id: str) -> QaCycleEntry:
    entry = cycle_entry_for(repos, loop_id)
    if entry is None:
        raise NotFound("This Loop has no QA cycle", code="qa_incomplete")
    return entry
