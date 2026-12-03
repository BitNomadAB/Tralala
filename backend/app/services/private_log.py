"""The installation's own log for its administrator: a page of rows by filter and sort.

The rows are those ``services/log_store.py`` stores. Nothing here ever sends anything out of the
installation.

Only a signed-in person with the role admin reaches the log: a member, a key (an administrator's own
key too) and every internal actor get ``403 admin_required``. The check is the first line of every
method (:func:`require_admin`), so no route can forget it. There is no scope for it and no worker
tool.

What a request asks for is checked by pure functions before the repository sees it
(:func:`selection`, :func:`sort_column`, :func:`is_descending`), and a stored row is turned into its
answer by :func:`row_out`; the unit tests call them with fixed values.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Final, TypedDict

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import is_date, parse_moment_filter
from ..core.errors import Forbidden, ValidationFailure
from ..db.generated.registry import LogEntriesRow
from ..repositories.log_entries import LOG_SORTS, LogQuery
from ..repositories.registry import RegistryUnitOfWork
from .log_rows import OUTCOMES, timestamp

BUILD_UNKNOWN: Final = "unknown"
"""The build the log names until the build is stamped."""

DEFAULT_SORT: Final = "ts"
ORDER_ASC: Final = "asc"
ORDER_DESC: Final = "desc"
ORDERS: Final = (ORDER_ASC, ORDER_DESC)

_LAST_MILLISECOND: Final = timedelta(days=1, milliseconds=-1)


class LogTraceFrame(TypedDict):
    file: str
    line: int
    function: str


class LogRow(TypedDict):
    """A row of the log as an answer carries it: ``trace`` and ``extra`` read from their JSON."""

    id: int
    ts: str
    level: str
    outcome: str
    source: str
    event: str
    logger: str
    request_id: str | None
    method: str | None
    path: str | None
    status: int | None
    duration_ms: float | None
    actor_id: str | None
    tool: str | None
    error_code: str | None
    error_message: str | None
    error_type: str | None
    trace: list[LogTraceFrame] | None
    extra: dict[str, JsonValue] | None


class LogFacts(TypedDict):
    """The log as a whole: how many rows it holds, how far back it reaches, how long it keeps them,
    its ceiling of rows (0 when there is none) and the build that wrote it."""

    row_count: int
    oldest_ts: str | None
    keep_days: int
    max_rows: int
    build: str


class LogPage(TypedDict):
    """One page of rows, the log as a whole, and how many rows the filters match."""

    rows: list[LogRow]
    log: LogFacts
    total: int


@dataclass(frozen=True, slots=True, kw_only=True)
class LogFilters:
    """The filters as a request gives them, before they are checked: ``since`` is the parameter
    ``from`` and ``until`` the parameter ``to``."""

    since: str | None = None
    until: str | None = None
    outcome: str | None = None
    status: int | None = None
    q: str | None = None


def require_admin(actor: ActorContext) -> None:
    """A signed-in administrator, never a context that came through a key (``credential_id``)."""
    if not actor.is_admin or actor.credential_id is not None:
        raise Forbidden(
            "Only a signed-in administrator may read the installation's log",
            code="admin_required",
            details={"actor_type": actor.actor_type},
        )


def _bound(name: str, value: str | None, *, end: bool) -> str | None:
    """A ``from`` or ``to`` in a row's ``ts`` form, to the millisecond; a date alone stands for its
    whole day, so a ``to`` that is a date reaches the day's last millisecond."""
    moment = parse_moment_filter(name, value)
    if moment is None or value is None:
        return None
    if end and is_date(value.strip()):
        moment = moment + _LAST_MILLISECOND
    return timestamp(moment)


def selection(filters: LogFilters) -> LogQuery:
    """The rows the filters ask for. ``from`` and ``to`` are ISO 8601 and both included; the
    outcome is one of ``error``, ``refused`` and ``ok``; blank text asks for nothing. Anything
    else is ``422 validation_failed`` naming the parameter."""
    if filters.outcome is not None and filters.outcome not in OUTCOMES:
        raise ValidationFailure(
            f"outcome must be one of {', '.join(OUTCOMES)}",
            details={"outcome": filters.outcome, "allowed": list(OUTCOMES)},
        )
    text = (filters.q or "").strip()
    return LogQuery(
        since=_bound("from", filters.since, end=False),
        until=_bound("to", filters.until, end=True),
        outcome=filters.outcome,
        status=filters.status,
        contains=text or None,
    )


