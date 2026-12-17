"""A POC decision record as the API answers it, with its Ticket, its feedback Ticket and how a
key carried its answer, and the shapes of a Loop's list and of answering every open record."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypedDict

from ..db.generated.board import CardsRow, PocDecisionsRow
from .poc_decision_rules import LoopProgress, PocCounts, is_due, mark_of


class PocActor(TypedDict):
    name: str
    type: str


class PocTicketRef(TypedDict):
    id: str
    key: str | None


class PocTakenThrough(TypedDict):
    """The key a person's answer came through: its name at the time and how it carried the
    answer (``editor_form`` or ``fasttrack_key``)."""

    key_name: str
    channel: str


class PocDecisionEntry(TypedDict):
    """A record as the API answers it."""

    id: str
    key: str
    loop_id: str
    card_id: str | None
    ticket_key: str | None
    ticket_title: str | None
    phase_number: int | None
    phase_complete: bool | None
    kind: str
    title: str
    chosen: str
    reason: str
    alternative: str
    change_path: str
    missing: str
    builds_on: str
    built_on: bool
    details: str
    status: str
    feedback: str
    feedback_ticket: PocTicketRef | None
    due: bool
    created_at: str
    created_by: PocActor
    answered_at: str | None
    answered_by_name: str | None
    taken_through: PocTakenThrough | None


class PocDecisionRecorded(PocDecisionEntry):
    """A record as ``record`` answers it: ``deduplicated`` when the same open one existed."""

    deduplicated: bool


class PocDecisionList(TypedDict):
    """A Loop's records in review order, and the counts over all of them."""

    items: list[PocDecisionEntry]
    counts: PocCounts


class PocDecisionBulkResult(TypedDict):
    """The result of marking every open record in a Loop as OK."""

    answered_count: int
    answered_keys: list[str]
    left_open_keys: list[str]
    counts: PocCounts


def decision_entry(
    row: PocDecisionsRow, cards: Mapping[str, CardsRow], progress: LoopProgress
) -> PocDecisionEntry:
    """The record with its Ticket (key, title, Phase) and its feedback Ticket as ``cards`` holds
    them, and whether it is due by ``progress``."""
    card = cards.get(row.card_id) if row.card_id is not None else None
    phase = progress.phases.get(row.card_id) if row.card_id is not None else None
    feedback = cards.get(row.feedback_card_id) if row.feedback_card_id is not None else None
    feedback_ticket: PocTicketRef | None = None
    if row.feedback_card_id is not None:
        key = feedback.ticket_key if feedback is not None else None
        feedback_ticket = {"id": row.feedback_card_id, "key": key}
    mark = mark_of(row)
    return {
        "id": row.id,
        "key": row.key,
        "loop_id": row.loop_id,
        "card_id": row.card_id,
        "ticket_key": card.ticket_key if card is not None else None,
        "ticket_title": card.title if card is not None else None,
        "phase_number": phase.number if phase is not None else None,
        "phase_complete": phase.complete if phase is not None else None,
        "kind": row.kind,
        "title": row.title,
        "chosen": row.chosen,
        "reason": row.reason,
        "alternative": row.alternative,
        "change_path": row.change_path,
        "missing": row.missing,
        "builds_on": row.builds_on,
        "built_on": mark.built_on,
        "details": row.details,
        "status": row.status,
        "feedback": row.feedback,
        "feedback_ticket": feedback_ticket,
        "due": is_due(mark, progress),
        "created_at": row.created_at,
        "created_by": {"name": row.created_by_name, "type": row.created_by_type},
        "answered_at": row.answered_at,
        "answered_by_name": row.answered_by_name,
        "taken_through": taken_through_of(row),
    }


def taken_through_of(row: PocDecisionsRow) -> PocTakenThrough | None:
    """The key the row's answer came through, or ``None`` for one a signed-in person gave in
    Tralala, an open record and an answer stored before revision 0034."""
    if row.answered_through_channel is None or row.answered_through_key_name is None:
        return None
    return {"key_name": row.answered_through_key_name, "channel": row.answered_through_channel}
