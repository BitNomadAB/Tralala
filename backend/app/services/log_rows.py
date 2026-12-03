"""How a line of the backend log becomes a row of the installation's own log (``log_entries``).

Everything here is a pure function: the log's handler (``services/log_store.py``) calls
:func:`entry_from_record` on the thread that logs, and the unit tests call the same functions with
fixed lines.

A line is what :meth:`JsonFormatter.fields <app.core.logging.JsonFormatter.fields>` builds, already
redacted. Its frame (``ts``, ``level``, ``event``, ``logger``, ``request_id``) and the named fields
in :data:`COLUMN_FIELDS` become columns when their value has the column's type; every other
``extra`` key goes into ``extra_json``, each value bounded (:data:`EXTRA_VALUE_CHARS`,
:data:`EXTRA_ITEMS`, :data:`EXTRA_DEPTH`) and the whole at most :data:`EXTRA_JSON_CHARS`
characters. A traceback's text (``exc_info``, ``stack_info``) is not stored: its message and source
lines can carry the values of a statement. Where the error happened is: a line's ``trace``, the
frames :func:`app.core.trace.trace_frames` builds (file, line, function), becomes ``trace_json``
in exactly that shape, and a record logged with an exception (``logger.exception``) that names no
``trace`` or ``error_type`` gets them from the exception (:func:`entry_from_record`).

A row never holds an IP address, a header, a body, a user name or a token: the formatter has
already redacted the token, key, authorization and password keys, a key in :data:`WITHHELD_KEYS`
is left out at any depth, and a value that is an IP address is replaced by :data:`WITHHELD`.

:func:`outcome` is the one rule for a row's outcome, and a successful request to
:data:`HEALTH_PATH` is not stored (:func:`is_stored`).
"""

from __future__ import annotations

import ipaddress
import json
import logging
import math
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import Final, TypeGuard

from pydantic import JsonValue

from ..core.logging import FIELDS, JsonFormatter
from ..core.trace import TRACE_FRAMES, TraceFrame, trace_frames
from ..repositories.log_entries import NewLogEntry

OUTCOME_ERROR: Final = "error"
OUTCOME_REFUSED: Final = "refused"
OUTCOME_OK: Final = "ok"
OUTCOMES: Final = (OUTCOME_ERROR, OUTCOME_REFUSED, OUTCOME_OK)

SOURCE_SERVER: Final = "server"
SOURCE_WEB: Final = "web"

ERROR_STATUS: Final = 500
"""The lowest status whose row is an error."""
REFUSED_STATUS: Final = 400
"""The lowest status whose row is refused (up to :data:`ERROR_STATUS`)."""

REQUEST_EVENT: Final = "http_request"
HEALTH_PATH: Final = "/api/v1/health"

WRITER_LOGGER: Final = "tralala.log_store"
"""The logger of the log's own writer, which the handler never stores."""
DROPPED_EVENT: Final = "log_rows_dropped"
"""The row that says how many rows the log lost, and why, since the last one it wrote."""

TEXT_FIELDS: Final = (
    "method",
    "path",
    "actor_id",
    "tool",
    "error_code",
    "error_message",
    "error_type",
)
ANSWER_STATUS_FIELD: Final = "answer_status"
"""The status a 200 answer stands for (``core/request_log.py``); it decides the outcome with the
status and stays in ``extra_json``."""
TRACE_FIELD: Final = "trace"
"""The field of a line that holds its frames; stored as ``trace_json``."""
COLUMN_FIELDS: Final = (*TEXT_FIELDS, "status", "duration_ms", TRACE_FIELD)
"""The fields of a line that become columns of their own."""
NOT_EXTRA: Final = frozenset({*FIELDS, "exc_info", "stack_info"})
"""The fields of a line that never go into ``extra_json``."""

WITHHELD_KEYS: Final = frozenset(
    {
        "address",
        "addresses",
        "body",
        "client",
        "client_ip",
        "cookie",
        "cookies",
        "forwarded_for",
        "header",
        "headers",
        "ip",
        "ip_address",
        "login",
        "remote_addr",
        "user_name",
        "username",
    }
)
"""Keys whose value never reaches a row, at any depth (compared in lower case)."""
WITHHELD: Final = "[withheld]"

