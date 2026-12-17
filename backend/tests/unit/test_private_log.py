"""The administrator's reading of the installation's own log, on the fakes: who may read it, the
filters, the free text taken literally, the stable sorting and the pages; the file in its two forms
and its ceiling; and the number of days, its bounds, who set it and the line its change logs."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import JsonValue
from pydantic import ValidationError as PydanticValidationError

from app.core.context import ROLE_ADMIN, ROLE_MEMBER, ActorContext
from app.core.errors import Forbidden, ValidationFailure
from app.db.generated.registry import LogSettingsRow
from app.repositories.log_entries import LOG_SETTINGS_ID, LogQuery, NewLogEntry
from app.schemas.log import LogSettingsUpdate
from app.services import private_log
from app.services.log_store import LogStore
from app.services.private_log import (
    BUILD_UNKNOWN,
    EXPORT_MAX_ROWS,
    KEEP_DAYS_CHANGED,
    WEB_ROUTE_PATTERNS,
    Installation,
    PrivateLogService,
    log_export,
)
from app.services.private_log_checks import LogFilters, selection
from app.services.private_log_views import (
    extra_object,
    public_path,
    public_web_error_type,
    public_web_path,
    row_out,
    trace_frames,
)
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState, actor_row
from tests.unit.log_lines import events

ADMIN = ActorContext(actor_id="user-ada", actor_type="user", actor_name="Ada", role=ROLE_ADMIN)
MEMBER = ActorContext(actor_id="user-bo", actor_type="user", actor_name="Bo", role=ROLE_MEMBER)
ADMIN_KEY = ActorContext(
    actor_id="user-ada", actor_type="user", actor_name="Ada", role=ROLE_ADMIN, credential_id="k1"
)
AGENT_KEY = ActorContext(
    actor_id="agent-1", actor_type="agent", actor_name="Worker", credential_id="k2"
)
SYSTEM = ActorContext(actor_id="system:backup", actor_type="system", actor_name="Backup")


def stamp(minute: int, second: int = 0, millis: int = 0) -> str:
    return f"2026-12-03T10:{minute:02d}:{second:02d}.{millis:03d}Z"


def entry(
    minute: int,
    event: str = "http_request",
    *,
    outcome: str = "ok",
    status: int | None = 200,
    duration_ms: float | None = 1.0,
    path: str | None = "/api/v1/boards",
    texts: dict[str, str] | None = None,
    actor_id: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> NewLogEntry:
    """A request's row; ``texts`` sets any of ``level``, ``request_id``, ``tool``,
    ``error_code``, ``error_message`` and ``error_type``."""
    given = texts or {}
    return NewLogEntry(
        ts=stamp(minute),
        level=given.get("level", "INFO"),
        outcome=outcome,
        event=event,
        logger="tralala",
        request_id=given.get("request_id"),
        method="GET",
        path=path,
        status=status,
        duration_ms=duration_ms,
        actor_id=actor_id,
        tool=given.get("tool"),
        error_code=given.get("error_code", error_code),
        error_message=given.get("error_message", error_message),
        error_type=given.get("error_type"),
    )


INSTALLATION: Installation = {
    "build": BUILD_UNKNOWN,
    "registry_schema": "0023_private_log",
    "board_schema": "0040_board",
    "python": "3.13.1",
    "sqlite": "3.45.3",
    "platform": "posix",
}
EXPORTED_AT = datetime(2026, 12, 3, 23, 30, 0, 123456, tzinfo=UTC)


def service(*entries: NewLogEntry) -> tuple[PrivateLogService, RegistryState]:
    state = RegistryState()
    store = FakeRegistryUnitOfWork(state)
    with store.writer() as repos:
        repos.log.append(entries)
    log = PrivateLogService(
        store,
        default_keep_days=90,
        max_rows=1_000_000,
        installation=INSTALLATION,
        clock=lambda: EXPORTED_AT,
    )
    return log, state


def read(
    log: PrivateLogService,
    filters: LogFilters | None = None,
    *,
    sort: str = "ts",
    order: str = "desc",
    limit: int = 50,
    offset: int = 0,
) -> list[int]:
    found = log.read(
        ADMIN, filters or LogFilters(), sort=sort, order=order, limit=limit, offset=offset
    )
    return [row["id"] for row in found["rows"]]


# --- who may read --------------------------------------------------------------------------------


def test_a_signed_in_administrator_reads_the_log() -> None:
    log, _ = service(entry(1))
    found = log.read(ADMIN, LogFilters(), limit=50, offset=0)
    assert [row["event"] for row in found["rows"]] == ["http_request"]


@pytest.mark.parametrize(
    "actor", [MEMBER, ADMIN_KEY, AGENT_KEY, SYSTEM], ids=["member", "admin key", "key", "system"]
)
def test_anyone_but_a_signed_in_administrator_is_refused(actor: ActorContext) -> None:
    log, _ = service(entry(1))
    with pytest.raises(Forbidden) as refused:
        log.read(actor, LogFilters(), limit=50, offset=0)
    assert refused.value.code == "admin_required"


def test_the_refusal_comes_before_the_filters_are_checked() -> None:
    log, _ = service()
    with pytest.raises(Forbidden):
        log.read(MEMBER, LogFilters(since="not a date"), sort="nope", limit=50, offset=0)


# --- order and pages -----------------------------------------------------------------------------


def test_the_newest_row_comes_first_by_default() -> None:
    log, _ = service(entry(1), entry(3), entry(2))
    found = log.read(ADMIN, LogFilters(), limit=50, offset=0)
    assert [row["ts"] for row in found["rows"]] == [stamp(3), stamp(2), stamp(1)]


def test_rows_at_the_same_moment_keep_a_stable_order_by_id() -> None:
    log, _ = service(entry(1), entry(1), entry(1))
    assert read(log) == [3, 2, 1]
    assert read(log, order="asc") == [1, 2, 3]


def test_a_sort_by_status_falls_back_on_the_time_then_the_id() -> None:
    log, _ = service(
        entry(1, status=500),
        entry(2, status=200),
        entry(3, status=None),
        entry(4, status=500),
        entry(4, status=500),
    )
    # NULL sorts first ascending and last descending, as SQLite sorts it.
    assert read(log, sort="status", order="asc") == [3, 2, 1, 4, 5]
    assert read(log, sort="status", order="desc") == [5, 4, 1, 2, 3]


def test_a_sort_by_duration_and_by_outcome() -> None:
    log, _ = service(
        entry(1, duration_ms=30.0, outcome="error", status=500),
        entry(2, duration_ms=5.5, outcome="ok"),
        entry(3, duration_ms=120.0, outcome="refused", status=403),
    )
    assert read(log, sort="duration_ms", order="desc") == [3, 1, 2]
    assert read(log, sort="outcome", order="asc") == [1, 2, 3]


def test_pages_and_the_total_that_matches() -> None:
    log, _ = service(*(entry(minute) for minute in range(1, 8)))
    found = log.read(ADMIN, LogFilters(), limit=3, offset=3)
    assert [row["id"] for row in found["rows"]] == [4, 3, 2]
    assert found["total"] == 7
    assert read(log, limit=3, offset=6) == [1]
    assert read(log, limit=3, offset=9) == []


@pytest.mark.parametrize("sort", ["id", "event", "ts; DROP TABLE log_entries", ""])
def test_an_unknown_sort_column_is_refused(sort: str) -> None:
    log, _ = service(entry(1))
    with pytest.raises(ValidationFailure) as refused:
        read(log, sort=sort)
    assert refused.value.status_code == 422
    assert refused.value.details == {
        "sort": sort,
        "allowed": ["ts", "status", "duration_ms", "outcome"],
    }


def test_an_unknown_order_is_refused() -> None:
    log, _ = service(entry(1))
    with pytest.raises(ValidationFailure):
        read(log, order="up")


# --- filters -------------------------------------------------------------------------------------


def test_the_outcome_and_the_status_narrow_the_rows() -> None:
    log, _ = service(
        entry(1, outcome="error", status=500),
        entry(2, outcome="refused", status=403),
        entry(3, outcome="refused", status=404),
        entry(4, outcome="ok", status=200),
    )
    assert read(log, LogFilters(outcome="refused")) == [3, 2]
    assert read(log, LogFilters(status=404)) == [3]
    assert read(log, LogFilters(outcome="refused", status=500)) == []


def test_an_unknown_outcome_is_refused() -> None:
    log, _ = service(entry(1))
    with pytest.raises(ValidationFailure):
        read(log, LogFilters(outcome="warning"))


def test_from_and_to_include_both_ends_to_the_millisecond() -> None:
    log, _ = service(entry(1), entry(2), entry(3), entry(4))
    found = read(
        log, LogFilters(since="2026-12-03T10:02:00.000Z", until="2026-12-03T10:03:00.000Z")
    )
    assert found == [3, 2]


def test_the_page_sends_a_day_as_its_first_and_last_millisecond() -> None:
    query = selection(
        LogFilters(since="2026-10-31T23:00:00.000Z", until="2026-11-30T22:59:59.999Z")
    )
    assert (query.since, query.until) == ("2026-10-31T23:00:00.000Z", "2026-11-30T22:59:59.999Z")


def test_a_date_alone_stands_for_its_whole_day() -> None:
    query = selection(LogFilters(since="2026-12-03", until="2026-12-03"))
    assert (query.since, query.until) == ("2026-12-03T00:00:00.000Z", "2026-12-03T23:59:59.999Z")


def test_an_offset_is_turned_into_utc() -> None:
    query = selection(LogFilters(since="2026-12-03T12:00:00+02:00"))
    assert query.since == "2026-12-03T10:00:00.000Z"


@pytest.mark.parametrize("name", ["since", "until"])
def test_a_from_or_to_that_is_no_timestamp_is_refused(name: str) -> None:
    filters = LogFilters(since="yesterday") if name == "since" else LogFilters(until="soon")
    with pytest.raises(ValidationFailure) as refused:
        selection(filters)
    assert refused.value.details == ({"from": "yesterday"} if name == "since" else {"to": "soon"})


def test_blank_filters_ask_for_nothing() -> None:
    assert selection(LogFilters(since=" ", until="", q="   ")) == LogQuery()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("event", "backup_created"),
        ("path", "/api/v1/boards/xyz"),
        ("level", "WARNING"),
        ("error_code", "version_conflict"),
        ("error_message", "Card changed meanwhile"),
        ("error_type", "OperationalError"),
        ("tool", "move_ticket"),
        ("request_id", "req-4711"),
    ],
)
def test_free_text_is_found_in_each_of_its_columns(field: str, value: str) -> None:
    texts = {field: value} if field not in ("event", "path") else {}
    log, _ = service(
        entry(
            1,
            event=value if field == "event" else "http_request",
            path=value if field == "path" else None,
            texts=texts,
        ),
        entry(2, path=None),
    )
    assert read(log, LogFilters(q=value[2:-2].lower())) == [1]


def test_free_text_is_not_looked_for_in_the_actor() -> None:
    log, _ = service(entry(1, actor_id="user-ada"))
    assert read(log, LogFilters(q="user-ada")) == []


def test_wildcards_in_free_text_are_taken_literally() -> None:
    # The event has no underscore of its own here, so ``_`` can only be found where it is written.
    log, _ = service(
        entry(1, "request", error_message="disk 50% full"),
        entry(2, "request", error_message="disk 500 full"),
        entry(3, "request", error_code="board_busy"),
        entry(4, "request", error_code="boardXbusy"),
        entry(5, "request", error_message="C:\\data\\boards"),
    )
    assert read(log, LogFilters(q="50%")) == [1]
    assert read(log, LogFilters(q="%")) == [1]
    assert read(log, LogFilters(q="board_busy")) == [3]
    assert read(log, LogFilters(q="_")) == [3]
    assert read(log, LogFilters(q="\\data")) == [5]


# --- the log as a whole --------------------------------------------------------------------------


def test_the_answer_says_how_much_the_log_holds_and_for_how_long() -> None:
    log, state = service(entry(5), entry(2), entry(9))
    found = log.read(ADMIN, LogFilters(status=404), limit=50, offset=0)
    assert found["total"] == 0
    assert found["log"] == {
        "row_count": 3,
        "oldest_ts": stamp(2),
        "keep_days": 90,
        "max_rows": 1_000_000,
        "build": BUILD_UNKNOWN,
    }
    state.actors["user-ada"] = actor_row("user-ada")
    state.log_settings = LogSettingsRow(
        id=LOG_SETTINGS_ID, keep_days=30, updated_at=stamp(1), updated_by="user-ada"
    )
    assert log.read(ADMIN, LogFilters(), limit=1, offset=0)["log"]["keep_days"] == 30


def test_an_empty_log_has_no_oldest_row() -> None:
    log, _ = service()
    found = log.read(ADMIN, LogFilters(), limit=50, offset=0)
    assert found["rows"] == []
    assert found["log"]["row_count"] == 0
    assert found["log"]["oldest_ts"] is None


# --- a row as the answer carries it --------------------------------------------------------------


def test_a_row_carries_its_trace_and_its_extra_as_json() -> None:
    log, state = service(entry(1))
    state.log_entries[1] = state.log_entries[1].__replace__(
        trace_json='[{"file":"app/services/cards.py","line":12,"function":"move"}]',
        extra_json='{"board_id":"b-1","rows":3}',
    )
    row = log.read(ADMIN, LogFilters(), limit=1, offset=0)["rows"][0]
    assert row["trace"] == [{"file": "app/services/cards.py", "line": 12, "function": "move"}]
    assert row["extra"] == {"board_id": "b-1", "rows": 3}
    assert set(row) == {
        "id",
        "ts",
        "level",
        "outcome",
        "source",
        "event",
        "logger",
        "request_id",
        "method",
        "path",
        "status",
        "duration_ms",
        "actor_id",
        "tool",
        "error_code",
        "error_message",
        "error_type",
        "trace",
        "extra",
    }


def test_a_row_without_trace_or_extra_has_null() -> None:
    _, state = service(entry(1))
    assert row_out(state.log_entries[1])["trace"] is None
    assert row_out(state.log_entries[1])["extra"] is None


@pytest.mark.parametrize(
    ("text", "frames"),
    [
        (None, None),
        ("not json", None),
        ('{"file":"a.py"}', None),
        ("[]", []),
        (
            '[{"file":"a.py","line":1,"function":"f"},{"file":"b.py","line":true,"function":"g"},'
            '{"file":"c.py","line":"3","function":"h"},"text"]',
            [{"file": "a.py", "line": 1, "function": "f"}],
        ),
    ],
)
def test_a_trace_keeps_only_frames_it_can_read(
    text: str | None, frames: list[dict[str, object]] | None
) -> None:
    assert trace_frames(text) == frames


@pytest.mark.parametrize("text", [None, "not json", "[1, 2]", '"text"'])
def test_extra_that_is_no_object_is_null(text: str | None) -> None:
    assert extra_object(text) is None


# --- the file ------------------------------------------------------------------------------------

BOARD = "0b6c7c38-2f43-4cbe-9d4a-1f7ab3a1c0de"
CARD = "7BC79E2C-603B-5201-813F-648EDE192206"


def exported(
    log: PrivateLogService, filters: LogFilters | None = None, form: str = "public"
) -> tuple[str, dict[str, JsonValue]]:
    found = log.export(ADMIN, filters or LogFilters(), form=form)
    content: JsonValue = json.loads(found.content)
    assert isinstance(content, dict)
    return found.name, content


def detailed(minute: int) -> NewLogEntry:
    return entry(
        minute,
        outcome="error",
        status=500,
        path=f"/api/v1/boards/{BOARD}/cards/{CARD}/move",
        texts={
            "request_id": "req-1",
            "tool": "move_ticket",
            "error_code": "internal_error",
            "error_message": "Ada's card failed",
            "error_type": "OperationalError",
        },
        actor_id="user-ada",
    ).__replace__(
        trace_json='[{"file":"app/services/cards.py","line":12,"function":"move"}]',
        extra_json='{"board_id":"b-1"}',
    )


def test_the_file_names_its_day_and_form_and_its_head_the_selection() -> None:
    log, _ = service(entry(1, outcome="refused", status=404), entry(2), entry(3, status=404))
    name, content = exported(
        log, LogFilters(since="2026-12-03", until="2026-12-03", status=404, q=" ok ")
    )
    assert name == "tralala-log-2026-12-03-public.json"
    head = {key: value for key, value in content.items() if key != "rows"}
    assert head == {
        "exported_at": "2026-12-03T23:30:00.123Z",
        "form": "public",
        "filters": {
            "from": "2026-12-03T00:00:00.000Z",
            "to": "2026-12-03T23:59:59.999Z",
            "outcome": None,
            "status": 404,
            # What the administrator typed is not in a file anyone may read; that they did is.
            "text_filter": True,
        },
        "row_count": 0,
        "truncated": False,
        "installation": dict(INSTALLATION),
    }
    assert "ok" not in json.dumps(content["filters"])


def test_the_full_file_names_the_free_text_and_the_public_one_says_when_there_was_none() -> None:
    log, _ = service(entry(1))
    _, full = exported(log, LogFilters(q=" Ada's key "), form="full")
    filters = full["filters"]
    assert isinstance(filters, dict)
    assert filters["q"] == "Ada's key"
    assert "text_filter" not in filters
    _, public = exported(log)
    filters = public["filters"]
    assert isinstance(filters, dict)
    assert filters["text_filter"] is False
    assert "q" not in filters


def test_the_file_holds_the_rows_the_filters_match_newest_first() -> None:
    log, _ = service(entry(1, status=404), entry(2), entry(3, status=404))
    _, content = exported(log, LogFilters(status=404))
    rows = content["rows"]
    assert isinstance(rows, list)
    assert [row["id"] for row in rows if isinstance(row, dict)] == [3, 1]
    assert content["row_count"] == 2


def test_the_public_form_leaves_out_who_the_error_text_and_extra_and_hides_ids() -> None:
    log, _ = service(detailed(1))
    _, content = exported(log)
    rows = content["rows"]
    assert isinstance(rows, list)
    row = rows[0]
    assert isinstance(row, dict)
    assert "actor_id" not in row
    assert "error_message" not in row
    assert "extra" not in row
    assert row["path"] == "/api/v1/boards/{id}/cards/{id}/move"
    assert row["request_id"] == "req-1"
    assert row["error_code"] == "internal_error"
    assert row["error_type"] == "OperationalError"
    assert row["tool"] == "move_ticket"
    assert row["trace"] == [{"file": "app/services/cards.py", "line": 12, "function": "move"}]


def test_the_full_form_carries_every_column() -> None:
    log, state = service(detailed(1))
    name, content = exported(log, form="full")
    assert name == "tralala-log-2026-12-03-full.json"
    assert content["form"] == "full"
    rows = content["rows"]
    assert isinstance(rows, list)
    assert rows == [dict(row_out(state.log_entries[1]))]
    row = rows[0]
    assert isinstance(row, dict)
    assert row["actor_id"] == "user-ada"
    assert row["error_message"] == "Ada's card failed"
    assert row["extra"] == {"board_id": "b-1"}
    assert row["path"] == f"/api/v1/boards/{BOARD}/cards/{CARD}/move"


def web_entry(minute: int, *, name: str, route: str) -> NewLogEntry:
    """A row from the web as ``web_errors.web_entry`` writes it: the error's name and the route."""
    return entry(
        minute,
        "web_error_caught",
        outcome="error",
        status=None,
        duration_ms=None,
        path=route,
        texts={"level": "ERROR", "error_type": name, "error_message": "x"},
    ).__replace__(source="web", method=None)


