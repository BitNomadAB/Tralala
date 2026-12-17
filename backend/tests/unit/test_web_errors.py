"""An error a page of the web caught, on the fakes: who may report it, the row it becomes, the
limit per session and minute, and the request's bounds; the stored row read back by the
administrator, and its public form without the error's text."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import JsonValue
from pydantic import ValidationError as PydanticValidationError

from app.core.context import ROLE_ADMIN, ROLE_MEMBER, ActorContext
from app.core.errors import Forbidden, RateLimited
from app.repositories.log_entries import NewLogEntry
from app.schemas.log import (
    CLIENT_ERROR_BUILD_CHARS,
    CLIENT_ERROR_MESSAGE_CHARS,
    CLIENT_ERROR_NAME_CHARS,
    CLIENT_ERROR_ROUTE_CHARS,
    CLIENT_ERROR_STACK_CHARS,
    ClientErrorIn,
)
from app.services.log_rows import TEXT_COLUMN_CHARS
from app.services.log_store import LogQueue, LogStore
from app.services.private_log import BUILD_UNKNOWN, PrivateLogService
from app.services.private_log_checks import LogFilters
from app.services.web_errors import (
    STACK_LINE_CHARS,
    STACK_LINES,
    WEB_ERROR_EVENT,
    WEB_ERRORS_PER_MINUTE,
    WEB_LOGGER,
    WebErrorReport,
    WebErrorService,
    route_pattern,
    stack_lines,
)
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState

MEMBER = ActorContext(
    actor_id="user-bo",
    actor_type="user",
    actor_name="Bo",
    role=ROLE_MEMBER,
    session_id="session-bo",
    request_id="req-7",
)
ADMIN = ActorContext(
    actor_id="user-ada", actor_type="user", actor_name="Ada", role=ROLE_ADMIN, session_id="s-ada"
)
ADMIN_KEY = ActorContext(
    actor_id="user-ada", actor_type="user", actor_name="Ada", role=ROLE_ADMIN, credential_id="k1"
)
MEMBER_KEY = ActorContext(
    actor_id="user-bo",
    actor_type="user",
    actor_name="Bo",
    role=ROLE_MEMBER,
    session_id="session-bo",
    credential_id="k3",
)
AGENT_KEY = ActorContext(
    actor_id="agent-1", actor_type="agent", actor_name="Worker", credential_id="k2"
)
SYSTEM = ActorContext(actor_id="system:backup", actor_type="system", actor_name="Backup")
NO_SESSION = ActorContext(actor_id="user-bo", actor_type="user", actor_name="Bo", role=ROLE_MEMBER)

START = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
BOARD = "2d7d760c-8bb9-4ad3-90b5-7b763a30bae2"
STACK = (
    "\n    at BoardLoopsPage (http://localhost/assets/BoardLoopsPage-1a2b.js:1:200)\n\n"
    "    at Suspense\n    at RouteErrorBoundary"
)


class Clock:
    """A clock a test moves by hand."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


def report(**changes: str) -> WebErrorReport:
    given = {
        "name": "TypeError",
        "message": "board.lists is undefined",
        "component_stack": STACK,
        "route": "/boards/:boardId",
        "build": BUILD_UNKNOWN,
        **changes,
    }
    return WebErrorReport(**given)


def web_errors(clock: Clock | None = None, queue: LogQueue | None = None) -> WebErrorService:
    return WebErrorService(
        queue if queue is not None else LogQueue(),
        clock=clock if clock is not None else Clock(),
    )


def queued(service: WebErrorService) -> list[NewLogEntry]:
    return service.queue.take(100)


def extra_of(row: NewLogEntry) -> dict[str, JsonValue]:
    extra: JsonValue = json.loads(row.extra_json or "null")
    assert isinstance(extra, dict)
    return extra


# --- the row -------------------------------------------------------------------------------------


def test_a_caught_error_becomes_a_row_from_the_web() -> None:
    service = web_errors()
    assert service.record(MEMBER, report()) is True
    [row] = queued(service)
    assert row.source == "web"
    assert row.outcome == "error"
    assert row.level == "ERROR"
    assert row.event == WEB_ERROR_EVENT
    assert row.logger == WEB_LOGGER
    assert row.ts == "2026-12-03T10:00:00.000Z"
    assert row.error_type == "TypeError"
    assert row.error_message == "board.lists is undefined"
    assert row.path == "/boards/:boardId"
    assert row.actor_id == "user-bo"
    assert row.request_id == "req-7"
    assert row.method is None
    assert row.status is None
    assert row.trace_json is None
    assert extra_of(row) == {
        "build": "unknown",
        "component_stack": [
            "at BoardLoopsPage (http://localhost/assets/BoardLoopsPage-1a2b.js:1:200)",
            "at Suspense",
            "at RouteErrorBoundary",
        ],
    }