TEXT_COLUMN_CHARS: Final = 500
"""At most this many characters of a text column."""
TRACE_TEXT_CHARS: Final = 300
"""At most this many characters of a frame's file or function."""
TRACE_KEYS: Final = frozenset({"file", "line", "function"})
"""The keys of a frame in ``trace_json``, and no others."""
EXTRA_VALUE_CHARS: Final = 300
EXTRA_ITEMS: Final = 20
"""At most this many items of a list or keys of an object inside ``extra_json``."""
EXTRA_DEPTH: Final = 3
"""Objects and lists nested deeper than this are stored as their text."""
EXTRA_JSON_CHARS: Final = 4000
OMITTED_KEY: Final = "_omitted"
"""In an ``extra_json`` that had to be cut: how many keys were left out from the end."""

_IP_CHARS: Final = 45  # the longest text form of an IPv6 address


def outcome(*, level: int, status: int | None, answer_status: int | None = None) -> str:
    """``error`` when ``status`` or ``answer_status`` is :data:`ERROR_STATUS` or higher or
    ``level`` is ERROR or higher; ``refused`` when either is :data:`REFUSED_STATUS` up to
    :data:`ERROR_STATUS`; else ``ok``.

    The one rule for a row's outcome. ``answer_status`` is what a 200 answer stands for: a call to
    ``/mcp`` whose tool refused is refused, and one whose tool failed is an error, whatever the HTTP
    status (``core/request_log.py``). What decides it later (a line from the web) is added here.
    """
    statuses = [value for value in (status, answer_status) if value is not None]
    if level >= logging.ERROR or any(value >= ERROR_STATUS for value in statuses):
        return OUTCOME_ERROR
    if any(value >= REFUSED_STATUS for value in statuses):
        return OUTCOME_REFUSED
    return OUTCOME_OK


def is_stored(entry: NewLogEntry) -> bool:
    """Every row but a successful request to :data:`HEALTH_PATH`, which a monitor sends often."""
    return not (
        entry.event == REQUEST_EVENT and entry.path == HEALTH_PATH and entry.outcome == OUTCOME_OK
    )