def public_rows(log: PrivateLogService) -> list[dict[str, JsonValue]]:
    _, content = exported(log)
    rows = content["rows"]
    assert isinstance(rows, list)
    return [row for row in rows if isinstance(row, dict)]


def test_a_web_row_keeps_an_identifier_and_a_known_route_and_withholds_other_text() -> None:
    """Both are text a signed-in member sent: the public file keeps them only in a shape that
    cannot hold what someone typed."""
    log, _ = service(
        web_entry(1, name="TypeError", route="/boards/:boardId/loops/:loopId"),
        web_entry(2, name="Ada's password is hunter2", route="/boards/Ada's secret plan"),
        web_entry(3, name="string", route="*"),
        web_entry(4, name="Error", route=f"/boards/{BOARD}"),
    )
    found = [(row["error_type"], row["path"]) for row in public_rows(log)]
    assert found == [
        ("Error", "[withheld]"),
        ("string", "*"),
        ("[withheld]", "[withheld]"),
        ("TypeError", "/boards/:boardId/loops/:loopId"),
    ]
    # The full form keeps what was stored.
    _, content = exported(log, form="full")
    rows = content["rows"]
    assert isinstance(rows, list)
    assert [row["path"] for row in rows if isinstance(row, dict)][2] == "/boards/Ada's secret plan"


