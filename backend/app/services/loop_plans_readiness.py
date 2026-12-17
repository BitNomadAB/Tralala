"""Readiness: each Phase's state and entry blockers, each planned Ticket's readiness and the
Phases downstream of it, from the Phases, the plan items with their cards and the dependency
edges, and whether a Loop's delivery may run. ``loop_plans`` re-exports its public names, so
callers keep importing them from there.
"""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import JsonValue

from ..db.generated.board import LoopDependenciesRow, LoopPhasesRow, LoopsRow
from ..repositories.board import BoardRepositories
from ..repositories.loop_plans import PlannedItem
from .loops import EXECUTION_STAGES
from .plan_views import BlockedReason, Blocker, Confirmation, PhaseView, Readiness, ReadinessItem
from .ticket_state import loop_closed, ticket_state


@dataclass(slots=True)
class Prerequisites:
    """What a Phase or a Ticket waits for, as its edges name them, in the order they were added."""

    phases: list[str] = field(default_factory=list[str])
    tickets: list[str] = field(default_factory=list[str])


type Dependencies = dict[str, Prerequisites]
"""Each source's prerequisites, keyed ``phase:<id>`` or ``ticket:<id>``; a node without edges is
absent."""


def dependencies(edges: list[LoopDependenciesRow]) -> Dependencies:
    result: Dependencies = {}
    for edge in edges:
        bucket = result.setdefault(f"{edge.source_type}:{edge.source_id}", Prerequisites())
        if edge.target_type == "phase":
            bucket.phases.append(edge.target_id)
        else:
            bucket.tickets.append(edge.target_id)
    return result


def items_by_phase(entries: list[PlannedItem]) -> dict[str, list[PlannedItem]]:
    grouped: dict[str, list[PlannedItem]] = {}
    for entry in entries:
        grouped.setdefault(entry.item.phase_id, []).append(entry)
    return grouped


def _json(raw: str) -> JsonValue:
    """A stored criteria or conditions list; an empty column reads as no entries."""
    value: JsonValue = json.loads(raw or "[]")
    return value


@dataclass(frozen=True, slots=True)
class _Plan:
    """The plan as readiness reads it: its Phases, their planned items and the edges, the items by
    id with the completed ones, and each Phase's completeness once it is known."""

    phases: list[LoopPhasesRow]
    grouped: dict[str, list[PlannedItem]]
    edges: Dependencies
    phase_by_id: dict[str, LoopPhasesRow]
    item_lookup: dict[str, PlannedItem]
    completed_items: set[str]
    phase_complete: dict[str, bool] = field(default_factory=dict[str, bool])

    def phase_prerequisites(self, phase_id: str) -> Prerequisites:
        return self.edges.get(f"phase:{phase_id}", Prerequisites())

    def item_prerequisites(self, item_id: str) -> Prerequisites:
        return self.edges.get(f"ticket:{item_id}", Prerequisites())

    def gates_in(self, phase_id: str) -> list[PlannedItem]:
        return [
            entry
            for entry in self.grouped.get(phase_id, [])
            if entry.item.execution_mode == "pre_phase_gate"
        ]

    def compute_phase_complete(self, phase_id: str) -> bool:
        entries = self.grouped.get(phase_id, [])
        if not entries:
            return all(
                self.phase_complete.get(reference, False)
                for reference in self.phase_prerequisites(phase_id).phases
            )
        return all(entry.completed_at is not None for entry in entries)

    def blockers_for(
        self, phase_ids: list[str], ticket_ids: list[str], *, include_gates_of: str | None
    ) -> list[Blocker]:
        blockers: list[Blocker] = []
        for reference in phase_ids:
            if not self.phase_complete.get(reference, False):
                phase = self.phase_by_id.get(reference)
                blockers.append(
                    {
                        "type": "phase",
                        "id": reference,
                        "reason": "prerequisite_phase_incomplete",
                        "phase_number": None if phase is None else phase.number,
                        "name": "" if phase is None else phase.name,
                    }
                )
        for reference in ticket_ids:
            if reference not in self.completed_items:
                entry = self.item_lookup.get(reference)
                blockers.append(
                    {
                        "type": "ticket",
                        "id": reference,
                        "key": None if entry is None else entry.item.key,
                        "title": "" if entry is None else entry.item.title,
                        "reason": "prerequisite_ticket_incomplete",
                    }
                )
        if include_gates_of is not None:
            blockers.extend(
                {
                    "type": "ticket",
                    "id": gate.item.id,
                    "key": gate.item.key,
                    "title": gate.item.title,
                    "reason": "pre_phase_gate_incomplete",
                }
                for gate in self.gates_in(include_gates_of)
                if gate.completed_at is None
            )
        return blockers

    def gate_reaches_tickets(self, gate_id: str) -> set[str]:
        """Ticket ids that ``gate_id`` depends on through explicit ticket prerequisites.

        Validation rejects a ``pre_phase_gate`` that depends on a normal Ticket in its own Phase,
        but plans published before that check existed can still carry such a cycle; skipping the
        circular gate blocker on the Tickets the gate itself waits for unblocks those legacy plans
        in their intended order without affecting any valid plan.
        """
        seen: set[str] = set()
        stack = list(self.item_prerequisites(gate_id).tickets)
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(self.item_prerequisites(current).tickets)
        return seen