def test_the_error_text_and_the_name_are_cut_to_a_text_column() -> None:
    service = web_errors()
    service.record(MEMBER, report(message="m" * 4000, name="N" * 200))
    [row] = queued(service)
    assert row.error_message == "m" * TEXT_COLUMN_CHARS
    assert row.error_type == "N" * 200


def test_half_a_character_cut_by_the_browser_becomes_a_question_mark() -> None:
    service = web_errors()
    service.record(MEMBER, report(message="broke \ud83d", component_stack="at A\ud83d", build="b"))
    [row] = queued(service)
    assert row.error_message == "broke ?"
    assert extra_of(row) == {"build": "b", "component_stack": ["at A?"]}
    (row.error_message or "").encode("utf-8")
    (row.extra_json or "").encode("utf-8")


def test_an_empty_message_and_stack_store_nothing_for_them() -> None:
    service = web_errors()
    service.record(MEMBER, report(message="", component_stack=" \n "))
    [row] = queued(service)
    assert row.error_message is None
    assert extra_of(row) == {"build": "unknown"}


@pytest.mark.parametrize(
    ("route", "pattern"),
    [
        ("/boards/:boardId/loops/:loopId", "/boards/:boardId/loops/:loopId"),
        (f"/boards/{BOARD}", "/boards/{id}"),
        ("/settings/log?outcome=error#top", "/settings/log"),
        ("/discussions#reply", "/discussions"),
        ("  /  ", "/"),
    ],
)
def test_the_route_is_a_pattern_without_ids_a_query_or_a_fragment(
    route: str, pattern: str
) -> None:
    assert route_pattern(route) == pattern


def test_the_component_stack_keeps_a_bounded_number_of_bounded_lines() -> None:
    lines = stack_lines("\n".join(f"  at Component{index} {'x' * 300}" for index in range(40)))
    assert len(lines) == STACK_LINES
    assert lines[0].startswith("at Component0 ")
    assert all(len(line) == STACK_LINE_CHARS for line in lines)


def test_the_longest_stack_still_fits_the_extra_field() -> None:
    service = web_errors()
    service.record(MEMBER, report(component_stack="\n".join(["y" * 1000] * 40), build="b" * 100))
    [row] = queued(service)
    extra = extra_of(row)
    assert extra["build"] == "b" * 100
    stack = extra["component_stack"]
    assert isinstance(stack, list)
    assert len(stack) == STACK_LINES
    assert "_omitted" not in extra


# --- who may report ------------------------------------------------------------------------------


def test_a_member_and_an_administrator_may_report() -> None:
    service = web_errors()
    service.record(MEMBER, report())
    service.record(ADMIN, report())
    assert [row.actor_id for row in queued(service)] == ["user-bo", "user-ada"]


@pytest.mark.parametrize("actor", [ADMIN_KEY, MEMBER_KEY, AGENT_KEY, SYSTEM, NO_SESSION])
def test_anything_but_a_signed_in_session_is_refused_and_stores_nothing(
    actor: ActorContext,
) -> None:
    service = web_errors()
    with pytest.raises(Forbidden) as refused:
        service.record(actor, report())
    assert refused.value.code == "session_required"
    assert queued(service) == []


def test_a_refused_key_does_not_use_up_the_sessions_limit() -> None:
    service = web_errors()
    for _ in range(WEB_ERRORS_PER_MINUTE + 1):
        with pytest.raises(Forbidden):
            service.record(MEMBER_KEY, report())
    service.record(MEMBER, report())
    assert len(queued(service)) == 1


# --- the limit -----------------------------------------------------------------------------------


def test_a_session_stores_a_few_rows_a_minute_then_is_refused_without_a_row() -> None:
    clock = Clock()
    service = web_errors(clock)
    for second in range(WEB_ERRORS_PER_MINUTE):
        clock.now = START + timedelta(seconds=second)
        service.record(MEMBER, report())
    clock.now = START + timedelta(seconds=59)
    with pytest.raises(RateLimited) as limited:
        service.record(MEMBER, report())
    assert limited.value.code == "web_errors_limited"
    assert limited.value.status_code == 429
    assert limited.value.details == {"limit": WEB_ERRORS_PER_MINUTE, "window_seconds": 60}
    assert len(queued(service)) == WEB_ERRORS_PER_MINUTE