def test_a_server_row_keeps_its_type_and_its_path_with_the_ids_hidden() -> None:
    log, _ = service(detailed(1).__replace__(error_type="sqlite3.OperationalError"))
    [row] = public_rows(log)
    assert row["error_type"] == "sqlite3.OperationalError"
    assert row["path"] == "/api/v1/boards/{id}/cards/{id}/move"


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("TypeError", "TypeError"),
        ("$Error_2", "$Error_2"),
        ("undefined", "undefined"),
        ("Type Error", "[withheld]"),
        ("Error: secret", "[withheld]"),
        ("2Error", "[withheld]"),
        ("A" * 100, "A" * 100),
        ("A" * 101, "[withheld]"),
        ("TypeError\n", "[withheld]"),
        (None, None),
    ],
)
def test_a_web_error_type_is_kept_only_as_an_identifier(
    given: str | None, kept: str | None
) -> None:
    assert public_web_error_type(given) == kept


def test_a_web_path_is_kept_only_as_a_route_pattern() -> None:
    assert [public_web_path(pattern) for pattern in WEB_ROUTE_PATTERNS] == list(WEB_ROUTE_PATTERNS)
    assert public_web_path("/boards/:boardId/") == "[withheld]"
    assert public_web_path("/settings/log?q=Ada") == "[withheld]"
    assert public_web_path(None) is None