@dataclass(frozen=True, slots=True)
class _Holds:
    """What holds each planned Ticket up, read once for every Ticket view: the Phases downstream
    of each node, each Ticket's blockers, what keeps each incomplete Phase incomplete, the open
    human-only Tickets, and whether the Loop is closed."""

    downstream: dict[str, set[int]]
    item_blockers: dict[str, list[Blocker]]
    phase_holds: dict[str, list[Blocker]]
    open_human: dict[str, Confirmation]
    loop_closed: bool


def phase_views(
    phases: list[LoopPhasesRow],
    grouped: dict[str, list[PlannedItem]],
    edges: Dependencies,
    *,
    loop_closed: bool,
) -> list[PhaseView]:
    """Each Phase's state and entry blockers and each planned Ticket's readiness; ``loop_closed``
    says the Loop was completed or cancelled, which leaves what is not done ``not_done``."""
    item_lookup = {entry.item.id: entry for entries in grouped.values() for entry in entries}
    plan = _Plan(
        phases=phases,
        grouped=grouped,
        edges=edges,
        phase_by_id={phase.id: phase for phase in phases},
        item_lookup=item_lookup,
        completed_items={
            item_id for item_id, entry in item_lookup.items() if entry.completed_at is not None
        },
    )
    _complete_in_dependency_order(plan)
    downstream = downstream_phase_numbers(phases, grouped, edges)
    phase_entry, item_blockers = _blockers(plan)
    holds = _Holds(
        downstream=downstream,
        item_blockers=item_blockers,
        phase_holds=_phase_holds(plan),
        open_human=_open_human(plan),
        loop_closed=loop_closed,
    )
    return [_phase_view(plan, phase, phase_entry[phase.id], holds) for phase in phases]


def _complete_in_dependency_order(plan: _Plan) -> None:
    """Each Phase's completeness, in dependency order; validation guarantees the graph is
    acyclic."""
    remaining = list(plan.phases)
    while remaining:
        progressed = False
        for phase in list(remaining):
            waits_for = plan.phase_prerequisites(phase.id).phases
            if all(reference in plan.phase_complete for reference in waits_for):
                plan.phase_complete[phase.id] = plan.compute_phase_complete(phase.id)
                remaining.remove(phase)
                progressed = True
        if not progressed:  # pragma: no cover - defensive, validation rejects cycles
            for phase in remaining:
                plan.phase_complete[phase.id] = plan.compute_phase_complete(phase.id)
            break


def _blockers(plan: _Plan) -> tuple[dict[str, list[Blocker]], dict[str, list[Blocker]]]:
    """Each Phase's entry blockers and each planned Ticket's blockers, before any view is built:
    whether a Ticket awaits only a confirmation follows the blockers of the Tickets behind it."""
    phase_entry: dict[str, list[Blocker]] = {}
    item_blockers: dict[str, list[Blocker]] = {}
    for phase in plan.phases:
        prerequisites = plan.phase_prerequisites(phase.id)
        entry_blockers = plan.blockers_for(
            prerequisites.phases, prerequisites.tickets, include_gates_of=phase.id
        )
        phase_entry[phase.id] = entry_blockers
        gate_deps = {
            gate.item.id: plan.gate_reaches_tickets(gate.item.id)
            for gate in plan.gates_in(phase.id)
            if gate.completed_at is None
        }
        for entry in plan.grouped.get(phase.id, []):
            explicit = plan.item_prerequisites(entry.item.id)
            blockers = plan.blockers_for(explicit.phases, explicit.tickets, include_gates_of=None)
            if entry.item.execution_mode == "normal" and entry_blockers:
                blockers.extend(
                    [
                        blocker
                        for blocker in entry_blockers
                        if blocker not in blockers
                        and not (
                            blocker["reason"] == "pre_phase_gate_incomplete"
                            and entry.item.id in gate_deps.get(blocker["id"], ())
                        )
                    ]
                )
            item_blockers[entry.item.id] = blockers
    return phase_entry, item_blockers


