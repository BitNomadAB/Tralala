"""The installation's own log in the registry: its rows (``log_entries``) and the number of days it
keeps them (``log_settings``, at most one row).

This is the writing side: the log's writer appends a batch, and its purge counts the rows and
removes the oldest, a bounded number per call so one transaction stays short. The reading side (a
page of rows by filter and sort) is added here when the page is built.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from ..db.generated.registry import LogSettingsRow

LOG_SETTINGS_ID: Final = 1
"""The id of the one row ``log_settings`` may hold."""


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

    def settings(self) -> LogSettingsRow | None:
        """The number of days a person set, or None when nobody has."""
        ...

    def save_settings(self, row: LogSettingsRow) -> None:
        """Insert the one row, or replace it (``row.id`` is :data:`LOG_SETTINGS_ID`)."""
        ...
