"""A line of the backend log becomes a row of the installation's log: the frame and the named fields
become columns, the rest goes bounded into extra_json, the outcome follows one rule, secrets and
personal details never reach the row, and a successful health check is not stored."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime

import pytest

from app.core.logging import REDACTED, JsonFormatter, bound_request_id
from app.core.request_log import request_line
from app.core.trace import TRACE_FRAMES, error_fields, trace_frames
from app.repositories.log_entries import NewLogEntry
from app.services.log_rows import (
    DROPPED_EVENT,
    EXTRA_JSON_CHARS,
    EXTRA_VALUE_CHARS,
    HEALTH_PATH,
    OMITTED_KEY,
    TEXT_COLUMN_CHARS,
    WITHHELD,
    WRITER_LOGGER,
    dropped_entry,
    entry_from_fields,
    entry_from_record,
    outcome,
    timestamp,
    trace_column,
)

MOMENT = 1_793_786_400.5  # 2026-11-04T10:00:00.500Z


def record(
    message: str = "http_request",
    *,
    level: int = logging.INFO,
    extra: Mapping[str, object] | None = None,
    error: BaseException | None = None,
) -> logging.LogRecord:
    exc_info = (type(error), error, error.__traceback__) if error is not None else None
    made = logging.getLogger("tralala.tests").makeRecord(
        "tralala.tests", level, __file__, 1, message, (), exc_info, extra=extra
    )
    made.created = MOMENT
    return made


def row(
    message: str = "http_request",
    *,
    level: int = logging.INFO,
    extra: Mapping[str, object] | None = None,
    error: BaseException | None = None,
) -> NewLogEntry:
    line = record(message, level=level, extra=extra, error=error)
    entry = entry_from_record(line, JsonFormatter())
    assert entry is not None
    return entry


def extra_of(entry: NewLogEntry) -> dict[str, object]:
    assert entry.extra_json is not None
    loaded: dict[str, object] = json.loads(entry.extra_json)
    return loaded


def request(path: str = "/api/v1/boards", status: int = 200, **errors: str) -> dict[str, object]:
    return request_line(
        method="GET",
        path=path,
        status=status,
        duration_ms=12.5,
        actor_id="actor-1",
        replayed=False,
        error_code=errors.get("code"),
        error_message=errors.get("message"),
    )


# --- the outcome ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("level", "status", "expected"),
    [
        (logging.INFO, None, "ok"),
        (logging.WARNING, None, "ok"),
        (logging.ERROR, None, "error"),
        (logging.CRITICAL, None, "error"),
        (logging.INFO, 200, "ok"),
        (logging.INFO, 399, "ok"),
        (logging.INFO, 400, "refused"),
        (logging.INFO, 404, "refused"),
        (logging.INFO, 499, "refused"),
        (logging.INFO, 500, "error"),
        (logging.INFO, 503, "error"),
        (logging.ERROR, 404, "error"),
    ],
)
def test_the_outcome_follows_the_status_and_the_level(
    level: int, status: int | None, expected: str
) -> None:
    assert outcome(level=level, status=status) == expected


@pytest.mark.parametrize(
    ("status", "answer_status", "expected"),
    [
        (200, None, "ok"),
        (200, 403, "refused"),
        (200, 409, "refused"),
        (200, 503, "error"),
        (400, None, "refused"),
        (500, 409, "error"),
    ],
)
def test_the_outcome_follows_what_a_200_answer_stands_for(
    status: int, answer_status: int | None, expected: str
) -> None:
    assert outcome(level=logging.INFO, status=status, answer_status=answer_status) == expected


# --- a call to /mcp ------------------------------------------------------------------------------


def tool_call(
    *, code: str | None = None, message: str | None = None, answer_status: int | None = None
) -> NewLogEntry:
    return row(
        extra=request_line(
            method="POST",
            path="/mcp",
            status=200,
            duration_ms=4.0,
            actor_id="key-owner",
            replayed=False,
            tool="move_ticket",
            answer_status=answer_status,
            error_code=code,
            error_message=message,
        )
    )


def test_a_successful_tool_call_is_ok_and_names_its_tool() -> None:
    entry = tool_call()
    assert (entry.outcome, entry.status, entry.tool, entry.error_code) == (
        "ok",
        200,
        "move_ticket",
        None,
    )
    assert extra_of(entry) == {"replayed": False}


def test_a_refused_tool_call_is_refused_with_its_code_whatever_the_http_status() -> None:
    entry = tool_call(code="version_conflict", message="Stale version", answer_status=409)
    assert (entry.outcome, entry.status, entry.tool, entry.error_code, entry.error_message) == (
        "refused",
        200,
        "move_ticket",
        "version_conflict",
        "Stale version",
    )
    assert extra_of(entry) == {"replayed": False, "answer_status": 409}


def test_a_tool_that_failed_is_an_error_whatever_the_http_status() -> None:
    entry = tool_call(code="generation_unavailable", message="No agent", answer_status=503)
    assert (entry.outcome, entry.status, entry.tool, entry.error_code) == (
        "error",
        200,
        "move_ticket",
        "generation_unavailable",
    )


def test_a_tool_that_raised_is_an_error_row_that_names_the_tool() -> None:
    error = _failure()
    entry = row(
        "unhandled_exception",
        level=logging.ERROR,
        extra={"path": "/mcp", "tool": "move_ticket", **error_fields(error)},
        error=error,
    )
    assert (entry.outcome, entry.path, entry.tool, entry.error_type) == (
        "error",
        "/mcp",
        "move_ticket",
        "ValueError",
    )
    assert entry.extra_json is None


# --- columns -------------------------------------------------------------------------------------


def test_a_request_line_fills_the_columns_and_keeps_the_rest_in_extra() -> None:
    with bound_request_id("req-1"):
        entry = row(extra=request())
    assert entry == NewLogEntry(
        ts="2026-11-04T10:00:00.500Z",
        level="INFO",
        outcome="ok",
        source="server",
        event="http_request",
        logger="tralala.tests",
        request_id="req-1",
        method="GET",
        path="/api/v1/boards",
        status=200,
        duration_ms=12.5,
        actor_id="actor-1",
        extra_json='{"replayed":false}',
    )


def test_a_refused_request_names_its_error() -> None:
    entry = row(extra=request(status=409, code="version_conflict", message="Stale version"))
    assert (entry.outcome, entry.status, entry.error_code, entry.error_message) == (
        "refused",
        409,
        "version_conflict",
        "Stale version",
    )


def test_a_line_outside_a_request_has_no_request_columns() -> None:
    entry = row("backup_created", extra={"board_id": "b-1", "pruned": 2})
    assert (entry.request_id, entry.method, entry.path, entry.status, entry.actor_id) == (
        None,
        None,
        None,
        None,
        None,
    )
    assert extra_of(entry) == {"board_id": "b-1", "pruned": 2}


def _fail() -> None:
    raise ValueError("SELECT secret FROM somewhere")


def _failure() -> ValueError:
    with pytest.raises(ValueError, match="SELECT") as raised:
        _fail()
    return raised.value


def trace_of(entry: NewLogEntry) -> list[dict[str, object]]:
    assert entry.trace_json is not None
    loaded: list[dict[str, object]] = json.loads(entry.trace_json)
    return loaded


def test_an_unhandled_error_stores_its_type_and_frames_and_never_its_message() -> None:
    error = _failure()
    entry = row(
        "unhandled_exception",
        level=logging.ERROR,
        extra={"path": "/api/v1/boards", **error_fields(error)},
        error=error,
    )
    assert (entry.outcome, entry.level, entry.path, entry.error_type, entry.source) == (
        "error",
        "ERROR",
        "/api/v1/boards",
        "ValueError",
        "server",
    )
    frames = trace_of(entry)
    assert frames == [dict(frame) for frame in trace_frames(error.__traceback__)]
    innermost = frames[-1]
    assert innermost["line"] == _fail.__code__.co_firstlineno + 1
    assert innermost["function"] == "_fail"
    # Named from the deepest import directory: the backend, or this one when pytest added it.
    assert innermost["file"] in {"tests/unit/test_log_rows.py", "test_log_rows.py"}
    assert entry.extra_json is None
    assert "SELECT" not in (entry.trace_json or "")
    assert entry.tool is None


def test_a_logged_exception_gets_its_type_and_frames_from_the_exception() -> None:
    entry = row("bulk_failed", level=logging.ERROR, extra={"index": 2}, error=_failure())
    assert entry.error_type == "ValueError"
    assert trace_of(entry)[-1]["function"] == "_fail"
    assert extra_of(entry) == {"index": 2}
    assert "SELECT" not in f"{entry.trace_json}{entry.extra_json}"


def test_an_error_type_without_frames_fills_its_column() -> None:
    entry = row("backup_failed", level=logging.ERROR, extra={"board_id": "b-1", "error_type": "E"})
    assert (entry.error_type, entry.trace_json) == ("E", None)
    assert extra_of(entry) == {"board_id": "b-1"}


@pytest.mark.parametrize(
    "trace",
    [
        "not frames",
        [{"file": "app/main.py", "line": "12", "function": "f"}],
        [{"file": "app/main.py", "line": 12, "function": "f", "source": "x = 1"}],
        [{"file": "app/main.py", "line": True, "function": "f"}],
        {"file": "app/main.py", "line": 12, "function": "f"},
    ],
)
def test_a_trace_of_another_shape_stays_in_extra(trace: object) -> None:
    entry = row("odd", extra={"trace": trace})
    assert entry.trace_json is None
    assert "trace" in extra_of(entry)


def test_a_trace_keeps_its_innermost_frames() -> None:
    frames = [{"file": "app/x.py", "line": index, "function": "f"} for index in range(40)]
    stored = trace_column(frames)
    assert stored is not None
    kept: list[dict[str, object]] = json.loads(stored)
    assert [frame["line"] for frame in kept] == list(range(40 - TRACE_FRAMES, 40))


def test_a_field_of_the_wrong_type_stays_in_extra() -> None:
    entry = row("run_finished", extra={"status": "completed", "duration_ms": True, "path": 3})
    assert (entry.status, entry.duration_ms, entry.path) == (None, None, None)
    assert extra_of(entry) == {"status": "completed", "duration_ms": True, "path": 3}


def test_a_line_without_extra_has_no_extra_json() -> None:
    assert row("startup").extra_json is None


# --- what never reaches a row --------------------------------------------------------------------


def test_secrets_are_redacted_before_the_row_is_built() -> None:
    entry = row("agent_tested", extra={"token": "t-1", "details": {"api_key": "k", "ok": 1}})
    assert extra_of(entry) == {"token": REDACTED, "details": {"api_key": REDACTED, "ok": 1}}


def test_ip_addresses_headers_bodies_and_user_names_never_reach_a_row() -> None:
    entry = row(
        "endpoint_address_refused",
        extra={
            "host": "agent.example",
            "addresses": ["10.0.0.1"],
            "headers": {"cookie": "c"},
            "body": "{}",
            "username": "mike",
            "peer": "192.168.1.20",
            "nested": {"User_Name": "mike", "hops": ["::1", "fine"]},
        },
    )
    assert extra_of(entry) == {
        "host": "agent.example",
        "peer": WITHHELD,
        "nested": {"hops": [WITHHELD, "fine"]},
    }


def test_an_ip_address_in_a_text_column_is_withheld() -> None:
    entry = row("http_request", extra={**request(), "actor_id": "10.1.2.3"})
    assert entry.actor_id == WITHHELD


# --- bounds --------------------------------------------------------------------------------------


def test_long_text_is_cut() -> None:
    entry = row(
        "http_request",
        extra={**request(status=500), "error_message": "e" * 2000, "detail": "d" * 2000},
    )
    assert entry.error_message == "e" * TEXT_COLUMN_CHARS
    assert extra_of(entry)["detail"] == "d" * EXTRA_VALUE_CHARS


def test_extra_json_is_cut_from_the_end_and_says_how_many_keys_were_left_out() -> None:
    extra = {f"key_{index:02d}": "v" * EXTRA_VALUE_CHARS for index in range(30)}
    entry = row("many_fields", extra=extra)
    assert entry.extra_json is not None
    assert len(entry.extra_json) <= EXTRA_JSON_CHARS
    stored = extra_of(entry)
    omitted = stored.pop(OMITTED_KEY)
    assert isinstance(omitted, int)
    assert list(stored) == list(extra)[: 30 - omitted]


def test_deep_and_long_values_are_bounded() -> None:
    entry = row("deep", extra={"items": list(range(100)), "deep": {"a": {"b": {"c": {"d": 1}}}}})
    stored = extra_of(entry)
    assert stored["items"] == list(range(20))
    assert stored["deep"] == {"a": {"b": {"c": "{'d': 1}"}}}


# --- what is not stored --------------------------------------------------------------------------


def test_a_successful_health_check_is_not_stored() -> None:
    line = record(extra=request(path=HEALTH_PATH))
    assert entry_from_record(line, JsonFormatter()) is None


def test_a_failed_health_check_is_stored() -> None:
    assert row(extra=request(path=HEALTH_PATH, status=503)).outcome == "error"


def test_the_row_is_built_from_the_formatters_line() -> None:
    line = record("backup_created", extra={"board_id": "b-1"})
    fields = JsonFormatter().fields(line)
    assert entry_from_fields(fields, level=line.levelno) == entry_from_record(line, JsonFormatter())


# --- the writer's own rows -----------------------------------------------------------------------


def test_the_dropped_row_counts_every_reason_and_their_sum() -> None:
    at = datetime(2026, 12, 3, 10, 0, 0, 250_000, tzinfo=UTC)
    entry = dropped_entry({"queue_full": 3, "write_failed": 2}, at=at)
    assert (entry.ts, entry.level, entry.outcome, entry.event, entry.logger) == (
        "2026-12-03T10:00:00.250Z",
        "WARNING",
        "ok",
        DROPPED_EVENT,
        WRITER_LOGGER,
    )
    assert extra_of(entry) == {"queue_full": 3, "write_failed": 2, "rows": 5}


def test_a_timestamp_has_the_formatters_shape() -> None:
    moment = datetime.fromtimestamp(MOMENT, UTC)
    assert timestamp(moment) == JsonFormatter().fields(record())["ts"]
