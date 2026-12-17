"""The registry's row for each board and its cached dashboard counters.

A board's data lives in its own database; the registry holds what is known before that database is
opened (name, status, schema state) and the counters measured from it, so a dashboard does not open
every board file.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, TypedDict

from ..db.generated.registry import BoardsRow, BoardStatsRow

# The columns a board list may be sorted by, as the page formats them into its SQL text.
BOARD_SORTS = ("name", "status", "created_at", "updated_at")

# The columns of ``BoardChanges``, as the update formats them into its SQL text (core/sql.py).
BOARD_EDITABLE = (
    "name",
    "description",
    "status",
    "archived_at",
    "schema_version",
    "schema_revision",
    "workflow_mode",
    "default_execution_policy",
)


class BoardChanges(TypedDict, total=False):
    """The columns of a board row that change after it is created; ``updated_at`` always does."""

    name: str
    description: str
    status: str
    archived_at: str | None
    schema_version: int
    schema_revision: str | None
    workflow_mode: str
    default_execution_policy: str


class BoardRowRepository(Protocol):
    """Board rows. A project board is every board that is not the global one (``is_global``): the
    list and its count only ever see project boards, while ``all`` and ``with_status`` see every
    board, the global one included."""

    def get(self, board_id: str) -> BoardsRow | None: ...

    def get_global(self) -> BoardsRow | None:
        """The global board, the one row with ``is_global`` 1 (the schema allows at most one)."""
        ...

    def count_projects(self, *, status: str | None, contains: str | None) -> int:
        """Project boards with that status (any when None) whose name or description contains the
        text (SQLite ``LIKE``: ASCII letters ignore case, ``%`` and ``_`` are wildcards)."""
        ...

    def page_projects(
        self,
        *,
        status: str | None,
        contains: str | None,
        sort: str,
        descending: bool,
        limit: int,
        offset: int,
    ) -> list[BoardsRow]:
        """The project boards ``count_projects`` counts, ordered by ``sort`` (one of
        ``BOARD_SORTS``) and then by name, ``limit`` of them from ``offset``."""
        ...

    def all(self) -> list[BoardsRow]:
        """Every board, the global one included, in the table's own order."""
        ...

    def with_status(self, status: str) -> list[BoardsRow]:
        """Every board in that status, the global one included, in the table's own order."""
        ...

    def ids_in_creation_order(self) -> list[str]:
        """The id of every board, the global one included, oldest first and by id on a tie."""
        ...

    def add(self, row: BoardsRow) -> None: ...

    def update(self, board_id: str, changes: BoardChanges, *, now: str) -> None:
        """Write ``changes`` (at least one) and set ``updated_at`` to ``now``."""
        ...

    def delete(self, board_id: str) -> None:
        """Delete the row; its counters and its agent and repository links go with it."""
        ...


class BoardStatsRepository(Protocol):
    def for_boards(self, board_ids: Sequence[str]) -> dict[str, BoardStatsRow]:
        """The stored counters of those boards that have them, by board id."""
        ...

    def store(self, row: BoardStatsRow) -> None:
        """Insert the board's counters, or replace the ones stored."""
        ...

    def forget(self, board_id: str) -> None: ...
