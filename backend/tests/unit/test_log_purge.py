"""The log cleans itself, on the fakes: rows older than the number of days go in batches, then the
oldest rows over the ceiling; the number of days is a person's when one is set and the setting's
otherwise; a purge that fails is logged and never raises."""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.db.generated.registry import LogSettingsRow
from app.repositories.log_entries import LOG_SETTINGS_ID, NewLogEntry
from app.services.log_rows import timestamp
from app.services.log_store import DEFAULT_KEEP_DAYS, DEFAULT_MAX_ROWS, PURGE_BATCH, LogStore
from tests.unit.fakes.registry import (
    FakeRegistryRepositories,
    FakeRegistryUnitOfWork,
    RegistryState,
    actor_row,
)
from tests.unit.log_lines import events

NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)


class FailingWrites(FakeRegistryUnitOfWork):
    """The registry's unit of work, whose writer fails while ``failing`` is set."""

    failing = True

    @contextmanager
    def writer(self) -> Generator[FakeRegistryRepositories]:
        if self.failing:
            raise OSError("database is locked")
        with super().writer() as repos:
            yield repos


def aged(state: RegistryState, *days: float) -> None:
    """One row per age in days, stored oldest first; its event names its age."""
    rows = [
        NewLogEntry(
            ts=timestamp(NOW - timedelta(days=age)),
            level="INFO",
            outcome="ok",
            event=f"{age:g}d",
            logger="tralala",
        )
        for age in sorted(days, reverse=True)
    ]
    with FakeRegistryUnitOfWork(state).writer() as repos:
        repos.log.append(rows)


def left(state: RegistryState) -> list[str]:
    return [row.event for row in state.log_entries.values()]


def store(
    state: RegistryState,
    *,
    keep_days: int = DEFAULT_KEEP_DAYS,
    max_rows: int = DEFAULT_MAX_ROWS,
    purge_batch: int = PURGE_BATCH,
) -> tuple[LogStore, FakeRegistryUnitOfWork]:
    unit = FakeRegistryUnitOfWork(state)
    log = LogStore(
        unit, keep_days=keep_days, max_rows=max_rows, purge_batch=purge_batch, clock=lambda: NOW
    )
    return log, unit


def test_the_defaults_keep_ninety_days_and_a_million_rows() -> None:
    settings = Settings()
    assert (settings.log_keep_days, settings.log_max_rows) == (90, 1_000_000)
    assert (DEFAULT_KEEP_DAYS, DEFAULT_MAX_ROWS) == (90, 1_000_000)


def test_a_setting_out_of_range_stops_the_start() -> None:
    with pytest.raises(ValueError, match="greater than or equal to 1"):
        Settings(log_keep_days=0)
    with pytest.raises(ValueError, match="greater than or equal to 0"):
        Settings(log_max_rows=-1)


def test_rows_older_than_the_days_go_in_batches() -> None:
    state = RegistryState()
    aged(state, 40, 35, 31, 30.5, 29, 1, 0)
    log, unit = store(state, keep_days=30, purge_batch=2)
    report = log.purge()
    assert report == {"keep_days": 30, "older": 4, "over_ceiling": 0}
    assert left(state) == ["29d", "1d", "0d"]
    # Three transactions of at most two rows (2, 2, 0), then one for the ceiling (0).
    assert unit.commits == 4


def test_the_days_a_person_set_win_over_the_setting() -> None:
    state = RegistryState()
    state.actors["admin"] = actor_row("admin")
    state.log_settings = LogSettingsRow(
        id=LOG_SETTINGS_ID, keep_days=7, updated_at=timestamp(NOW), updated_by="admin"
    )
    aged(state, 10, 8, 6, 1)
    log, _ = store(state, keep_days=90)
    assert log.keep_days_in_force() == 7
    assert log.purge()["older"] == 2
    assert left(state) == ["6d", "1d"]


def test_without_a_row_the_setting_decides() -> None:
    state = RegistryState()
    aged(state, 10, 8, 6, 1)
    log, _ = store(state, keep_days=9)
    assert log.keep_days_in_force() == 9
    assert log.purge()["older"] == 1
    assert left(state) == ["8d", "6d", "1d"]


def test_rows_over_the_ceiling_go_oldest_first_in_batches() -> None:
    state = RegistryState()
    aged(state, 5, 4, 3, 2, 1, 0)
    log, unit = store(state, max_rows=2, purge_batch=3)
    report = log.purge()
    assert report == {"keep_days": DEFAULT_KEEP_DAYS, "older": 0, "over_ceiling": 4}
    assert left(state) == ["1d", "0d"]
    # One transaction for age (0), then 3 and 1 over the ceiling.
    assert unit.commits == 3


def test_a_ceiling_of_nothing_is_switched_off() -> None:
    state = RegistryState()
    aged(state, 3, 2, 1)
    log, _ = store(state, max_rows=0)
    assert log.purge()["over_ceiling"] == 0
    assert len(left(state)) == 3


def test_age_goes_first_and_the_ceiling_counts_what_is_left() -> None:
    state = RegistryState()
    aged(state, 100, 95, 3, 2, 1)
    log, _ = store(state, keep_days=90, max_rows=2)
    assert log.purge() == {"keep_days": 90, "older": 2, "over_ceiling": 1}
    assert left(state) == ["2d", "1d"]


def test_a_purge_that_fails_is_logged_and_never_raises(caplog: pytest.LogCaptureFixture) -> None:
    state = RegistryState()
    aged(state, 100)
    log = LogStore(FailingWrites(state), clock=lambda: NOW)
    with caplog.at_level(logging.INFO, logger="tralala.log_store"):
        assert log.purge_safely() is None
    assert events(caplog.records) == [{"event": "log_purge_failed", "error_type": "OSError"}]
    assert len(left(state)) == 1


def test_a_purge_that_removes_rows_says_how_many(caplog: pytest.LogCaptureFixture) -> None:
    state = RegistryState()
    aged(state, 100, 1)
    log, _ = store(state)
    with caplog.at_level(logging.INFO, logger="tralala.log_store"):
        assert log.purge_safely() == {"keep_days": 90, "older": 1, "over_ceiling": 0}
    assert events(caplog.records) == [
        {"event": "log_purged", "keep_days": 90, "older": 1, "over_ceiling": 0}
    ]


def test_a_purge_with_nothing_to_remove_says_nothing(caplog: pytest.LogCaptureFixture) -> None:
    state = RegistryState()
    aged(state, 1)
    log, _ = store(state)
    with caplog.at_level(logging.INFO, logger="tralala.log_store"):
        assert log.purge_safely() == {"keep_days": 90, "older": 0, "over_ceiling": 0}
    assert caplog.records == []
