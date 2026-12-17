"""Tickets: the cards of a Loop's Kanban, their labels and the counts a card shows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol, TypedDict

from ..db.generated.board import CardsRow, LabelsRow, LoopPlanItemsRow

CARD_EDITABLE: Final = (
    "list_id",
    "position",
    "title",
    "description",
    "summary",
    "summary_source",
    "summary_basis_sha256",
    "priority",
    "due_at",
    "completed_at",
    "human_confirmed_at",
    "human_confirmed_by_actor_id",
    "assignee_actor_id",
    "assignee_type",
    "assignee_name",
    "assigned_at",
    "assigned_by_actor_id",
    "workplace",
    "waiting_for",
    "waiting_reason",
    "waiting_set_at",
    "waiting_set_by",
    "waiting_stop",
    "face",
    "version",
    "updated_at",
)
"""The columns ``CardRepository.update`` may set: the keys of ``CardChanges``."""

CARD_SORTS: Final = ("created_at", "updated_at", "due_at", "title")
"""The columns a card list may be sorted by besides its position."""

type CardSort = Literal["position", "created_at", "updated_at", "due_at", "title"]


class CardChanges(TypedDict, total=False):
    """A card edit: only the columns present are written."""

    list_id: str
    position: int
    title: str
    description: str
    summary: str
    summary_source: str
    summary_basis_sha256: str
    priority: str
    due_at: str | None
    completed_at: str | None
    human_confirmed_at: str | None
    human_confirmed_by_actor_id: str | None
    assignee_actor_id: str | None
    assignee_type: str | None
    assignee_name: str | None
    assigned_at: str | None
    assigned_by_actor_id: str | None
    workplace: str
    waiting_for: str
    waiting_reason: str
    waiting_set_at: str | None
    waiting_set_by: str | None
    waiting_stop: str | None
    face: str
    version: int
    updated_at: str


@dataclass(frozen=True, slots=True)
class AssignedTo:
    """The cards assigned to one actor."""

    actor_id: str


type AssigneeFilter = Literal["unassigned"] | AssignedTo
"""Whom a card list keeps: the cards nobody has, or those of one actor."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CardQuery:
    """The cards of one Loop a list asks for; every field that is set narrows the result."""

    loop_id: str
    include_archived: bool = False
    list_id: str | None = None
    contains: str | None = None
    """Text in the title or the description (SQL ``LIKE``, so ``%`` and ``_`` are wildcards)."""
    label: str | None = None
    """A label's id or name."""
    priority: str | None = None
    due_before: str | None = None
    overdue_at: str | None = None
    """Open cards due before this moment."""
    completed: bool | None = None
    assignee: AssigneeFilter | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class CardCounts:
    checklist_total: int
    checklist_completed: int
    comment_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class TicketProgress:
    """A Loop's delivery Tickets (``CardRepository.progress`` says which): all, completed,
    and archived before completion."""

    total: int
    completed: int
    archived_incomplete: int


@dataclass(frozen=True, slots=True, kw_only=True)
class BoardTicket:
    """A card with the Loop that owns it, for the board-wide Ticket list."""

    card: CardsRow
    loop_key: str
    loop_name: str
    loop_stage: str


@dataclass(frozen=True, slots=True, kw_only=True)
class UnreportedTicket:
    """A card an actor took and has not reported on since, with the Loop that owns it.

    ``taken_at`` is the time of the actor's first ``card.moved`` on the card."""

    card: CardsRow
    loop_id: str
    loop_key: str
    loop_name: str
    taken_at: str