def test_a_minute_after_a_row_the_session_may_store_one_more() -> None:
    clock = Clock()
    service = web_errors(clock)
    service.record(MEMBER, report())
    clock.now = START + timedelta(seconds=30)
    for _ in range(WEB_ERRORS_PER_MINUTE - 1):
        service.record(MEMBER, report())
    # The first row is a minute old: one more fits, and the four from second 30 still count.
    clock.now = START + timedelta(minutes=1)
    service.record(MEMBER, report())
    with pytest.raises(RateLimited):
        service.record(MEMBER, report())
    assert len(queued(service)) == WEB_ERRORS_PER_MINUTE + 1


def test_each_session_has_its_own_limit() -> None:
    service = web_errors()
    other = ActorContext(
        actor_id="user-bo", actor_type="user", actor_name="Bo", session_id="session-bo-2"
    )
    for _ in range(WEB_ERRORS_PER_MINUTE):
        service.record(MEMBER, report())
    service.record(other, report())
    service.record(ADMIN, report())
    with pytest.raises(RateLimited):
        service.record(MEMBER, report())
    assert len(queued(service)) == WEB_ERRORS_PER_MINUTE + 2


def test_a_full_queue_drops_the_row_counts_it_and_still_answers() -> None:
    queue = LogQueue(capacity=1)
    service = web_errors(queue=queue)
    assert service.record(MEMBER, report()) is True
    assert service.record(MEMBER, report()) is False
    assert queue.take_lost() == {"queue_full": 1}


# --- the request ---------------------------------------------------------------------------------


def body(**changes: object) -> dict[str, object]:
    return {
        "name": "TypeError",
        "message": "board.lists is undefined",
        "component_stack": STACK,
        "route": "/boards/:boardId",
        "build": "unknown",
        **changes,
    }


def test_the_request_takes_the_five_fields() -> None:
    parsed = ClientErrorIn.model_validate(body())
    assert parsed.route == "/boards/:boardId"
    assert ClientErrorIn.model_validate(body(message="", component_stack="")).message == ""


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "https://example.com/boards/1"},
        {"name": "N" * (CLIENT_ERROR_NAME_CHARS + 1)},
        {"message": "m" * (CLIENT_ERROR_MESSAGE_CHARS + 1)},
        {"component_stack": "s" * (CLIENT_ERROR_STACK_CHARS + 1)},
        {"route": "/" * (CLIENT_ERROR_ROUTE_CHARS + 1)},
        {"build": "b" * (CLIENT_ERROR_BUILD_CHARS + 1)},
        {"name": ""},
        {"route": ""},
        {"build": ""},
        {"message": 42},
    ],
)
def test_the_request_refuses_unknown_fields_and_text_past_its_bounds(
    changes: dict[str, object],
) -> None:
    with pytest.raises(PydanticValidationError):
        ClientErrorIn.model_validate(body(**changes))


@pytest.mark.parametrize("missing", ["name", "message", "component_stack", "route", "build"])
def test_the_request_needs_every_field(missing: str) -> None:
    given = body()
    del given[missing]
    with pytest.raises(PydanticValidationError):
        ClientErrorIn.model_validate(given)


# --- read back -----------------------------------------------------------------------------------


def test_the_administrator_reads_the_row_and_its_public_form_leaves_out_the_text() -> None:
    store = FakeRegistryUnitOfWork(RegistryState())
    queue = LogQueue()
    web_errors(queue=queue).record(MEMBER, report())
    assert LogStore(store, queue=queue).flush() == 1
    log = PrivateLogService(
        store,
        default_keep_days=90,
        max_rows=1_000_000,
        installation={
            "build": BUILD_UNKNOWN,
            "registry_schema": "r",
            "board_schema": "b",
            "python": "3.13",
            "sqlite": "3.45",
            "platform": "posix",
        },
        clock=lambda: START,
    )
    [row] = log.read(ADMIN, LogFilters(outcome="error"), limit=50, offset=0)["rows"]
    assert (row["source"], row["error_type"]) == ("web", "TypeError")
    assert (row["path"], row["error_message"]) == ("/boards/:boardId", "board.lists is undefined")
    exported: JsonValue = json.loads(log.export(ADMIN, LogFilters(), form="public").content)
    assert isinstance(exported, dict)
    rows = exported["rows"]
    assert isinstance(rows, list)
    [public] = rows
    assert isinstance(public, dict)
    assert public["source"] == "web"
    assert "error_message" not in public
    assert "extra" not in public