def timestamp(moment: datetime) -> str:
    """``moment`` as a row's ``ts``: UTC, milliseconds, a ``Z`` suffix, as the formatter writes."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _bounded(text: str, limit: int) -> str:
    return text[:limit]


def _is_ip(text: str) -> bool:
    if len(text) > _IP_CHARS:
        return False
    try:
        ipaddress.ip_address(text.strip())
    except ValueError:
        return False
    return True


def _text_column(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return WITHHELD if _is_ip(value) else _bounded(value, TEXT_COLUMN_CHARS)


def _integer_column(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _real_column(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _is_mapping(value: object) -> TypeGuard[Mapping[object, object]]:
    return isinstance(value, Mapping)


def _is_collection(value: object) -> TypeGuard[Collection[object]]:
    return isinstance(value, list | tuple | set | frozenset)


def _is_sequence(value: object) -> TypeGuard[Sequence[object]]:
    return isinstance(value, list | tuple)


def _frame(value: object) -> TraceFrame | None:
    """``value`` as a frame when it is exactly a ``file`` (text), a ``line`` (an integer) and a
    ``function`` (text); None otherwise."""
    if not _is_mapping(value) or len(value) != len(TRACE_KEYS):
        return None
    file, line, function = value.get("file"), value.get("line"), value.get("function")
    if not isinstance(file, str) or not isinstance(function, str):
        return None
    if isinstance(line, bool) or not isinstance(line, int):
        return None
    return {
        "file": _bounded(file, TRACE_TEXT_CHARS),
        "line": line,
        "function": _bounded(function, TRACE_TEXT_CHARS),
    }


def trace_column(value: object) -> str | None:
    """``value`` as ``trace_json`` when it is a list of frames (``app.core.trace.TraceFrame``), its
    :data:`TRACE_FRAMES` innermost kept; None when it is anything else, which then stays in
    ``extra_json``."""
    if not _is_sequence(value):
        return None
    frames = [_frame(item) for item in value]
    kept = [frame for frame in frames if frame is not None]
    if len(kept) != len(frames):
        return None
    return json.dumps(kept[-TRACE_FRAMES:], ensure_ascii=False, separators=(",", ":"))


def _withheld(key: object) -> bool:
    return str(key).lower() in WITHHELD_KEYS


def plain(value: object, depth: int = 0) -> JsonValue:
    """``value`` as bounded JSON: strings cut, lists and objects cut to their first items, IP
    addresses and withheld keys left out, anything else as its text."""
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return WITHHELD if _is_ip(value) else _bounded(value, EXTRA_VALUE_CHARS)
    if depth < EXTRA_DEPTH and _is_mapping(value):
        kept = [(key, item) for key, item in value.items() if not _withheld(key)]
        return {str(key): plain(item, depth + 1) for key, item in kept[:EXTRA_ITEMS]}
    if depth < EXTRA_DEPTH and _is_collection(value):
        return [plain(item, depth + 1) for item in list(value)[:EXTRA_ITEMS]]
    return _bounded(str(value), EXTRA_VALUE_CHARS)


def _dumps(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def extra_json(extra: Mapping[str, object]) -> str | None:
    """The fields no column took, as bounded JSON; None when there are none. When the whole is
    longer than :data:`EXTRA_JSON_CHARS`, keys are left out from the end and
    :data:`OMITTED_KEY` says how many."""
    kept: dict[str, JsonValue] = {
        key: plain(value) for key, value in extra.items() if not _withheld(key)
    }
    if not kept:
        return None
    text = _dumps(kept)
    omitted = 0
    while len(text) > EXTRA_JSON_CHARS and kept:
        kept.popitem()
        omitted += 1
        text = _dumps({**kept, OMITTED_KEY: omitted})
    return text


def entry_from_fields(fields: Mapping[str, object], *, level: int) -> NewLogEntry | None:
    """The row for a line as :meth:`JsonFormatter.fields` built it, or None when it is not stored.

    ``level`` is the record's number (``logging.ERROR``); the row keeps the line's level name.
    """
    status = _integer_column(fields.get("status"))
    duration_ms = _real_column(fields.get("duration_ms"))
    texts = {name: _text_column(fields.get(name)) for name in TEXT_FIELDS}
    trace_json = trace_column(fields.get(TRACE_FIELD))
    taken = {name for name, value in texts.items() if value is not None}
    if status is not None:
        taken.add("status")
    if duration_ms is not None:
        taken.add("duration_ms")
    if trace_json is not None:
        taken.add(TRACE_FIELD)
    extra = {
        key: value for key, value in fields.items() if key not in NOT_EXTRA and key not in taken
    }
    request_id = fields.get("request_id")
    entry = NewLogEntry(
        ts=str(fields.get("ts", "")),
        level=str(fields.get("level", "")),
        outcome=outcome(
            level=level,
            status=status,
            answer_status=_integer_column(fields.get(ANSWER_STATUS_FIELD)),
        ),
        source=SOURCE_SERVER,
        event=_bounded(str(fields.get("event", "")), TEXT_COLUMN_CHARS),
        logger=str(fields.get("logger", "")),
        request_id=request_id if isinstance(request_id, str) else None,
        method=texts["method"],
        path=texts["path"],
        status=status,
        duration_ms=duration_ms,
        actor_id=texts["actor_id"],
        tool=texts["tool"],
        error_code=texts["error_code"],
        error_message=texts["error_message"],
        error_type=texts["error_type"],
        trace_json=trace_json,
        extra_json=extra_json(extra),
    )
    return entry if is_stored(entry) else None


def entry_from_record(record: logging.LogRecord, formatter: JsonFormatter) -> NewLogEntry | None:
    """The row for ``record``, built from the line the formatter writes for it; None when the row
    is not stored. Called on the thread that logs, so the line names that thread's request.

    A record logged with an exception (``logger.exception``) whose line names no ``error_type`` or
    ``trace`` gets them from the exception: its type's name and its frames, never its message."""
    fields = formatter.fields(record)
    error = record.exc_info[1] if record.exc_info else None
    if error is not None:
        fields.setdefault("error_type", type(error).__name__)
        fields.setdefault(TRACE_FIELD, trace_frames(error.__traceback__))
    return entry_from_fields(fields, level=record.levelno)


def dropped_entry(counts: Mapping[str, int], *, at: datetime) -> NewLogEntry:
    """The row that says how many rows were lost since the last write, by reason."""
    return NewLogEntry(
        ts=timestamp(at),
        level=logging.getLevelName(logging.WARNING),
        outcome=outcome(level=logging.WARNING, status=None),
        source=SOURCE_SERVER,
        event=DROPPED_EVENT,
        logger=WRITER_LOGGER,
        extra_json=extra_json({**counts, "rows": sum(counts.values())}),
    )


__all__ = [
    "COLUMN_FIELDS",
    "DROPPED_EVENT",
    "HEALTH_PATH",
    "OUTCOMES",
    "WITHHELD_KEYS",
    "WRITER_LOGGER",
    "dropped_entry",
    "entry_from_fields",
    "entry_from_record",
    "extra_json",
    "is_stored",
    "outcome",
    "plain",
    "timestamp",
    "trace_column",
]
