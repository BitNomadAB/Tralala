"""A board's reference material, as ``BoardReferenceService``, the generation runs and the
discussions use it: immutable revisions whose status moves, and the revision a thread was opened
with."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..db.generated.board import BoardReferenceRevisionsRow


@dataclass(frozen=True, slots=True, kw_only=True)
class ReferenceStatus:
    """A revision's new status and, for a person's decision, who took it and when (all three
    ``None`` when no person decided, as when a newer revision supersedes an older one)."""

    status: str
    decided_by_actor_id: str | None = None
    decided_by_name: str | None = None
    decided_at: str | None = None


class BoardReferenceRepository(Protocol):
    def current(self) -> BoardReferenceRevisionsRow | None:
        """The revision the agents get: the newest with status ``current`` (there is at most
        one)."""
        ...

    def pending(self) -> BoardReferenceRevisionsRow | None:
        """The proposal waiting for a person: the newest with status ``proposed`` (there is at
        most one)."""
        ...

    def get(self, revision_id: str) -> BoardReferenceRevisionsRow | None: ...

    def latest_number(self) -> int:
        """The highest revision number on the board, 0 before the first revision."""
        ...

    def add(self, row: BoardReferenceRevisionsRow) -> None: ...

    def set_status(self, revision_id: str, change: ReferenceStatus) -> None: ...

    def for_discussion(self, discussion_id: str) -> BoardReferenceRevisionsRow | None:
        """The revision that was current when the thread was opened; None when the board had
        none then."""
        ...

    def capture(self, discussion_id: str, revision_id: str, captured_at: str) -> None:
        """Remember that the thread was opened while ``revision_id`` was current."""
        ...


__all__ = ["BoardReferenceRepository", "ReferenceStatus"]
