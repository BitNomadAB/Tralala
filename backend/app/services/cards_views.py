"""A Ticket as the API returns it: its row, its board-wide listing, the bulk answer and a Ticket a
key has not reported on.

The shapes and the functions that build them are pure: ``CardService`` reads the rows, labels,
counts and readiness through the board repositories and hands them here.
"""

from __future__ import annotations

from typing import NotRequired, TypedDict

from pydantic import JsonValue

from ..db.generated.board import CardsRow, LabelsRow, TicketReturnsRow
from ..repositories.cards import CardCounts, CardSort, UnreportedTicket
from .checklists import ChecklistEntry
from .comments import CommentEntry
from .labels import LabelEntry, label_entries
from .plan_views import Blocker, Confirmation, ReadinessItem, plan_blocks
from .ticket_face import FaceView, face_view
from .ticket_state import TicketState, needs_person, ticket_state
from .ticket_summaries import summary_stale


class CardRecord(TypedDict):
    """A card's row as the API returns it."""

    id: str
    list_id: str
    title: str
    description: str
    summary: str
    summary_source: str
    summary_stale: bool
    face: FaceView | None
    position: int
    priority: str
    due_at: str | None
    completed_at: str | None
    created_at: str
    updated_at: str
    archived_at: str | None
    version: int
    assignee_actor_id: str | None
    assignee_type: str | None
    assignee_name: str | None
    assigned_at: str | None
    assigned_by_actor_id: str | None
    loop_id: str
    phase_id: str | None
    plan_item_id: str | None
    ticket_key: str | None
    kind: str
    required_actor: str
    execution_mode: str
    human_action_reason: str
    human_instructions: str
    human_confirmed_at: str | None
    human_confirmed_by_actor_id: str | None
    plan_revision_id: str | None
    workplace: str
    waiting_for: str
    waiting_reason: str
    waiting_set_at: str | None
    waiting_set_by: str | None
    waiting_stop: str | None
    """The stop-list line the wait names; ``None`` for a wait without one and for no wait."""


class ReturnedView(TypedDict):
    """A Ticket's open return as it is shown: why a person sent the work back, who and when."""

    reason: str
    actor_name: str
    created_at: str


def returned_view(row: TicketReturnsRow | None) -> ReturnedView | None:
    """The open return, or ``None`` for a Ticket that was never sent back or was completed since."""
    if row is None:
        return None
    return {"reason": row.reason, "actor_name": row.actor_name, "created_at": row.created_at}


class CardEntry(CardRecord):
    """A Ticket as the API returns it: its row, labels and counts, and its readiness."""

    board_id: str
    labels: list[LabelEntry]
    checklist_total: int
    checklist_completed: int
    comment_count: int
    human_action_required: bool
    ready: bool
    """No blocker in the plan; ``state`` also counts the Ticket's own wait."""
    blockers: list[Blocker]
    awaiting_confirmation: bool
    """Held up only by human-only Tickets a person has not confirmed (``confirmations``): it may
    be worked and completed, and once completed it is done, awaiting their confirmation."""
    confirmations: list[Confirmation]
    downstream_phase_numbers: list[int]
    acceptance_criteria: JsonValue
    expected_evidence: JsonValue
    phase_number: int | None
    state: TicketState | None
    needs_person: bool
    unreported_since: str | None
    """The first move of the earliest key that took the Ticket and has not reported on it since,
    else ``None`` (``CardRepository.unreported_since``); derived on every read, never stored."""
    returned: ReturnedView | None
    """The open return: a person sent the work back from the review column and it was not completed
    since (``services/ticket_returns.py``); ``None`` otherwise."""
    read_only: bool
    """The Ticket takes no change: its board is not in use, or its Loop is completed, cancelled or
    archived (``is_read_only``)."""
    can_comment: bool
    """The Ticket takes a comment: its board is in use, whatever its Loop's state (rule 11b)."""
    # The card route adds these when the request asks for them (``?include=``).
    checklists: NotRequired[list[ChecklistEntry]]
    comments: NotRequired[list[CommentEntry]]


class BoardTicketEntry(CardRecord):
    """A Ticket in the board-wide list: its row, its Loop, its labels and counts."""

    loop_key: str
    loop_name: str
    loop_stage: str
    board_id: str
    labels: list[LabelEntry]
    checklist_total: int
    checklist_completed: int
    comment_count: int


class UnreportedEntry(TypedDict):
    """A Ticket a key took and has not reported on since, as ``409 report_required`` names it.

    ``taken_at`` is when the key first moved it; ``key`` is the Ticket key, ``None`` on a manual
    card without one."""

    id: str
    key: str | None
    title: str
    loop_id: str
    loop_key: str
    taken_at: str


