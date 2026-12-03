"""The installation's own log for its administrator: a page of rows by filter and sort, and the
selection as a file to attach to a report.

The rows are those ``services/log_store.py`` stores. Nothing here ever sends anything out of the
installation: the file is the administrator's download, and they choose where it goes.

The file comes in two forms. ``public``, the default, may be posted where anyone reads it: it leaves
out who made a request (``actor_id``), the start of an error's text (``error_message``) and the
remaining fields (``extra``), and every UUID in a path becomes ``{id}``. ``full`` carries every
column and is chosen explicitly. A file holds at most :data:`EXPORT_MAX_ROWS` rows, newest first,
and says when more matched (``truncated``).

Only a signed-in person with the role admin reaches the log: a member, a key (an administrator's own
key too) and every internal actor get ``403 admin_required``. The check is the first line of every
method (:func:`require_admin`), so no route can forget it. There is no scope for it and no worker
tool.

What a request asks for is checked by pure functions before the repository sees it
(:func:`selection`, :func:`sort_column`, :func:`is_descending`, :func:`export_form`), a stored row
is turned into its answer by :func:`row_out` (:func:`public_row` for the public form), and the file
is built by :func:`log_export`, :func:`export_file_name` and :func:`export_bytes`; the unit tests
call them with fixed values.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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

FORM_PUBLIC: Final = "public"
FORM_FULL: Final = "full"
FORMS: Final = (FORM_PUBLIC, FORM_FULL)
EXPORT_MAX_ROWS: Final = 50_000
"""The most rows one file holds; the newest are kept."""
ID_PLACEHOLDER: Final = "{id}"
"""What every UUID in a path becomes in the public form."""

_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def _now() -> datetime:
    return datetime.now(UTC)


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


class PublicLogRow(TypedDict):
    """A row in the public form: without ``actor_id``, ``error_message`` and ``extra``."""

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
    tool: str | None
    error_code: str | None
    error_type: str | None
    trace: list[LogTraceFrame] | None


class Installation(TypedDict):
    """What a file says about the installation that wrote it: the build, the schema revisions of
    the registry and of a board, the Python and SQLite versions and the platform profile."""

    build: str
    registry_schema: str
    board_schema: str
    python: str
    sqlite: str
    platform: str


# ``from`` is a keyword, so the selection in the file's head is declared in the functional form.
ExportFilters = TypedDict(
    "ExportFilters",
    {
        "from": str | None,
        "to": str | None,
        "outcome": str | None,
        "status": int | None,
        "q": str | None,
    },
)


class LogExport(TypedDict):
    """The file: its head (when, which form, the selection, how many rows, whether more matched,
    the installation) and its rows, newest first."""

    exported_at: str
    form: str
    filters: ExportFilters
    row_count: int
    truncated: bool
    installation: Installation
    rows: list[LogRow] | list[PublicLogRow]


@dataclass(frozen=True, slots=True)
class LogExportFile:
    """The file as it is downloaded: its name and its bytes (UTF-8 JSON)."""

    name: str
    content: bytes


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


def export_form(form: str) -> str:
    """``public`` or ``full``; otherwise 422."""
    if form not in FORMS:
        raise ValidationFailure(
            "form must be public or full", details={"form": form, "allowed": list(FORMS)}
        )
    return form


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


def public_path(path: str | None) -> str | None:
    """``path`` with every UUID replaced by :data:`ID_PLACEHOLDER`."""
    return None if path is None else _UUID.sub(ID_PLACEHOLDER, path)


def public_row(row: LogRow) -> PublicLogRow:
    """``row`` in the public form: who made the request, the error's text and the remaining
    fields are left out, and the ids in its path are hidden. The request's id, the error's code
    and type, the tool and the trace stay, so a report can still be followed."""
    return {
        "id": row["id"],
        "ts": row["ts"],
        "level": row["level"],
        "outcome": row["outcome"],
        "source": row["source"],
        "event": row["event"],
        "logger": row["logger"],
        "request_id": row["request_id"],
        "method": row["method"],
        "path": public_path(row["path"]),
        "status": row["status"],
        "duration_ms": row["duration_ms"],
        "tool": row["tool"],
        "error_code": row["error_code"],
        "error_type": row["error_type"],
        "trace": row["trace"],
    }


def export_filters(query: LogQuery) -> ExportFilters:
    """The selection as the file's head names it: the bounds as they were applied."""
    return {
        "from": query.since,
        "to": query.until,
        "outcome": query.outcome,
        "status": query.status,
        "q": query.contains,
    }


