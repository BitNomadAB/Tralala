"""What ``GET /api/v1/find`` answers: the text, how it was read, and the groups of what it found
(``services/find.py``)."""

from __future__ import annotations

from typing import Literal

from .boards import BoardStatus
from .common import OutModel


class DirectHitOut(OutModel):
    """The thing an id names, with what the web needs to open it."""

    type: Literal["ticket", "loop", "poc_decision", "discussion"]
    board_id: str
    board_name: str
    loop_id: str | None
    loop_key: str | None
    loop_name: str | None
    card_id: str | None
    ticket_key: str | None
    poc_decision_id: str | None
    poc_key: str | None
    discussion_id: str | None
    title: str


class BoardHitOut(OutModel):
    """A project board whose name or description holds the text; an archived one is found too,
    and its status says so."""

    board_id: str
    board_name: str
    description: str
    status: BoardStatus


class DiscussionHitOut(OutModel):
    """A discussion that points at the Ticket, is on it or mentions the text; ``card_id``,
    ``ticket_key`` and ``loop_id`` name the Ticket it is on, all null for one on the board."""

    board_id: str
    board_name: str
    discussion_id: str
    title: str
    status: Literal["open", "closed"]
    card_id: str | None
    ticket_key: str | None
    loop_id: str | None
    last_activity_at: str
    reason: Literal["refers_to_ticket", "on_ticket", "mentions_text"]


class TicketHitOut(OutModel):
    """Another Ticket that mentions the text, and where: its title, its description or a
    comment."""

    board_id: str
    board_name: str
    loop_id: str
    loop_key: str
    loop_name: str
    card_id: str
    ticket_key: str | None
    title: str
    found_in: Literal["title", "description", "comment"]


class FindOut(OutModel):
    query: str
    kind: Literal["id", "words"]
    direct: list[DirectHitOut]
    boards: list[BoardHitOut]
    boards_truncated: bool
    discussions: list[DiscussionHitOut]
    discussions_truncated: bool
    tickets: list[TicketHitOut]
    tickets_truncated: bool
    board_count: int
    truncated: bool
