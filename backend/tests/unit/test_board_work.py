"""Which key has worked with which board, on the fakes: a tool call that names a board writes the
key's time there at most once a minute, never for the global board; the window answers the keys
that worked within it and leaves the older ones out; a failed write never fails the tool."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.core.context import ActorContext
from app.services.agent_tools import note_board_work
from app.services.board_work import BoardWorkService
from tests.unit.fakes.registry import (
    ConstraintError,
    FakeRegistryUnitOfWork,
    RegistryState,
    actor_row,
    board_row,
)
from tests.unit.log_lines import events

PROJECT = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
GLOBAL = "33333333-3333-4333-8333-333333333333"
START = datetime(2026, 12, 2, 9, 0, 0, tzinfo=UTC)


class Clock:
    """A clock a test moves by hand."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def registry() -> RegistryState:
    state = RegistryState()
    for actor_id, name in (("key-claude", "Claude"), ("key-codex", "Codex")):
        state.actors[actor_id] = actor_row(actor_id, type_="agent", name=name)
    state.boards[PROJECT] = board_row(PROJECT, name="Shop")
    state.boards[OTHER] = board_row(OTHER, name="Billing")
    state.boards[GLOBAL] = board_row(GLOBAL, name="Global threads", is_global=True)
    return state


def service(state: RegistryState, clock: Clock, *, window_days: int = 14) -> BoardWorkService:
    return BoardWorkService(FakeRegistryUnitOfWork(state), window_days=window_days, clock=clock)


def key(actor_id: str = "key-claude") -> ActorContext:
    return ActorContext(
        actor_id=actor_id, actor_type="agent", actor_name=actor_id, credential_id=f"cred-{actor_id}"
    )


# --- writing --------------------------------------------------------------------------------------


def test_a_call_records_the_time_for_the_key_and_the_board() -> None:
    state, clock = registry(), Clock()
    assert service(state, clock).record(actor_id="key-claude", board_id=PROJECT) is True
    stored = state.board_work[("key-claude", PROJECT)]
    assert stored.worked_at == "2026-12-02T09:00:00Z"


def test_the_same_pair_is_written_at_most_once_a_minute() -> None:
    state, clock = registry(), Clock()
    work = service(state, clock)
    assert work.record(actor_id="key-claude", board_id=PROJECT) is True
    clock.advance(seconds=59)
    assert work.record(actor_id="key-claude", board_id=PROJECT) is False
    assert state.board_work[("key-claude", PROJECT)].worked_at == "2026-12-02T09:00:00Z"
    # Another board, or another key, has a minute of its own.
    assert work.record(actor_id="key-claude", board_id=OTHER) is True
    assert work.record(actor_id="key-codex", board_id=PROJECT) is True
    clock.advance(seconds=1)
    assert work.record(actor_id="key-claude", board_id=PROJECT) is True
    assert state.board_work[("key-claude", PROJECT)].worked_at == "2026-12-02T09:01:00Z"


def test_the_global_board_and_an_unknown_board_are_never_recorded() -> None:
    state, clock = registry(), Clock()
    work = service(state, clock)
    assert work.record(actor_id="key-claude", board_id=GLOBAL) is False
    assert work.record(actor_id="key-claude", board_id="not-a-board") is False
    assert state.board_work == {}


def test_a_board_id_spelled_otherwise_is_recorded_under_the_stored_id() -> None:
    state, clock = registry(), Clock()
    docs = "4a1b2c3d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
    state.boards[docs] = board_row(docs, name="Docs")
    work = service(state, clock)
    assert work.record(actor_id="key-claude", board_id=docs.upper()) is True
    assert work.record(actor_id="key-claude", board_id=docs) is False
    assert set(state.board_work) == {("key-claude", docs)}


def test_a_failed_write_raises_and_gives_its_minute_back() -> None:
    state, clock = registry(), Clock()
    work = service(state, clock)
    with pytest.raises(ConstraintError):
        work.record(actor_id="key-unknown", board_id=PROJECT)
    state.actors["key-unknown"] = actor_row("key-unknown", type_="agent", name="Late")
    assert work.record(actor_id="key-unknown", board_id=PROJECT) is True


def test_deleting_a_board_removes_who_worked_with_it() -> None:
    state, clock = registry(), Clock()
    service(state, clock).record(actor_id="key-claude", board_id=PROJECT)
    with FakeRegistryUnitOfWork(state).writer() as repos:
        repos.boards.delete(PROJECT)
    assert state.board_work == {}


# --- the window -----------------------------------------------------------------------------------


def test_the_window_answers_recent_keys_and_leaves_older_ones_out() -> None:
    state, clock = registry(), Clock()
    work = service(state, clock)
    work.record(actor_id="key-codex", board_id=PROJECT)
    clock.advance(days=10)
    work.record(actor_id="key-claude", board_id=PROJECT)
    clock.advance(days=5)
    # Codex worked 15 days ago, outside the 14-day window; Claude 5 days ago.
    assert work.workers(PROJECT) == [
        {"actor_id": "key-claude", "name": "Claude", "worked_at": "2026-12-12T09:00:00Z"}
    ]
    assert [row["name"] for row in work.workers(PROJECT, days=30)] == ["Claude", "Codex"]
    assert work.workers(OTHER) == []


