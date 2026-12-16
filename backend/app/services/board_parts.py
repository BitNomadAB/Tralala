"""What the label, checklist and comment services share: the board checks, the store, the clock
and the id source, and the activity entry each write leaves.

The services reach the board database only through the board unit of work and the board's registry
row through ``BoardChecks``; the clock and the id source are passed in, so every rule runs in a unit
test without a database.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from uuid import uuid4

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from .activity import activity_entry
from .lists import BoardChecks


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_uuid() -> str:
    return str(uuid4())


class BoardParts:
    """What the label, checklist and comment services share: the board checks, the store, the clock
    and the id source."""

    def __init__(
        self,
        boards: BoardChecks,
        store: BoardUnitOfWork,
        *,
        clock: Callable[[], datetime] = utc_now,
        new_id: Callable[[], str] = new_uuid,
    ) -> None:
        self.boards = boards
        self.store = store
        self._clock = clock
        self._new_id = new_id

    def _now(self) -> str:
        return iso_utc(self._clock())

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        *,
        action: str,
        entity_type: str,
        entity_id: str,
        changes: Mapping[str, object],
    ) -> None:
        repos.activity.add(
            activity_entry(
                actor,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                changes=changes,
                entry_id=self._new_id(),
                timestamp=self._now(),
            )
        )


__all__ = ["BoardParts", "new_uuid", "utc_now"]