def test_the_route_patterns_are_the_ones_the_web_declares() -> None:
    """``ROUTE_PATTERNS`` in the web's ``routePatterns.ts`` is the list a caught error's route is
    chosen from; a route the web adds must be added here, or its rows read ``[withheld]``."""
    source = (
        Path(__file__).resolve().parents[3] / "frontend" / "src" / "app" / "routePatterns.ts"
    ).read_text(encoding="utf-8")
    declared = re.search(r"export const ROUTE_PATTERNS = \[(.*?)\] as const;", source, re.S)
    assert declared is not None
    assert tuple(re.findall(r'"([^"]*)"', declared.group(1))) == WEB_ROUTE_PATTERNS


def test_a_path_without_an_id_is_kept_and_a_missing_path_stays_missing() -> None:
    assert public_path("/api/v1/boards") == "/api/v1/boards"
    assert public_path(None) is None
    assert public_path(f"/x/{BOARD}{BOARD}") == "/x/{id}{id}"


def test_a_file_over_the_ceiling_keeps_the_newest_rows_and_says_it_was_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(private_log, "EXPORT_MAX_ROWS", 3)
    log, _ = service(*(entry(minute) for minute in range(1, 6)))
    _, content = exported(log)
    rows = content["rows"]
    assert isinstance(rows, list)
    assert [row["id"] for row in rows if isinstance(row, dict)] == [5, 4, 3]
    assert (content["row_count"], content["truncated"]) == (3, True)