def _phase_holds(plan: _Plan) -> dict[str, list[Blocker]]:
    """What keeps each incomplete Phase incomplete: its open Tickets, or, for a Phase without
    Tickets, its incomplete prerequisite Phases."""
    phase_holds: dict[str, list[Blocker]] = {}
    for phase in plan.phases:
        if plan.phase_complete.get(phase.id, False):
            continue
        entries = plan.grouped.get(phase.id, [])
        if not entries:
            phase_holds[phase.id] = plan.blockers_for(
                plan.phase_prerequisites(phase.id).phases, [], include_gates_of=None
            )
            continue
        open_ids = dict.fromkeys(
            e.item.id for e in entries if e.item.id not in plan.completed_items
        )
        phase_holds[phase.id] = [
            {"type": "ticket", "id": item_id, "reason": "phase_ticket_open"}
            for item_id in open_ids
        ]
    return phase_holds


def _open_human(plan: _Plan) -> dict[str, Confirmation]:
    """The open human-only Tickets by planned id."""
    return {
        item_id: {"id": item_id, "key": entry.item.key, "title": entry.item.title}
        for item_id, entry in plan.item_lookup.items()
        if entry.item.required_actor == "human" and item_id not in plan.completed_items
    }


def _phase_view(
    plan: _Plan, phase: LoopPhasesRow, entry_blockers: list[Blocker], holds: _Holds
) -> PhaseView:
    """A Phase's state, entry blockers and Tickets."""
    prerequisites = plan.phase_prerequisites(phase.id)
    entered = not entry_blockers
    if plan.compute_phase_complete(phase.id):
        state = "complete"
    elif entered:
        state = "active"
    else:
        state = "pending"
    tickets = [_ticket_view(plan, entry, holds) for entry in plan.grouped.get(phase.id, [])]
    return {
        "id": phase.id,
        "number": phase.number,
        "name": phase.name,
        "objective": phase.objective,
        "entry_conditions": _json(phase.entry_conditions_json),
        "exit_conditions": _json(phase.exit_conditions_json),
        "prerequisite_phase_ids": prerequisites.phases,
        "prerequisite_ticket_ids": prerequisites.tickets,
        "state": state,
        "blocked_by": entry_blockers,
        "tickets": tickets,
    }


def _ticket_view(plan: _Plan, entry: PlannedItem, holds: _Holds) -> ReadinessItem:
    """A planned Ticket's readiness: its blockers, the confirmations behind them and its state."""
    item = entry.item
    explicit = plan.item_prerequisites(item.id)
    blockers = list(holds.item_blockers[item.id])
    confirmations = confirmations_behind(
        blockers,
        phase_holds=holds.phase_holds,
        item_holds=holds.item_blockers,
        open_human=holds.open_human,
    )
    return {
        "id": item.id,
        "key": item.key,
        "title": item.title,
        "phase_id": item.phase_id,
        "phase_number": item.phase_number,
        "objective": item.objective,
        "instructions": item.instructions,
        "required_actor": item.required_actor,
        "execution_mode": item.execution_mode,
        "acceptance_criteria": _json(item.acceptance_criteria_json),
        "expected_evidence": _json(item.expected_evidence_json),
        "human_action_reason": item.human_action_reason,
        "human_instructions": item.human_instructions,
        "prerequisite_ticket_ids": explicit.tickets,
        "prerequisite_phase_ids": explicit.phases,
        "card_id": entry.card_id,
        "completed_at": entry.completed_at,
        "ready": not blockers,
        "blockers": blockers,
        "awaiting_confirmation": bool(confirmations),
        "confirmations": confirmations,
        "human_action_required": (item.required_actor == "human" and entry.completed_at is None),
        "downstream_phase_numbers": sorted(holds.downstream.get(f"ticket:{item.id}", set[int]())),
        "workplace": entry.workplace if entry.card_id else item.workplace,
        "waiting_for": entry.waiting_for if entry.card_id else item.waiting_for,
        "state": ticket_state(
            completed=entry.completed_at is not None,
            waiting_for=entry.waiting_for if entry.card_id else item.waiting_for,
            blocked=bool(blockers) and not confirmations,
            loop_closed=holds.loop_closed,
        ),
    }