def log_export(
    rows: Sequence[LogRow],
    *,
    form: str,
    query: LogQuery,
    truncated: bool,
    installation: Installation,
    exported_at: datetime,
) -> LogExport:
    """The file for ``rows`` in ``form``: at most :data:`EXPORT_MAX_ROWS` of them, in the order
    given; ``truncated`` when more matched than it holds."""
    kept = list(rows[:EXPORT_MAX_ROWS])
    return {
        "exported_at": timestamp(exported_at),
        "form": form,
        "filters": export_filters(query),
        "row_count": len(kept),
        "truncated": truncated or len(rows) > EXPORT_MAX_ROWS,
        "installation": installation,
        "rows": kept if form == FORM_FULL else [public_row(row) for row in kept],
    }


def export_file_name(exported_at: datetime, form: str) -> str:
    """``tralala-log-2026-12-03-public.json``: the day (UTC) the file was made and its form."""
    return f"tralala-log-{exported_at.astimezone(UTC):%Y-%m-%d}-{form}.json"


def export_bytes(export: LogExport) -> bytes:
    """The file's content: indented UTF-8 JSON, so a person can read it before attaching it."""
    return json.dumps(export, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"


class PrivateLogService:
    """Reads the installation's own log for a signed-in administrator."""

    def __init__(
        self,
        store: RegistryUnitOfWork,
        *,
        default_keep_days: int,
        max_rows: int,
        installation: Installation,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.store = store
        self.default_keep_days = default_keep_days
        """The number of days while no person has set one (``TRALALA_LOG_KEEP_DAYS``)."""
        self.max_rows = max_rows
        self.installation = installation
        self._clock = clock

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
                "build": self.installation["build"],
            },
            "total": total,
        }


    def export(self, actor: ActorContext, filters: LogFilters, *, form: str) -> LogExportFile:
        """The rows the filters match as a file in ``form`` (``public`` or ``full``), newest
        first, at most :data:`EXPORT_MAX_ROWS` of them."""
        require_admin(actor)
        chosen = export_form(form)
        query = selection(filters)
        with self.store.reader() as repos:
            # One row past the ceiling says whether more matched, without counting them all.
            found = repos.log.page(
                query, sort=DEFAULT_SORT, descending=True, limit=EXPORT_MAX_ROWS + 1, offset=0
            )
        exported_at = self._clock()
        export = log_export(
            [row_out(row) for row in found[:EXPORT_MAX_ROWS]],
            form=chosen,
            query=query,
            truncated=len(found) > EXPORT_MAX_ROWS,
            installation=self.installation,
            exported_at=exported_at,
        )
        return LogExportFile(
            name=export_file_name(exported_at, chosen), content=export_bytes(export)
        )


__all__ = [
    "BUILD_UNKNOWN",
    "EXPORT_MAX_ROWS",
    "FORMS",
    "FORM_FULL",
    "FORM_PUBLIC",
    "ExportFilters",
    "Installation",
    "LogExport",
    "LogExportFile",
    "LogFacts",
    "LogFilters",
    "LogPage",
    "LogRow",
    "LogTraceFrame",
    "PrivateLogService",
    "PublicLogRow",
    "export_bytes",
    "export_file_name",
    "export_filters",
    "export_form",
    "extra_object",
    "is_descending",
    "log_export",
    "public_path",
    "public_row",
    "require_admin",
    "row_out",
    "selection",
    "sort_column",
    "trace_frames",
]
