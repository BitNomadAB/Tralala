"""The installation's own log at the REST boundary: what the administrator's page reads.

The answers are built by ``services/private_log.py``; these models describe them in the OpenAPI
document.
"""

from __future__ import annotations

from typing import Final, Literal

from pydantic import Field, StrictInt

from .common import OutModel, StrictModel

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


class LogSettingsOut(OutModel):
    """How many days the log keeps its rows, the installation's default, the bounds a person may
    set it within, and the ceiling of rows (0 when there is none)."""

    keep_days: int
    default_keep_days: int
    min_days: int
    max_days: int
    max_rows: int


class LogSettingsUpdate(StrictModel):
    """The number of days; one outside ``min_days`` to ``max_days`` is refused with 422."""

    keep_days: StrictInt


CLIENT_ERROR_NAME_CHARS: Final = 200
CLIENT_ERROR_MESSAGE_CHARS: Final = 4000
CLIENT_ERROR_STACK_CHARS: Final = 16_000
CLIENT_ERROR_ROUTE_CHARS: Final = 300
CLIENT_ERROR_BUILD_CHARS: Final = 100
"""The longest text each field of a reported web error may hold; a longer one is refused with 422.
The web cuts its fields to these lengths before it sends them (``app/errorReporting.ts``), and the
row keeps less (``services/web_errors.py``)."""


class ClientErrorIn(StrictModel):
    """An error a page of the web caught: the error's name and message, React's component stack,
    the pattern of the route it happened on (``/boards/:boardId``, never the address with its ids)
    and the web's build (``unknown`` when it knows none). Unknown fields are refused."""

    name: str = Field(min_length=1, max_length=CLIENT_ERROR_NAME_CHARS)
    message: str = Field(max_length=CLIENT_ERROR_MESSAGE_CHARS)
    component_stack: str = Field(max_length=CLIENT_ERROR_STACK_CHARS)
    route: str = Field(min_length=1, max_length=CLIENT_ERROR_ROUTE_CHARS)
    build: str = Field(min_length=1, max_length=CLIENT_ERROR_BUILD_CHARS)