class CardRepository(Protocol):
    def get(self, card_id: str) -> CardsRow | None: ...

    def by_key(self, ticket_key: str) -> CardsRow | None:
        """The card that carries this Ticket key (unique on the board), archived or not."""
        ...

    def by_key_any_case(self, ticket_key: str) -> CardsRow | None:
        """``by_key`` with ASCII letter case ignored (``COLLATE NOCASE``)."""
        ...

    def by_id_prefix(self, prefix: str) -> list[CardsRow]:
        """The cards whose id starts with ``prefix`` (a whole id is its own start), archived ones
        included, by id."""
        ...

    def count(self, query: CardQuery) -> int: ...

    def page(
        self, query: CardQuery, *, sort: CardSort, descending: bool, limit: int, offset: int
    ) -> list[CardsRow]:
        """``limit`` cards from ``offset``, by ``sort`` in the given direction, then by id."""
        ...

    def board_tickets(self, *, contains: str | None, limit: int) -> list[BoardTicket]:
        """Unarchived cards of open, unarchived Loops, by Loop sequence, position and id;
        ``contains`` matches the title or the Ticket key."""
        ...

    def unreported_by(self, actor_id: str) -> list[UnreportedTicket]:
        """The cards ``actor_id`` has taken and not reported on since, by ``taken_at`` and id.

        Taken: the actor logged a ``card.moved`` on the card, the card is neither completed nor
        archived, its Loop is neither completed, archived nor cancelled, and the card is not in
        the Loop's first unarchived list (by position and id); ``taken_at`` is the actor's first
        move. Reported: the actor wrote a comment on the card, or logged a ``card.wait_set`` on
        it, at ``taken_at`` or later; times are whole seconds, so a report in the second of the
        move counts. A wait is read from the log, because clearing it empties the card's
        ``waiting_set_by``; a completed card is not taken at all."""
        ...

    def unreported_since(self, card_ids: Sequence[str]) -> dict[str, str | None]:
        """For each card, the earliest ``taken_at`` of the keys that took it and have not reported
        on it since, else ``None``; every requested id is a key.

        ``unreported_by``'s rules, applied to every key at once: a key is an actor whose
        ``card.moved`` on the card was logged with ``actor_type`` ``agent`` (only the REST move and
        ``move_ticket`` move a card, and Tralala's own role agents never do), each key's
        ``taken_at`` is its own first move and only its own comment or ``card.wait_set`` reports.
        A person's move never marks a card."""
        ...

    def positions(self, list_id: str, *, exclude: str | None = None) -> list[tuple[str, int]]:
        """``(id, position)`` of the list's unarchived cards in display order, minus ``exclude``."""
        ...

    def highest_position(self, list_id: str) -> int:
        """The highest position in the list, archived cards included; 0 for an empty list."""
        ...

    def renumber(self, positions: Sequence[tuple[str, int]]) -> None:
        """Rewrite positions only; renumbering is not an edit, so ``updated_at`` stays."""
        ...

    def add(self, row: CardsRow) -> None: ...

    def update(self, card_id: str, changes: CardChanges) -> None: ...

    def sync_plan_item(self, item: LoopPlanItemsRow, *, now: str, summary_basis: str) -> None:
        """The card published from ``item`` (its id, and the item as its plan item) takes the
        item's title, instructions as description, actor, mode, human texts and Phase; its version
        stays. A non-empty plan summary replaces the card's (source ``plan``, written from
        ``summary_basis``); an empty one keeps it, and so does an empty face. Any other card is
        left alone."""
        ...

    def move(self, card_id: str, list_id: str, position: int, *, now: str) -> None:
        """The new list and position, and the next version."""
        ...

    def archive(self, card_id: str, *, now: str) -> None:
        """The archive time and the next version."""
        ...

    def restore(self, card_id: str, position: int, *, now: str) -> None:
        """Unarchived at ``position``, with the next version."""
        ...

    def manual(self, loop_id: str) -> list[CardsRow]:
        """The Loop's manual cards (not published from a plan), archived ones included, by
        creation time and id."""
        ...

    def manual_of_loops(self, loop_ids: Sequence[str]) -> list[CardsRow]:
        """``manual`` of each Loop named, in one statement: by Loop id, then creation time and
        id."""
        ...

    def planned(self, loop_id: str) -> list[CardsRow]:
        """The Loop's cards published from a plan (a plan item behind them), archived ones
        included, by creation time and id."""
        ...

    def additions(self, card_ids: Sequence[str]) -> dict[str, int]:
        """How much was added to each card after it was created: its comments, checklists,
        attachments, notes and discussions together; every requested id is a key."""
        ...

    def delete(self, card_id: str) -> None:
        """The card, with every row that hangs on it (its labels, comments, checklists,
        attachments, notes and discussions); a QA cycle that named it keeps the cycle."""
        ...

    def completed_tickets(self, loop_id: str) -> int:
        """Completed Ticket and QA cards of the Loop, archived ones included."""
        ...

    def progress(self, loop_id: str | None) -> dict[str, TicketProgress]:
        """Delivery Tickets per Loop id (every Loop when ``loop_id`` is None), and in a Loop
        without a plan (``current_plan_id`` NULL) its manual cards with them, since those are its
        Tickets; a Loop with a plan counts no manual card. A Loop without any is absent."""
        ...

    def labels(self, card_ids: Sequence[str]) -> dict[str, list[LabelsRow]]:
        """Each card's labels by name; every requested id is a key."""
        ...

    def set_labels(self, card_id: str, label_ids: Sequence[str]) -> None:
        """Replace the card's labels; a repeated id is stored once."""
        ...

    def counts(self, card_ids: Sequence[str]) -> dict[str, CardCounts]:
        """Each card's checklist items (all, completed) and comments; every requested id is a
        key."""
        ...
