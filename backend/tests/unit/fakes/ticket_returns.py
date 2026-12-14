"""``TicketReturnRepository`` over a ``BoardState``: the returns in insertion order, with the keys
and checks of ``ticket_returns`` (revision 0032) enforced as the database would."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from app.db.generated.board import TicketReturnsRow
from tests.unit.fakes.registry import ConstraintError

if TYPE_CHECKING:
    from tests.unit.fakes.board import BoardState

REASON_MAX = 2000


def _check(row: TicketReturnsRow, state: BoardState) -> None:
    """The CHECK, the foreign keys and the partial unique index ``ux_ticket_returns_open``."""
    if not row.reason.strip() or len(row.reason) > REASON_MAX:
        raise ConstraintError("ticket_returns breaks ck_ticket_returns_reason")
    if row.card_id not in state.cards:
        raise ConstraintError(f"ticket_returns: no card {row.card_id}")
    if row.loop_id not in state.loops:
        raise ConstraintError(f"ticket_returns: no loop {row.loop_id}")
    if row.from_list_id is not None and row.from_list_id not in state.lists:
        raise ConstraintError(f"ticket_returns: no list {row.from_list_id}")
    for other in state.returns:
        if other.id == row.id:
            raise ConstraintError(f"ticket_returns {row.id} exists")
        if (
            row.resolved_at is None
            and other.resolved_at is None
            and other.card_id == row.card_id
        ):
            raise ConstraintError("ticket_returns: a second open return of the card")


class FakeTicketReturnRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def open_for(self, card_id: str) -> TicketReturnsRow | None:
        return next(
            (
                row
                for row in self._state.returns
                if row.card_id == card_id and row.resolved_at is None
            ),
            None,
        )

    def open_for_cards(self, card_ids: Sequence[str]) -> dict[str, TicketReturnsRow]:
        wanted = set(card_ids)
        return {
            row.card_id: row
            for row in self._state.returns
            if row.card_id in wanted and row.resolved_at is None
        }

    def for_card(self, card_id: str) -> list[TicketReturnsRow]:
        rows = [row for row in self._state.returns if row.card_id == card_id]
        return sorted(rows, key=lambda row: row.created_at)

    def add(self, row: TicketReturnsRow) -> None:
        _check(row, self._state)
        self._state.returns.append(row)

    def resolve(self, card_id: str, *, now: str) -> None:
        self._state.returns = [
            row.__replace__(resolved_at=now)
            if row.card_id == card_id and row.resolved_at is None
            else row
            for row in self._state.returns
        ]
