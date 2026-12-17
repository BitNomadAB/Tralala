"""Deleting a board for good: only an archived one the confirmation names, and its files first,
under the board's lock, refused with what is left when something still holds a file."""

from __future__ import annotations

from ..core.config import Settings
from ..core.errors import Conflict, ValidationFailure
from ..core.identifiers import canonical_board_id
from ..core.platform import remove_tree
from ..db.generated.registry import BoardsRow
from ..repositories.board_files import BoardFiles


def check_deletable(row: BoardsRow, confirm_name: str) -> None:
    """Only an archived board is deleted, and only when the confirmation names it."""
    if row.status != "archived":
        raise Conflict("Archive the board before permanently deleting it")
    if confirm_name.strip() != row.name:
        raise ValidationFailure("Confirmation name does not match the board name")


def remove_board_files(files: BoardFiles, settings: Settings, board_id: str) -> None:
    board_id = canonical_board_id(board_id)
    profile = settings.file_profile
    with files.locked(board_id):
        try:
            files.delete_database(board_id)
            remove_tree(settings.backups_dir / board_id, profile=profile)
        except OSError as exc:
            # The board survives on purpose: it still has data, and the operator can retry once
            # whatever held the file has let go. Naming the leftover directory is the useful
            # part, and it is relative so the response stays free of absolute paths.
            raise Conflict(
                "The board's files could not all be removed, so the board was not deleted",
                code="board_files_busy",
                details={
                    "leftover": f"boards/{board_id}",
                    "backups_leftover": f"backups/{board_id}",
                    "reason": type(exc).__name__,
                    "errno": getattr(exc, "errno", None),
                    "winerror": getattr(exc, "winerror", None),
                    "platform_profile": profile,
                },
            ) from exc
