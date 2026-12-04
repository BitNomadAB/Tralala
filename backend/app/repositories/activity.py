"""The board's activity log."""

from __future__ import annotations

from typing import Protocol, TypedDict

from ..db.generated.board import ActivityLogRow


class ActivityQuery(TypedDict, total=False):
    """The entries a feed asks for: each key present must match exactly, except
    ``private_reader``, an actor id: the entries about a private thread that actor takes no part
    in are left out (``services/discussion_privacy``)."""

    entity_type: str
    entity_id: str
    actor_type: str
    action: str
    private_reader: str


class ActivityRepository(Protocol):
    def add(self, entry: ActivityLogRow) -> None: ...

    def count(self, query: ActivityQuery) -> int: ...

    def page(self, query: ActivityQuery, *, limit: int, offset: int) -> list[ActivityLogRow]:
        """Newest first (by timestamp, then id), ``limit`` entries from ``offset``."""
        ...