def test_a_file_exactly_at_the_ceiling_is_not_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(private_log, "EXPORT_MAX_ROWS", 3)
    log, _ = service(*(entry(minute) for minute in range(1, 4)))
    _, content = exported(log)
    assert (content["row_count"], content["truncated"]) == (3, False)


def test_the_file_holds_at_most_fifty_thousand_rows() -> None:
    assert EXPORT_MAX_ROWS == 50_000
    _, state = service(entry(1))
    row = row_out(state.log_entries[1])
    export = log_export(
        [row] * (EXPORT_MAX_ROWS + 1),
        form="public",
        query=LogQuery(),
        truncated=False,
        installation=INSTALLATION,
        exported_at=EXPORTED_AT,
    )
    assert (export["row_count"], export["truncated"], len(export["rows"])) == (
        EXPORT_MAX_ROWS,
        True,
        EXPORT_MAX_ROWS,
    )


@pytest.mark.parametrize(
    "actor", [MEMBER, ADMIN_KEY, AGENT_KEY, SYSTEM], ids=["member", "admin key", "key", "system"]
)
def test_anyone_but_a_signed_in_administrator_is_refused_the_file(actor: ActorContext) -> None:
    log, _ = service(entry(1))
    with pytest.raises(Forbidden):
        log.export(actor, LogFilters(), form="full")


