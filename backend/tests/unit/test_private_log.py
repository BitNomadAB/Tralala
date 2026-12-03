"""The administrator's reading of the installation's own log, on the fakes: who may read it, the
filters, the free text taken literally, the stable sorting and the pages."""

from __future__ import annotations

import pytest

from app.core.context import ROLE_ADMIN, ROLE_MEMBER, ActorContext
from app.core.errors import Forbidden, ValidationFailure
from app.db.generated.registry import LogSettingsRow
from app.repositories.log_entries import LOG_SETTINGS_ID, LogQuery, NewLogEntry
from app.services.private_log import (
    BUILD_UNKNOWN,
    LogFilters,
    PrivateLogService,
    extra_object,
    row_out,
    selection,
    trace_frames,
)
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState, actor_row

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


def service(*entries: NewLogEntry) -> tuple[PrivateLogService, RegistryState]:
    state = RegistryState()
    store = FakeRegistryUnitOfWork(state)
    with store.writer() as repos:
        repos.log.append(entries)
    return PrivateLogService(store, default_keep_days=90, max_rows=1_000_000), state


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
