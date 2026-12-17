"""What a failed full-text index setup means for a board's search.

``storage/schema/fts.py`` creates a board's FTS5 index and its triggers, and rebuilds an index that
fell behind its table, in one write transaction; ``BoardDatabaseManager`` keeps the answer per board
so search does not try again on every request. Search answers with the LIKE fallback while a board
has no index, so a failure is logged as one line (:data:`FTS_UNAVAILABLE`, with ``error_fields``:
the type and the frames, never the message). A failure that only waited too long for SQLite's write
lock (``SQLITE_BUSY`` or ``SQLITE_LOCKED``) is not kept: the next search tries again. Any other
failure (no FTS5 in this SQLite, a damaged index, a failed rebuild) is kept until the process
restarts. Nothing here opens a database, so the unit suite holds it to fixed errors.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final

from .trace import error_fields

logger = logging.getLogger("tralala.search")

FTS_UNAVAILABLE: Final = "fts_unavailable"
"""The event of a failed index setup."""

LOCK_CODES: Final = frozenset({5, 6})
"""SQLite's primary result codes for a lock it could not take in time: ``SQLITE_BUSY`` and
``SQLITE_LOCKED`` (https://www.sqlite.org/rescode.html)."""

CHAIN_LIMIT: Final = 10
"""How many causes of an error are looked at for SQLite's code."""


@dataclass(frozen=True)
class FtsSetup:
    """Whether a board has its index, and whether that answer holds until the process restarts."""

    available: bool
    lasting: bool


FTS_READY: Final = FtsSetup(available=True, lasting=True)


def is_lock_timeout(error: BaseException) -> bool:
    """Whether SQLite gave up waiting for a lock somewhere in ``error``'s chain of causes.

    The driver sets ``sqlite_errorcode`` (the extended code, whose low byte is the primary one) on
    an error SQLite raised, and SQLAlchemy raises its own error from the driver's.
    """
    current: BaseException | None = error
    for _ in range(CHAIN_LIMIT):
        if current is None:
            return False
        code = getattr(current, "sqlite_errorcode", None)
        if isinstance(code, int) and code & 0xFF in LOCK_CODES:
            return True
        current = current.__cause__ or current.__context__
    return False


def fts_setup_failed(error: BaseException) -> FtsSetup:
    """Log a failed index setup once and say whether the board keeps the LIKE fallback."""
    lock_timeout = is_lock_timeout(error)
    logger.warning(FTS_UNAVAILABLE, extra={"lock_timeout": lock_timeout, **error_fields(error)})
    return FtsSetup(available=False, lasting=not lock_timeout)


__all__ = ["FTS_READY", "FTS_UNAVAILABLE", "FtsSetup", "fts_setup_failed", "is_lock_timeout"]