def test_an_unknown_form_is_refused() -> None:
    log, _ = service(entry(1))
    with pytest.raises(ValidationFailure) as refused:
        log.export(ADMIN, LogFilters(), form="private")
    assert refused.value.details == {"form": "private", "allowed": ["public", "full"]}


# --- the number of days --------------------------------------------------------------------------


def settings_service() -> tuple[PrivateLogService, RegistryState, FakeRegistryUnitOfWork]:
    state = RegistryState()
    state.actors[ADMIN.actor_id] = actor_row(ADMIN.actor_id)
    store = FakeRegistryUnitOfWork(state)
    log = PrivateLogService(
        store,
        default_keep_days=90,
        max_rows=1_000_000,
        installation=INSTALLATION,
        clock=lambda: EXPORTED_AT,
    )
    return log, state, store


def test_the_settings_say_the_default_and_the_bounds_while_nobody_set_a_number() -> None:
    log, _, _ = settings_service()
    assert log.settings(ADMIN) == {
        "keep_days": 90,
        "default_keep_days": 90,
        "min_days": 1,
        "max_days": 3650,
        "max_rows": 1_000_000,
    }


def test_a_saved_number_is_stored_with_who_and_when_and_is_in_force() -> None:
    log, state, _ = settings_service()
    answer = log.save_settings(ADMIN, 30)
    assert answer["keep_days"] == 30
    assert answer["default_keep_days"] == 90
    assert state.log_settings == LogSettingsRow(
        id=LOG_SETTINGS_ID, keep_days=30, updated_at="2026-12-03T23:30:00Z", updated_by="user-ada"
    )
    assert log.settings(ADMIN)["keep_days"] == 30
    assert log.read(ADMIN, LogFilters(), limit=1, offset=0)["log"]["keep_days"] == 30