class BulkFailure(TypedDict):
    index: int
    code: str
    message: str


class BulkResult(TypedDict):
    created: list[CardEntry]
    failed: list[BulkFailure]


def card_record(row: CardsRow) -> CardRecord:
    return {
        "id": row.id,
        "list_id": row.list_id,
        "title": row.title,
        "description": row.description,
        "summary": row.summary,
        "summary_source": row.summary_source,
        "summary_stale": summary_stale(row),
        "face": face_view(row.summary, row.face),
        "position": row.position,
        "priority": row.priority,
        "due_at": row.due_at,
        "completed_at": row.completed_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "archived_at": row.archived_at,
        "version": row.version,
        "assignee_actor_id": row.assignee_actor_id,
        "assignee_type": row.assignee_type,
        "assignee_name": row.assignee_name,
        "assigned_at": row.assigned_at,
        "assigned_by_actor_id": row.assigned_by_actor_id,
        "loop_id": row.loop_id,
        "phase_id": row.phase_id,
        "plan_item_id": row.plan_item_id,
        "ticket_key": row.ticket_key,
        "kind": row.kind,
        "required_actor": row.required_actor,
        "execution_mode": row.execution_mode,
        "human_action_reason": row.human_action_reason,
        "human_instructions": row.human_instructions,
        "human_confirmed_at": row.human_confirmed_at,
        "human_confirmed_by_actor_id": row.human_confirmed_by_actor_id,
        "plan_revision_id": row.plan_revision_id,
        "workplace": row.workplace,
        "waiting_for": row.waiting_for,
        "waiting_reason": row.waiting_reason,
        "waiting_set_at": row.waiting_set_at,
        "waiting_set_by": row.waiting_set_by,
        "waiting_stop": row.waiting_stop,
    }


def card_entry(
    board_id: str,
    row: CardsRow,
    labels: list[LabelsRow],
    counts: CardCounts,
    item: ReadinessItem | None,
    *,
    loop_closed: bool,
    read_only: bool,
    can_comment: bool,
    unreported_since: str | None = None,
    returned: TicketReturnsRow | None = None,
) -> CardEntry:
    """A Ticket's JSON; ``item`` is its planned Ticket's readiness, if the plan has one,
    ``loop_closed`` whether its Loop was completed or cancelled, ``unreported_since`` when a key
    that has not reported on it since took it, ``returned`` its open return, and ``read_only`` and
    ``can_comment`` what it takes (``CardService._decorate``)."""
    if item is not None:
        human_action_required = bool(item["human_action_required"])
    else:
        human_action_required = row.required_actor == "human" and row.completed_at is None
    blockers = item["blockers"] if item is not None else []
    state = ticket_state(
        completed=row.completed_at is not None,
        waiting_for=row.waiting_for,
        blocked=item is not None and plan_blocks(item),
        loop_closed=loop_closed,
    )
    return {
        **card_record(row),
        "board_id": board_id,
        "labels": label_entries(labels),
        "checklist_total": counts.checklist_total,
        "checklist_completed": counts.checklist_completed,
        "comment_count": counts.comment_count,
        "human_action_required": human_action_required,
        "ready": bool(item["ready"]) if item is not None else True,
        "blockers": blockers,
        "awaiting_confirmation": item is not None and item["awaiting_confirmation"],
        "confirmations": item["confirmations"] if item is not None else [],
        "downstream_phase_numbers": item["downstream_phase_numbers"] if item is not None else [],
        "acceptance_criteria": item["acceptance_criteria"] if item is not None else [],
        "expected_evidence": item["expected_evidence"] if item is not None else [],
        "phase_number": item["phase_number"] if item is not None else None,
        "state": state,
        "needs_person": needs_person(state, human_action_required=human_action_required),
        "unreported_since": unreported_since,
        "returned": returned_view(returned),
        "read_only": read_only,
        "can_comment": can_comment,
    }


def unreported_entry(ticket: UnreportedTicket) -> UnreportedEntry:
    return {
        "id": ticket.card.id,
        "key": ticket.card.ticket_key,
        "title": ticket.card.title,
        "loop_id": ticket.loop_id,
        "loop_key": ticket.loop_key,
        "taken_at": ticket.taken_at,
    }


def card_sort(sort: str) -> CardSort:
    """A sort column the list knows; anything else sorts by position."""
    match sort:
        case "created_at" | "updated_at" | "due_at" | "title":
            return sort
        case _:
            return "position"
