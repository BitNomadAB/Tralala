"""A board's status on its registry row: the statuses there are, and which of them take writes."""

from __future__ import annotations

from ..core.errors import Conflict, ValidationFailure
from ..db.generated.registry import BoardsRow

ALLOWED_STATUSES = {"active", "archived", "maintenance", "error", "migration_failed"}


def board_status(row: object) -> str | None:
    """The board's status from its registry row, or None for anything else."""
    return row.status if isinstance(row, BoardsRow) else None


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