def sort_column(sort: str) -> str:
    """``sort`` when the log may be sorted by it (:data:`LOG_SORTS`); otherwise 422."""
    if sort not in LOG_SORTS:
        raise ValidationFailure(
            f"sort must be one of {', '.join(LOG_SORTS)}",
            details={"sort": sort, "allowed": list(LOG_SORTS)},
        )
    return sort


def is_descending(order: str) -> bool:
    """``desc`` or ``asc``; otherwise 422."""
    if order not in ORDERS:
        raise ValidationFailure(
            "order must be asc or desc", details={"order": order, "allowed": list(ORDERS)}
        )
    return order == ORDER_DESC


def _json(text: str | None) -> JsonValue:
    if text is None:
        return None
    try:
        value: JsonValue = json.loads(text)
    except ValueError:
        return None
    return value


def trace_frames(text: str | None) -> list[LogTraceFrame] | None:
    """A row's ``trace_json`` as its frames; None when it has none or cannot be read. A frame
    without a text ``file``, a whole ``line`` and a text ``function`` is left out."""
    value = _json(text)
    if not isinstance(value, list):
        return None
    frames: list[LogTraceFrame] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        file, line, function = item.get("file"), item.get("line"), item.get("function")
        if (
            isinstance(file, str)
            and isinstance(line, int)
            and not isinstance(line, bool)
            and isinstance(function, str)
        ):
            frames.append({"file": file, "line": line, "function": function})
    return frames


def extra_object(text: str | None) -> dict[str, JsonValue] | None:
    """A row's ``extra_json`` as its object; None when it has none or cannot be read."""
    value = _json(text)
    return value if isinstance(value, dict) else None


def row_out(row: LogEntriesRow) -> LogRow:
    """A stored row as an answer carries it."""
    return {
        "id": row.id,
        "ts": row.ts,
        "level": row.level,
        "outcome": row.outcome,
        "source": row.source,
        "event": row.event,
        "logger": row.logger,
        "request_id": row.request_id,
        "method": row.method,
        "path": row.path,
        "status": row.status,
        "duration_ms": row.duration_ms,
        "actor_id": row.actor_id,
        "tool": row.tool,
        "error_code": row.error_code,
        "error_message": row.error_message,
        "error_type": row.error_type,
        "trace": trace_frames(row.trace_json),
        "extra": extra_object(row.extra_json),
    }


class PrivateLogService:
    """Reads the installation's own log for a signed-in administrator."""

    def __init__(
        self,
        store: RegistryUnitOfWork,
        *,
        default_keep_days: int,
        max_rows: int,
        build: str = BUILD_UNKNOWN,
    ) -> None:
        self.store = store
        self.default_keep_days = default_keep_days
        """The number of days while no person has set one (``TRALALA_LOG_KEEP_DAYS``)."""
        self.max_rows = max_rows
        self.build = build

    def read(
        self,
        actor: ActorContext,
        filters: LogFilters,
        *,
        sort: str = DEFAULT_SORT,
        order: str = ORDER_DESC,
        limit: int,
        offset: int,
    ) -> LogPage:
        """One page of the rows the filters match, newest first unless ``sort`` and ``order`` say
        otherwise, with the log as a whole and how many rows match."""
        require_admin(actor)
        query = selection(filters)
        column = sort_column(sort)
        descending = is_descending(order)
        with self.store.reader() as repos:
            total = repos.log.count_matching(query)
            rows = repos.log.page(
                query, sort=column, descending=descending, limit=limit, offset=offset
            )
            row_count = repos.log.count()
            oldest = repos.log.oldest_ts()
            settings = repos.log.settings()
        return {
            "rows": [row_out(row) for row in rows],
            "log": {
                "row_count": row_count,
                "oldest_ts": oldest,
                "keep_days": self.default_keep_days if settings is None else settings.keep_days,
                "max_rows": self.max_rows,
                "build": self.build,
            },
            "total": total,
        }


__all__ = [
    "BUILD_UNKNOWN",
    "LogFacts",
    "LogFilters",
    "LogPage",
    "LogRow",
    "LogTraceFrame",
    "PrivateLogService",
    "extra_object",
    "is_descending",
    "require_admin",
    "row_out",
    "selection",
    "sort_column",
    "trace_frames",
]
