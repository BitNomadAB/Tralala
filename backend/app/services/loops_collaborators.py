"""What ``LoopService`` needs from the services beside it: the board checks with the refusal of a
Loop on the global board, and a Ticket as the API returns it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from .lists import BoardChecks

if TYPE_CHECKING:
    from .cards import CardEntry


class LoopBoards(BoardChecks, Protocol):
    """What LoopService needs from BoardService: the board checks, and that a new Loop goes on a
    project board (the global board holds threads, never a Loop)."""

    def require_project_board(self, board_id: str, action: str) -> object: ...


class TicketReader(Protocol):
    """What LoopService needs from CardService: a Ticket as the API returns it."""

    def get(self, board_id: str, loop_id: str, card_id: str) -> CardEntry: ...
