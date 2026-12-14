"""The returns of a Ticket's work, as ``TicketReturnService``, the completion paths and the Ticket
reads use them: one row each time a person sent a Ticket back from its Loop's review column, open
until the Ticket is completed again."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ..db.generated.board import TICKET_RETURNS_COLUMNS, TicketReturnsRow


class TicketReturnRepository(Protocol):
    def open_for(self, card_id: str) -> TicketReturnsRow | None:
        """The Ticket's open return (``resolved_at`` NULL; there is at most one), or None."""
        ...

    def open_for_cards(self, card_ids: Sequence[str]) -> dict[str, TicketReturnsRow]:
        """The open return of each of the Tickets that has one, in one read; a Ticket without one
        is absent."""
        ...

    def for_card(self, card_id: str) -> list[TicketReturnsRow]:
        """Every return of the Ticket, oldest first, resolved ones included."""
        ...

    def add(self, row: TicketReturnsRow) -> None: ...

    def resolve(self, card_id: str, *, now: str) -> None:
        """Close the Ticket's open return at ``now``; nothing when it has none."""
        ...


__all__ = ["TICKET_RETURNS_COLUMNS", "TicketReturnRepository"]
