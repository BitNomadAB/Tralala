"""Which key has worked with which board: one row per key's actor and board, with the last time a
tool call of that key named the board (``board_work``)."""

from __future__ import annotations

from collections.abc import Collection
from typing import Protocol

from ..db.generated.registry import BoardWorkRow


class BoardWorkRepository(Protocol):
    def record(self, row: BoardWorkRow) -> None:
        """Insert the pair, or move its ``worked_at`` forward; an earlier time never replaces a
        later one."""
        ...

    def on_board(self, board_id: str, *, since: str) -> list[BoardWorkRow]:
        """The board's rows whose ``worked_at`` is at or after ``since``, newest first."""
        ...

    def on_boards(self, board_ids: Collection[str], *, since: str) -> list[BoardWorkRow]:
        """The rows of any of the boards whose ``worked_at`` is at or after ``since``, newest
        first; no board, no row."""
        ...

    def of_actor(self, actor_id: str, *, since: str) -> list[BoardWorkRow]:
        """The actor's rows whose ``worked_at`` is at or after ``since``, newest first."""
        ...

    def everywhere(self, *, since: str) -> list[BoardWorkRow]:
        """Every row whose ``worked_at`` is at or after ``since``, newest first."""
        ...
