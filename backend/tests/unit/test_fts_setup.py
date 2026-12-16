"""What a failed full-text index setup leaves behind (``app/core/fts_setup.py``).

Search answers with the LIKE fallback while a board has no index. A failure says so in the log,
once, by its type and frames, and a board whose setup only waited too long for SQLite's write lock
tries again on its next search instead of keeping the fallback until the process restarts.
"""

from __future__ import annotations

import logging

import pytest

from app.core.fts_setup import FTS_READY, FtsSetup, fts_setup_failed, is_lock_timeout
from tests.unit.log_lines import events

SQLITE_BUSY = 5
SQLITE_LOCKED = 6
SQLITE_CORRUPT = 11
SQLITE_BUSY_SNAPSHOT = SQLITE_BUSY | (2 << 8)


class DatabaseError(Exception):
    """Stands in for the driver's error (a unit test never imports ``sqlite3``): the driver sets
    ``sqlite_errorcode`` on an error SQLite raised."""

    def __init__(self, message: str, *, code: int) -> None:
        super().__init__(message)
        self.sqlite_errorcode = code


class WrappedError(Exception):
    """Stands in for SQLAlchemy's ``OperationalError``, raised from the driver's error."""


def _wrapped(code: int) -> WrappedError:
    """The error as ``raise ... from`` leaves it: the driver's error is its cause."""
    wrapped = WrappedError("(sqlite3.OperationalError) database is locked")
    wrapped.__cause__ = DatabaseError("database is locked", code=code)
    return wrapped


def test_a_busy_or_locked_database_is_a_lock_timeout() -> None:
    assert is_lock_timeout(DatabaseError("x", code=SQLITE_BUSY))
    assert is_lock_timeout(DatabaseError("x", code=SQLITE_LOCKED))
    assert is_lock_timeout(DatabaseError("x", code=SQLITE_BUSY_SNAPSHOT))
    assert is_lock_timeout(_wrapped(SQLITE_BUSY))


def test_any_other_failure_is_not_a_lock_timeout() -> None:
    assert not is_lock_timeout(DatabaseError("x", code=SQLITE_CORRUPT))
    assert not is_lock_timeout(_wrapped(SQLITE_CORRUPT))
    assert not is_lock_timeout(RuntimeError("no such module: fts5"))


def test_a_ready_index_is_available_and_kept() -> None:
    assert FtsSetup(available=True, lasting=True) == FTS_READY


def test_a_lock_timeout_is_logged_and_not_kept(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="tralala.search"):
        setup = fts_setup_failed(_wrapped(SQLITE_BUSY))
    assert setup == FtsSetup(available=False, lasting=False)
    [line] = events(caplog.records)
    assert line["event"] == "fts_unavailable"
    assert line["lock_timeout"] is True
    assert line["error_type"] == "WrappedError"


def test_another_failure_is_logged_and_kept(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="tralala.search"):
        setup = fts_setup_failed(RuntimeError("no such module: fts5"))
    assert setup == FtsSetup(available=False, lasting=True)
    [line] = events(caplog.records)
    assert (line["event"], line["lock_timeout"], line["error_type"]) == (
        "fts_unavailable",
        False,
        "RuntimeError",
    )
    assert "fts5" not in str(line)
