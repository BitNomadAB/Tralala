"""The installation's own log at the REST boundary: what the administrator's page reads.

The answers are built by ``services/private_log.py``; these models describe them in the OpenAPI
document.
"""

from __future__ import annotations

from typing import Literal

from .common import OutModel

LogOutcome = Literal["error", "refused", "ok"]
LogSource = Literal["server", "web"]


class LogTraceFrameOut(OutModel):
    file: str
    line: int
    function: str


class LogRowOut(OutModel):
    """A row of the log; ``trace`` and ``extra`` are read from the stored JSON."""

    id: int
    ts: str
    level: str
    outcome: LogOutcome
    source: LogSource
    event: str
    logger: str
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
    trace: list[LogTraceFrameOut] | None = None
    extra: dict[str, object] | None = None


class LogFactsOut(OutModel):
    """The log as a whole; ``max_rows`` is 0 when there is no ceiling of rows."""

    row_count: int
    oldest_ts: str | None = None
    keep_days: int
    max_rows: int
    build: str


class LogPageOut(OutModel):
    """One page of rows; ``meta.total`` is how many rows the filters match."""

    rows: list[LogRowOut]
    log: LogFactsOut