def test_the_window_is_a_setting() -> None:
    state, clock = registry(), Clock()
    service(state, clock).record(actor_id="key-codex", board_id=PROJECT)
    clock.advance(days=3)
    assert service(state, clock, window_days=2).workers(PROJECT) == []
    assert [row["name"] for row in service(state, clock, window_days=3).workers(PROJECT)] == [
        "Codex"
    ]


def test_a_disabled_key_no_longer_counts() -> None:
    state, clock = registry(), Clock()
    service(state, clock).record(actor_id="key-codex", board_id=PROJECT)
    state.actors["key-codex"] = state.actors["key-codex"].__replace__(
        disabled_at="2026-12-02T10:00:00Z"
    )
    assert service(state, clock).workers(PROJECT) == []


def test_recent_answers_every_board_with_its_keys() -> None:
    state, clock = registry(), Clock()
    work = service(state, clock)
    work.record(actor_id="key-codex", board_id=PROJECT)
    clock.advance(minutes=5)
    work.record(actor_id="key-claude", board_id=PROJECT)
    work.record(actor_id="key-claude", board_id=OTHER)
    found = work.recent()
    assert sorted(found) == sorted([PROJECT, OTHER])
    assert [row["name"] for row in found[PROJECT]] == ["Claude", "Codex"]
    assert [row["name"] for row in found[OTHER]] == ["Claude"]


# --- a tool call ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tools:
    """The attribute of the composition root ``note_board_work`` uses."""

    board_work: BoardWorkService


def test_a_tool_call_with_a_board_id_updates_the_record() -> None:
    state, clock = registry(), Clock()
    tools = Tools(service(state, clock))
    note_board_work(tools, key(), "read_board", {"board_id": PROJECT})
    assert ("key-claude", PROJECT) in state.board_work


def test_a_tool_call_without_a_board_id_writes_nothing() -> None:
    state, clock = registry(), Clock()
    tools = Tools(service(state, clock))
    note_board_work(tools, key(), "list_boards", {})
    note_board_work(tools, key(), "ask_globally", {"title": "Free?", "question": "Is it?"})
    assert state.board_work == {}


def test_a_call_that_did_not_come_through_a_key_writes_nothing() -> None:
    state, clock = registry(), Clock()
    person = ActorContext(actor_id="key-claude", actor_type="user", actor_name="Ann")
    note_board_work(Tools(service(state, clock)), person, "read_board", {"board_id": PROJECT})
    assert state.board_work == {}


def test_a_failed_write_never_fails_the_tool(caplog: pytest.LogCaptureFixture) -> None:
    state, clock = registry(), Clock()
    tools = Tools(service(state, clock))
    with caplog.at_level(logging.WARNING, logger="tralala.agent_tools"):
        note_board_work(tools, key("key-unknown"), "read_board", {"board_id": PROJECT})
    assert events(caplog.records) == [
        {
            "event": "tool_board_work_failed",
            "tool": "read_board",
            "board_id": PROJECT,
            "error": "ConstraintError",
        }
    ]
    assert state.board_work == {}


# --- active_keys for read_board ------------------------------------------------------------------


def test_active_keys_on_a_project_board_excludes_other_boards_disabled_and_users() -> None:
    state, clock = registry(), Clock()
    state.actors["user-1"] = actor_row("user-1", type_="user", name="Alice")
    state.actors["key-disabled"] = actor_row(
        "key-disabled", type_="agent", name="Retired", disabled_at="2026-12-01T00:00:00Z"
    )
    work = service(state, clock)
    work.record(actor_id="key-claude", board_id=PROJECT)
    clock.advance(minutes=2)
    work.record(actor_id="key-codex", board_id=OTHER)
    work.record(actor_id="key-disabled", board_id=PROJECT)
    work.record(actor_id="user-1", board_id=PROJECT)
    assert work.active_keys(PROJECT) == [
        {"id": "key-claude", "name": "Claude", "last_active_at": "2026-12-02T09:00:00Z"}
    ]


def test_active_keys_on_the_global_board_only_returns_keys_from_readable_boards() -> None:
    state, clock = registry(), Clock()
    work = service(state, clock)
    work.record(actor_id="key-claude", board_id=PROJECT)
    clock.advance(minutes=5)
    work.record(actor_id="key-codex", board_id=OTHER)
    clock.advance(minutes=5)
    work.record(actor_id="key-claude", board_id=OTHER)
    assert work.active_keys(GLOBAL, readable_board_ids=[]) == []
    assert work.active_keys(GLOBAL, readable_board_ids=[PROJECT]) == [
        {"id": "key-claude", "name": "Claude", "last_active_at": "2026-12-02T09:00:00Z"}
    ]
    assert work.active_keys(GLOBAL, readable_board_ids=[PROJECT, OTHER]) == [
        {"id": "key-claude", "name": "Claude", "last_active_at": "2026-12-02T09:10:00Z"},
        {"id": "key-codex", "name": "Codex", "last_active_at": "2026-12-02T09:05:00Z"},
    ]