def test_the_next_cleaning_uses_the_saved_number_without_a_restart() -> None:
    log, _, store = settings_service()
    cleaning = LogStore(store, keep_days=90)
    assert cleaning.keep_days_in_force() == 90
    log.save_settings(ADMIN, 7)
    assert cleaning.keep_days_in_force() == 7


def test_a_change_is_logged_as_one_line_with_the_old_and_the_new_number(
    caplog: pytest.LogCaptureFixture,
) -> None:
    log, _, _ = settings_service()
    with caplog.at_level(logging.INFO, logger="tralala.private_log"):
        log.save_settings(ADMIN, 30)
        log.save_settings(ADMIN, 365)
    assert events(caplog.records) == [
        {
            "event": KEEP_DAYS_CHANGED,
            "actor_id": "user-ada",
            "old_keep_days": 90,
            "new_keep_days": 30,
        },
        {
            "event": KEEP_DAYS_CHANGED,
            "actor_id": "user-ada",
            "old_keep_days": 30,
            "new_keep_days": 365,
        },
    ]


@pytest.mark.parametrize("days", [1, 90, 3650])
def test_a_number_within_the_bounds_is_saved(days: int) -> None:
    log, state, _ = settings_service()
    assert log.save_settings(ADMIN, days)["keep_days"] == days
    assert state.log_settings is not None
    assert state.log_settings.keep_days == days


@pytest.mark.parametrize("days", [0, -1, 3651, 100_000])
def test_a_number_outside_the_bounds_is_refused_and_nothing_is_stored(days: int) -> None:
    log, state, _ = settings_service()
    with pytest.raises(ValidationFailure) as refused:
        log.save_settings(ADMIN, days)
    assert refused.value.status_code == 422
    assert refused.value.details == {"keep_days": days, "min_days": 1, "max_days": 3650}
    assert state.log_settings is None


@pytest.mark.parametrize(
    "actor", [MEMBER, ADMIN_KEY, AGENT_KEY, SYSTEM], ids=["member", "admin key", "key", "system"]
)
def test_anyone_but_a_signed_in_administrator_is_refused_the_settings(
    actor: ActorContext,
) -> None:
    log, state, _ = settings_service()
    with pytest.raises(Forbidden):
        log.settings(actor)
    with pytest.raises(Forbidden):
        log.save_settings(actor, 30)
    assert state.log_settings is None


def test_the_request_refuses_unknown_fields_and_a_number_that_is_no_integer() -> None:
    assert LogSettingsUpdate.model_validate({"keep_days": 30}).keep_days == 30
    for body in ({"keep_days": 30, "max_rows": 5}, {"keep_days": "30"}, {"keep_days": 30.5}, {}):
        with pytest.raises(PydanticValidationError):
            LogSettingsUpdate.model_validate(body)
