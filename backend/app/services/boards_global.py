"""The installation's global board: its name, who creates it, its error codes, and the refusal of
what would make it a project."""

from __future__ import annotations

from ..core.context import ActorContext
from ..core.errors import Conflict
from ..db.generated.registry import BoardsRow

GLOBAL_BOARD_NAME = "Global threads"
GLOBAL_BOARD_DESCRIPTION = "Threads that belong to no project."
GLOBAL_BOARD_RESERVED = "global_board_reserved"
"""The error code of everything refused on the global board."""
GLOBAL_BOARD_MISSING = "global_board_missing"
"""The error code when the global board is asked for before a start made it."""

# Who creates the global board when the application starts: neither a person nor an agent key.
GLOBAL_BOARD_CREATOR = ActorContext(actor_id="system", actor_type="system", actor_name="Tralala")


def refuse_global(row: BoardsRow, action: str) -> None:
    """``409 global_board_reserved`` when ``row`` is the global board: it is not a project, so it
    is never archived, deleted, exported, duplicated, renamed, made a template or given a Loop."""
    if row.is_global == 1:
        raise Conflict(
            "The global threads board is not a project board, so this is not possible on it",
            code=GLOBAL_BOARD_RESERVED,
            details={"board_id": row.id, "action": action},
        )
