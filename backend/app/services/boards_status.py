"""A board's status on its registry row: the statuses there are, and which of them take writes."""

from __future__ import annotations

from typing import Protocol

from ..core.errors import Conflict, ValidationFailure
from ..db.generated.registry import BoardsRow

ALLOWED_STATUSES = {"active", "archived", "maintenance", "error", "migration_failed"}


class BoardChecks(Protocol):
    """What a service needs from BoardService: the board is registered, and it takes writes. Each
    check answers the board's registry row."""

    def require_row(self, board_id: str) -> BoardsRow: ...

    def ensure_active(self, board_id: str) -> BoardsRow: ...


def board_status(row: BoardsRow) -> str:
    """The board's status from its registry row."""
    return row.status


def check_status_filter(status: str | None) -> None:
    if status and status not in ALLOWED_STATUSES:
        raise ValidationFailure(
            "Unknown board status",
            details={"allowed": sorted(ALLOWED_STATUSES)},
        )


def require_takes_writes(row: BoardsRow) -> None:
    """An archived board, one whose migration failed, and one in maintenance or in error take no
    writes."""
    if row.status == "archived":
        raise Conflict("Board is archived", code="board_archived")
    if row.status == "migration_failed":
        raise Conflict(
            "Board migration failed; writes are blocked until it is repaired",
            code="board_migration_failed",
        )
    if row.status in {"maintenance", "error"}:
        raise Conflict("Board is not available", details={"status": row.status})
