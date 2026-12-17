"""Publishing a plan onto the Kanban: the stored plan as publishing reads it back, the card a
planned Ticket becomes, and the cards an earlier plan published that a new one leaves out."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import NotRequired, TypedDict

from pydantic import TypeAdapter

from ..db.generated.board import CardsRow
from ..repositories.board import BoardRepositories
from .loop_plans_canonical import PublishedTicket
from .ticket_face import face_to_text, make_face
from .ticket_summaries import summary_basis


# What publishing reads back from a stored payload; any other key is left alone.
class StoredTicket(TypedDict):
    id: str
    key: str
    title: str
    summary: NotRequired[str]  # absent from a plan stored before Tickets had summaries
    instructions: str
    priority: str
    required_actor: str
    execution_mode: str
    human_action_reason: str
    human_instructions: str
    # absent from a plan stored before Tickets said where their work is done and what they wait for
    workplace: NotRequired[str]
    waiting_for: NotRequired[str]
    waiting_reason: NotRequired[str]
    labels: NotRequired[list[str]]
    # absent from a plan stored before Tickets had a face for people
    why: NotRequired[str]
    if_skipped: NotRequired[str]
    pros: NotRequired[list[str]]
    cons: NotRequired[list[str]]
    steps: NotRequired[list[str]]


class StoredPhase(TypedDict):
    id: str
    tickets: list[StoredTicket]


class StoredPlan(TypedDict):
    phases: list[StoredPhase]


STORED_PLAN = TypeAdapter(StoredPlan)


def untouched(card: CardsRow, additions: int) -> bool:
    """Whether nobody has worked on a published card: it was never changed (version 1), nobody
    has it, it is not completed, confirmed or archived, and nothing was added to it (a comment, a
    checklist, an attachment, a note or a discussion)."""
    return (
        card.version == 1
        and card.assignee_actor_id is None
        and card.completed_at is None
        and card.human_confirmed_at is None
        and card.archived_at is None
        and additions == 0
    )


def replace_earlier_cards(
    repos: BoardRepositories, loop_id: str, planned: Collection[str]
) -> tuple[list[PublishedTicket], list[PublishedTicket]]:
    """The cards an earlier plan of the Loop published that ``planned`` leaves out: the
    untouched ones are deleted and the others stay. Answers both, in creation order."""
    earlier = [card for card in repos.cards.planned(loop_id) if card.plan_item_id not in planned]
    additions = repos.cards.additions([card.id for card in earlier])
    removed: list[PublishedTicket] = []
    kept: list[PublishedTicket] = []
    for card in earlier:
        entry: PublishedTicket = {"id": card.id, "key": card.ticket_key or card.id}
        if untouched(card, additions.get(card.id, 0)):
            repos.cards.delete(card.id)
            removed.append(entry)
        else:
            kept.append(entry)
    return removed, kept


@dataclass(frozen=True, slots=True)
class CardPlacement:
    """Where and when a planned Ticket's card is published: its Loop, column and position, its
    Phase and plan, the moment and who publishes it."""

    loop_id: str
    list_id: str
    position: int
    phase_id: str
    plan_id: str
    now: str
    publisher: str


def planned_card(ticket: StoredTicket, placement: CardPlacement) -> CardsRow:
    """The Ticket card a planned Ticket becomes; it carries the plan item's identity, the
    RoadMap's summary and face of it and its starting workplace and wait (set by whoever published
    the plan, when the plan gave one). A plan stored before the face existed publishes none."""
    now = placement.now
    summary = ticket.get("summary", "")
    waiting_for = ticket.get("waiting_for", "nothing")
    waiting = waiting_for != "nothing"
    return CardsRow(
        id=ticket["id"],
        list_id=placement.list_id,
        title=ticket["title"],
        description=ticket["instructions"],
        position=placement.position,
        priority=ticket["priority"],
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
        loop_id=placement.loop_id,
        phase_id=placement.phase_id,
        plan_item_id=ticket["id"],
        ticket_key=ticket["key"],
        kind="ticket",
        required_actor=ticket["required_actor"],
        execution_mode=ticket["execution_mode"],
        human_action_reason=ticket["human_action_reason"],
        human_instructions=ticket["human_instructions"],
        human_confirmed_at=None,
        human_confirmed_by_actor_id=None,
        plan_revision_id=placement.plan_id,
        summary=summary,
        summary_source="plan" if summary else "",
        summary_basis_sha256=(
            summary_basis(ticket["title"], ticket["instructions"]) if summary else ""
        ),
        workplace=ticket.get("workplace", "unknown"),
        waiting_for=waiting_for,
        waiting_reason=ticket.get("waiting_reason", "") if waiting else "",
        waiting_set_at=now if waiting else None,
        waiting_set_by=placement.publisher if waiting else None,
        face=face_to_text(
            make_face(
                why=ticket.get("why", ""),
                if_skipped=ticket.get("if_skipped", ""),
                pros=ticket.get("pros", []),
                cons=ticket.get("cons", []),
                steps=ticket.get("steps", []),
            )
        ),
        waiting_stop=None,
    )
