"""The log's repository on the fake: a batch is stored in order with the next ids, the oldest rows
go first and at most a batch at a time, and the number of days is one row that names its actor."""

from __future__ import annotations

import pytest

from app.db.generated.registry import LogSettingsRow
from app.repositories.log_entries import LOG_SETTINGS_ID, NewLogEntry
from tests.unit.fakes.registry import (
    ConstraintError,
    FakeLogRepository,
    FakeRegistryUnitOfWork,
    RegistryState,
    actor_row,
)


def entry(ts: str, event: str = "http_request", **columns: str) -> NewLogEntry:
    return NewLogEntry(
        ts=ts,
        level="INFO",
        outcome=columns.get("outcome", "ok"),
        event=event,
        logger="tralala",
        source=columns.get("source", "server"),
    )


def stamp(minute: int) -> str:
    return f"2026-12-03T10:{minute:02d}:00.000Z"


def filled(*minutes: int) -> tuple[RegistryState, FakeLogRepository]:
    state = RegistryState()
    log = FakeLogRepository(state)
    log.append([entry(stamp(minute), f"event-{minute}") for minute in minutes])
    return state, log


def test_a_batch_is_stored_in_order_with_the_next_ids() -> None:
    state, log = filled(1, 2)
    log.append([entry(stamp(3), "event-3")])
    assert [(row.id, row.event, row.source) for row in state.log_entries.values()] == [
        (1, "event-1", "server"),
        (2, "event-2", "server"),
        (3, "event-3", "server"),
    ]
    assert log.count() == 3
    assert log.oldest_ts() == stamp(1)


def test_an_empty_log_has_no_oldest_time() -> None:
    _, log = filled()
    assert log.count() == 0
    assert log.oldest_ts() is None


@pytest.mark.parametrize("columns", [{"outcome": "fine"}, {"source": "browser"}])
def test_an_outcome_or_source_outside_the_check_is_refused(columns: dict[str, str]) -> None:
    state, log = filled()
    with pytest.raises(ConstraintError):
        log.append([entry(stamp(1), **columns)])
    assert state.log_entries == {}


def test_rows_older_than_a_time_go_oldest_first_and_at_most_the_limit() -> None:
    state, log = filled(5, 1, 3, 4, 2)
    assert log.delete_older_than(stamp(4), limit=2) == 2
    assert sorted(row.event for row in state.log_entries.values()) == [
        "event-3",
        "event-4",
        "event-5",
    ]
    assert log.delete_older_than(stamp(4), limit=2) == 1
    assert log.delete_older_than(stamp(4), limit=2) == 0
    assert log.oldest_ts() == stamp(4)


def test_a_limit_of_nothing_removes_nothing() -> None:
    _, log = filled(1, 2)
    assert log.delete_older_than(stamp(9), limit=0) == 0
    assert log.delete_oldest_over(0, limit=0) == 0
    assert log.count() == 2


def test_rows_over_the_ceiling_go_oldest_first_and_at_most_the_limit() -> None:
    state, log = filled(4, 1, 5, 2, 3)
    assert log.delete_oldest_over(2, limit=2) == 2
    assert sorted(row.event for row in state.log_entries.values()) == [
        "event-3",
        "event-4",
        "event-5",
    ]
    assert log.delete_oldest_over(2, limit=2) == 1
    assert log.delete_oldest_over(2, limit=2) == 0
    assert sorted(row.event for row in state.log_entries.values()) == ["event-4", "event-5"]


def test_rows_at_the_same_time_go_in_the_order_they_were_stored() -> None:
    state, log = filled()
    log.append([entry(stamp(1), "first"), entry(stamp(1), "second")])
    assert log.delete_oldest_over(1, limit=10) == 1
    assert [row.event for row in state.log_entries.values()] == ["second"]


def test_the_number_of_days_is_one_row_that_a_save_replaces() -> None:
    state = RegistryState()
    state.actors["admin"] = actor_row("admin")
    log = FakeLogRepository(state)
    assert log.settings() is None
    first = LogSettingsRow(
        id=LOG_SETTINGS_ID, keep_days=30, updated_at=stamp(1), updated_by="admin"
    )
    log.save_settings(first)
    log.save_settings(first.__replace__(keep_days=7, updated_at=stamp(2)))
    assert log.settings() == first.__replace__(keep_days=7, updated_at=stamp(2))


@pytest.mark.parametrize(
    "row",
    [
        LogSettingsRow(id=2, keep_days=30, updated_at=stamp(1), updated_by=None),
        LogSettingsRow(id=LOG_SETTINGS_ID, keep_days=0, updated_at=stamp(1), updated_by=None),
        LogSettingsRow(id=LOG_SETTINGS_ID, keep_days=30, updated_at=stamp(1), updated_by="ghost"),
    ],
)
def test_a_settings_row_the_schema_refuses_is_refused(row: LogSettingsRow) -> None:
    state = RegistryState()
    with pytest.raises(ConstraintError):
        FakeLogRepository(state).save_settings(row)
    assert state.log_settings is None


def test_a_writer_that_fails_leaves_the_log_as_it_was() -> None:
    state, _ = filled(1)
    store = FakeRegistryUnitOfWork(state)
    with pytest.raises(RuntimeError), store.writer() as repos:
        repos.log.append([entry(stamp(2))])
        repos.log.save_settings(
            LogSettingsRow(id=LOG_SETTINGS_ID, keep_days=5, updated_at=stamp(2), updated_by=None)
        )
        raise RuntimeError("boom")
    assert list(state.log_entries) == [1]
    assert state.log_settings is None
    assert store.rollbacks == 1
