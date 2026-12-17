"""A stored row of the installation's log as an answer carries it, and the same row in the public
form, which leaves out or withholds what may name a person or what they typed."""

from __future__ import annotations

import json
import re
from typing import Final, TypedDict

from pydantic import JsonValue

from ..db.generated.registry import LogEntriesRow
from .log_rows import SOURCE_WEB, WITHHELD

ID_PLACEHOLDER: Final = "{id}"
"""What every UUID in a path becomes in the public form."""

_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)

WEB_ROUTE_PATTERNS: Final = (
    "/login",
    "/enrol",
    "/",
    "/boards/:boardId",
    "/boards/:boardId/loops/:loopId",
    "/boards/:boardId/loops/:loopId/tickets/:cardId",
    "/boards/:boardId/loops/:loopId/tickets/:cardId/discussions/:discussionId",
    "/boards/:boardId/discussions/:discussionId",
    "/boards/:boardId/history",
    "/boards/:boardId/reference",
    "/discussions",
    "/settings",
    "/settings/repositories",
    "/settings/log",
    "/settings/templates/:templateId",
    "/settings/roles/:roleId",
    "/settings/agents/:agentId",
    "*",
)
"""Every route pattern the web names a caught error by (``ROUTE_PATTERNS`` in
``frontend/src/app/routePatterns.ts``; ``tests/unit/test_private_log.py`` holds the two equal). A
row from the web whose ``path`` is none of them is withheld from the public form: the path is text
a signed-in member sent, and only a known pattern is known to hold nothing they typed."""
ERROR_TYPE_PATTERN: Final = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]{0,99}")
"""What a web row's ``error_type`` must be, whole, for the public form to keep it: an identifier,
as an error class's name (``TypeError``) or the type of a thrown value (``string``) is."""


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


def public_web_path(path: str | None) -> str | None:
    """A web row's ``path`` in the public form: one of :data:`WEB_ROUTE_PATTERNS` as it is, any
    other text ``[withheld]``."""
    if path is None:
        return None
    return path if path in WEB_ROUTE_PATTERNS else WITHHELD


def public_web_error_type(error_type: str | None) -> str | None:
    """A web row's ``error_type`` in the public form: an identifier (:data:`ERROR_TYPE_PATTERN`)
    as it is, any other text ``[withheld]``."""
    if error_type is None:
        return None
    return error_type if ERROR_TYPE_PATTERN.fullmatch(error_type) else WITHHELD


def public_row(row: LogRow) -> PublicLogRow:
    """``row`` in the public form: who made the request, the error's text and the remaining
    fields are left out, and the ids in its path are hidden. The request's id, the error's code
    and type, the tool and the trace stay, so a report can still be followed. A row from the web
    keeps its error's type and its path only when they are an identifier and a known route
    pattern (``public_web_error_type``, ``public_web_path``): both are text a member sent."""
    web = row["source"] == SOURCE_WEB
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
        "path": public_web_path(row["path"]) if web else public_path(row["path"]),
        "status": row["status"],
        "duration_ms": row["duration_ms"],
        "tool": row["tool"],
        "error_code": row["error_code"],
        "error_type": public_web_error_type(row["error_type"]) if web else row["error_type"],
        "trace": row["trace"],
    }
