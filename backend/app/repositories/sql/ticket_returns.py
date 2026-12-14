"""``TicketReturnRepository`` over SQLAlchemy."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db.generated.board import TICKET_RETURNS_COLUMNS, TicketReturnsRow

_COLUMNS = sql.column_list(TICKET_RETURNS_COLUMNS)
_RETURN = f"SELECT {_COLUMNS} FROM ticket_returns"  # noqa: S608 - from TICKET_RETURNS_COLUMNS
_OPEN_FOR = text(f"{_RETURN} WHERE card_id = :card_id AND resolved_at IS NULL")
_OPEN_FOR_CARDS = text(
    f"{_RETURN} WHERE card_id IN :card_ids AND resolved_at IS NULL"
).bindparams(bindparam("card_ids", expanding=True))
_FOR_CARD = text(f"{_RETURN} WHERE card_id = :card_id ORDER BY created_at, rowid")
_ADD = text(
    "INSERT INTO ticket_returns (id, card_id, loop_id, from_list_id, reason, actor_id,"
    " actor_name, created_at, resolved_at)"
    " VALUES (:id, :card_id, :loop_id, :from_list_id, :reason, :actor_id, :actor_name,"
    " :created_at, :resolved_at)"
)
_RESOLVE = text(
    "UPDATE ticket_returns SET resolved_at = :now WHERE card_id = :card_id AND resolved_at IS NULL"
)


class SqlTicketReturnRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def open_for(self, card_id: str) -> TicketReturnsRow | None:
        row = self._connection.execute(_OPEN_FOR, {"card_id": card_id}).mappings().first()
        return None if row is None else TicketReturnsRow.from_mapping(row)

    def open_for_cards(self, card_ids: Sequence[str]) -> dict[str, TicketReturnsRow]:
        if not card_ids:
            return {}
        result = self._connection.execute(_OPEN_FOR_CARDS, {"card_ids": list(card_ids)})
        rows = [TicketReturnsRow.from_mapping(row) for row in result.mappings()]
        return {row.card_id: row for row in rows}

    def for_card(self, card_id: str) -> list[TicketReturnsRow]:
        result = self._connection.execute(_FOR_CARD, {"card_id": card_id}).mappings()
        return [TicketReturnsRow.from_mapping(row) for row in result]

    def add(self, row: TicketReturnsRow) -> None:
        self._connection.execute(
            _ADD,
            {
                "id": row.id,
                "card_id": row.card_id,
                "loop_id": row.loop_id,
                "from_list_id": row.from_list_id,
                "reason": row.reason,
                "actor_id": row.actor_id,
                "actor_name": row.actor_name,
                "created_at": row.created_at,
                "resolved_at": row.resolved_at,
            },
        )

    def resolve(self, card_id: str, *, now: str) -> None:
        self._connection.execute(_RESOLVE, {"card_id": card_id, "now": now})
