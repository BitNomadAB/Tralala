"""``BoardWorkRepository`` over SQLAlchemy."""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db.generated.registry import BOARD_WORK_COLUMNS, BoardWorkRow

_SELECT_WORK = (
    f"SELECT {sql.column_list(BOARD_WORK_COLUMNS)}"  # noqa: S608 - from BOARD_WORK_COLUMNS
    " FROM board_work"
)
_ON_BOARD = text(
    f"{_SELECT_WORK} WHERE board_id = :board_id AND worked_at >= :since"
    " ORDER BY worked_at DESC, actor_id"
)
_ON_BOARDS = text(
    f"{_SELECT_WORK} WHERE board_id IN :board_ids AND worked_at >= :since"
    " ORDER BY worked_at DESC, board_id, actor_id"
).bindparams(bindparam("board_ids", expanding=True))
_OF_ACTOR = text(
    f"{_SELECT_WORK} WHERE actor_id = :actor_id AND worked_at >= :since"
    " ORDER BY worked_at DESC, board_id"
)
_EVERYWHERE = text(
    f"{_SELECT_WORK} WHERE worked_at >= :since ORDER BY worked_at DESC, board_id, actor_id"
)
_RECORD = text(
    "INSERT INTO board_work (actor_id, board_id, worked_at)"
    " VALUES (:actor_id, :board_id, :worked_at)"
    " ON CONFLICT(actor_id, board_id) DO UPDATE SET"
    "  worked_at = max(board_work.worked_at, excluded.worked_at)"
)


class SqlBoardWorkRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def record(self, row: BoardWorkRow) -> None:
        self._connection.execute(
            _RECORD,
            {"actor_id": row.actor_id, "board_id": row.board_id, "worked_at": row.worked_at},
        )

    def on_board(self, board_id: str, *, since: str) -> list[BoardWorkRow]:
        result = self._connection.execute(
            _ON_BOARD, {"board_id": board_id, "since": since}
        ).mappings()
        return [BoardWorkRow.from_mapping(row) for row in result]

    def on_boards(self, board_ids: Collection[str], *, since: str) -> list[BoardWorkRow]:
        if not board_ids:
            return []
        result = self._connection.execute(
            _ON_BOARDS, {"board_ids": list(board_ids), "since": since}
        ).mappings()
        return [BoardWorkRow.from_mapping(row) for row in result]

    def of_actor(self, actor_id: str, *, since: str) -> list[BoardWorkRow]:
        result = self._connection.execute(
            _OF_ACTOR, {"actor_id": actor_id, "since": since}
        ).mappings()
        return [BoardWorkRow.from_mapping(row) for row in result]

    def everywhere(self, *, since: str) -> list[BoardWorkRow]:
        result = self._connection.execute(_EVERYWHERE, {"since": since}).mappings()
        return [BoardWorkRow.from_mapping(row) for row in result]