def downstream_phase_numbers(
    phases: list[LoopPhasesRow],
    grouped: dict[str, list[PlannedItem]],
    edges: Dependencies,
) -> dict[str, set[int]]:
    """Phase numbers whose entry depends, directly or transitively, on a node."""
    phase_numbers = {phase.id: phase.number for phase in phases}
    prerequisites_of: dict[str, set[str]] = {}
    for phase in phases:
        node = f"phase:{phase.id}"
        prerequisites_of.setdefault(node, set())
        entry = edges.get(node, Prerequisites())
        prerequisites_of[node].update(f"phase:{reference}" for reference in entry.phases)
        prerequisites_of[node].update(f"ticket:{reference}" for reference in entry.tickets)
    for phase_id, entries in grouped.items():
        for planned in entries:
            node = f"ticket:{planned.item.id}"
            prerequisites_of.setdefault(node, set())
            entry = edges.get(node, Prerequisites())
            prerequisites_of[node].update(f"ticket:{reference}" for reference in entry.tickets)
            prerequisites_of[node].update(f"phase:{reference}" for reference in entry.phases)
            if planned.item.execution_mode == "normal":
                prerequisites_of[node].add(f"phase:{phase_id}")
    dependents: dict[str, set[str]] = {node: set() for node in prerequisites_of}
    for node, prerequisites in prerequisites_of.items():
        for prerequisite in prerequisites:
            dependents.setdefault(prerequisite, set()).add(node)
    result: dict[str, set[int]] = {}
    for node in prerequisites_of:
        seen: set[str] = set()
        stack = [node]
        numbers: set[int] = set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            kind, _, identifier = current.partition(":")
            if kind == "phase" and current != node and identifier in phase_numbers:
                numbers.add(phase_numbers[identifier])
            stack.extend(dependents.get(current, ()))
        result[node] = numbers
    return result


def confirmations_behind(
    blockers: Sequence[Blocker],
    *,
    phase_holds: Mapping[str, Sequence[Blocker]],
    item_holds: Mapping[str, Sequence[Blocker]],
    open_human: Mapping[str, Confirmation],
) -> list[Confirmation]:
    """The human-only Tickets a person has not confirmed that hold a Ticket up through its
    ``blockers``, when nothing else does; empty when real ordering holds it up, or nothing does.

    Every open Ticket behind the blockers is followed to its leaves: through a Phase to what keeps
    it incomplete (``phase_holds``: its open Tickets, or for a Phase without Tickets its incomplete
    prerequisite Phases), and through a Ticket, a pre-Phase gate included, to what holds that one
    up in turn (``item_holds``, by planned id). Each Ticket met must be in ``open_human``, the open
    human-only Tickets by planned id: a single unfinished Ticket that is not, or a Phase or Ticket
    that is gone, is real ordering and the answer is empty. ``phase_views`` computes the maps once
    for every planned Ticket."""
    found: dict[str, Confirmation] = {}
    seen: set[str] = set()
    pending = deque(blockers)
    while pending:
        blocker = pending.popleft()
        node = f"{blocker['type']}:{blocker['id']}"
        if node in seen:
            continue
        seen.add(node)
        if blocker["type"] == "phase":
            holds = phase_holds.get(blocker["id"])
            if holds is None:
                return []
            pending.extend(holds)
            continue
        person = open_human.get(blocker["id"])
        if person is None:
            return []
        found.setdefault(blocker["id"], person)
        pending.extend(item_holds.get(blocker["id"], ()))
    return list(found.values())


def plan_readiness(loop: LoopsRow, phases: list[PhaseView] | None) -> Readiness:
    """Whether delivery may run in the Loop's stage, and each planned Ticket's readiness, from the
    Phases of its active plan (``loop_phase_views``), or ``None`` for a Loop without one."""
    execution_allowed = loop.stage in EXECUTION_STAGES
    if phases is None:
        # A Loop without a plan that holds Tickets is under way in an execution stage
        # (``compute_stage``); any other one waits for a plan.
        waiting: BlockedReason | None = None
        if not execution_allowed:
            waiting = {
                "code": "approval_required",
                "message": "No approved plan has been published for this Loop",
            }
        return {
            "loop_id": loop.id,
            "stage": loop.stage,
            "execution_allowed": execution_allowed,
            "blocked_reason": waiting,
            "items": [],
            "phases": [],
        }
    blocked_reason: BlockedReason | None = None
    if not execution_allowed:
        blocked_reason = {
            "code": "plan_change_required" if loop.stage == "replanning" else "approval_required",
            "message": "Execution transitions are frozen for this Loop stage",
            "stage": loop.stage,
        }
    return {
        "loop_id": loop.id,
        "stage": loop.stage,
        "execution_allowed": execution_allowed,
        "blocked_reason": blocked_reason,
        "items": [item for phase in phases for item in phase["tickets"]],
        "phases": phases,
    }


def loop_phase_views(
    loop: LoopsRow,
    phases: list[LoopPhasesRow],
    items: list[PlannedItem],
    edges: list[LoopDependenciesRow],
) -> list[PhaseView]:
    """The Phases of the Loop's active plan with their Tickets' readiness, from its Phases, its
    planned items with their cards and its dependencies as the repositories read them."""
    return phase_views(
        phases, items_by_phase(items), dependencies(edges), loop_closed=loop_closed(loop)
    )


def active_phase_views(repos: BoardRepositories, loop: LoopsRow) -> list[PhaseView]:
    return loop_phase_views(
        loop,
        repos.phases.of_active_plan(loop.id),
        repos.plan_items.active_with_cards(loop.id),
        repos.dependencies.for_loop(loop.id),
    )
