"""The installation's own log in the registry: its rows (``log_entries``) and the number of days it
keeps them (``log_settings``, at most one row).

The writing side: the log's writer appends a batch, and its purge counts the rows and removes the
oldest, a bounded number per call so one transaction stays short. The reading side: the rows a
:class:`LogQuery` matches, how many and one page of them in a stable order.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from ..db.generated.registry import LogEntriesRow, LogSettingsRow

LOG_SETTINGS_ID: Final = 1
"""The id of the one row ``log_settings`` may hold."""

LOG_SORTS: Final = ("ts", "status", "duration_ms", "outcome")
"""The columns a page of the log may be sorted by, as the page formats them into its SQL text."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LogQuery:
    """Which rows of the log: every condition that is None matches every row.

    ``since`` and ``until`` are a row's ``ts`` form (``2026-12-03T10:00:00.000Z``), both included.
    ``contains`` is free text found anywhere in ``event``, ``path``, ``level``, ``error_code``,
    ``error_message``, ``error_type``, ``tool`` or ``request_id``: taken literally (``%`` and
    ``_`` are no wildcards), ASCII letters ignoring case.
    """

    since: str | None = None
    until: str | None = None
    outcome: str | None = None
    status: int | None = None
    contains: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class NewLogEntry:
    """A row of ``log_entries`` before it is stored: every column but ``id``, which SQLite gives."""

    ts: str
    level: str
    outcome: str
    event: str
    logger: str
    source: str = "server"
    request_id: str | None = None
    method: str | None = None
    path: str | None = None
    status: int | None = None
    duration_ms: float | None = None
    actor_id: str | None = None
    tool: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    error_type: str | None = None
    trace_json: str | None = None
    extra_json: str | None = None


class LogRepository(Protocol):
    def append(self, entries: Sequence[NewLogEntry]) -> None:
        """Store the entries in their order; each gets the next id."""
        ...

    def count(self) -> int:
        """How many rows the log holds."""
        ...

    def oldest_ts(self) -> str | None:
        """The time of the oldest row, or None when the log is empty."""
        ...

    def delete_older_than(self, before: str, *, limit: int) -> int:
        """Remove at most ``limit`` rows whose ``ts`` is before ``before``, oldest first; how many
        were removed."""
        ...

    def delete_oldest_over(self, ceiling: int, *, limit: int) -> int:
        """Remove the oldest rows beyond the newest ``ceiling``, at most ``limit`` of them; how
        many were removed."""
        ...

    def count_matching(self, query: LogQuery) -> int:
        """How many rows ``query`` matches."""
        ...

    def page(
        self, query: LogQuery, *, sort: str, descending: bool, limit: int, offset: int
    ) -> list[LogEntriesRow]:
        """The rows ``query`` matches, ordered by ``sort`` (one of :data:`LOG_SORTS`), then by
        ``ts``, then by ``id``, all in the one direction, so the order is stable; ``limit`` of them
        from ``offset``. A missing value (``NULL``) sorts before every value, as SQLite sorts it."""
        ...

    def settings(self) -> LogSettingsRow | None:
        """The number of days a person set, or None when nobody has."""
        ...

    def save_settings(self, row: LogSettingsRow) -> None:
        """Insert the one row, or replace it (``row.id`` is :data:`LOG_SETTINGS_ID`)."""
        ...
