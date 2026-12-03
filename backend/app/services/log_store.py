"""The installation's own log: every line the backend logs is also stored in the registry
(``log_entries``), in the background, so a person can read it later without the server's console.
Nothing here ever sends anything out of the installation.

The log must never slow down or stop what it logs, so the work is split in two:

- :class:`LogHandler`, on the root ``tralala`` logger beside the stderr handler, turns a record into
  a row on the thread that logs (``services/log_rows.py``) and puts it on a bounded
  :class:`LogQueue`. It never raises and never waits: a full queue drops the new row and counts it.
- :class:`LogStore` runs one daemon thread that writes the queue in batches through the registry's
  unit of work, every :data:`FLUSH_SECONDS` or as soon as a batch is full. A write that fails is
  caught, counted and said on stderr directly, never through the stored path; the rows it held are
  lost and counted. The next write that succeeds adds one row (``log_rows_dropped``) with every
  count since the last one, so a gap in the log says so.

The writer's own lines (the logger :data:`WRITER_LOGGER`, and any line logged on the writer's
thread, such as one from the registry while it writes) are left out of the handler, so a failure
cannot feed itself. They still reach stderr through the stderr handler.

The handler is attached after the start has migrated the registry (``Services.initialize``) and
detached at shutdown, after which the queue is written out within :data:`DRAIN_SECONDS`.

The log cleans itself (:meth:`LogStore.purge`): at start (the lifespan in ``app/main.py``) and then
every :data:`PURGE_SECONDS` on the same thread, rows older than the number of days are removed, then
the oldest rows over the ceiling of rows, :data:`PURGE_BATCH` rows per transaction so no other
writer waits long. The number of days is the one a person set (``log_settings``) and otherwise the
setting ``TRALALA_LOG_KEEP_DAYS``; the ceiling is ``TRALALA_LOG_MAX_ROWS`` (0 switches it off).

``flush``, ``drain`` and ``purge`` are plain methods, so the unit tests run them on the fakes
without the thread, and the thread's loop stays thin.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Event, Lock, Thread
from typing import Final, TextIO, TypedDict

from ..core.logging import ROOT_LOGGER, JsonFormatter
from ..repositories.log_entries import LogRepository, NewLogEntry
from ..repositories.registry import RegistryUnitOfWork
from .log_rows import WRITER_LOGGER, dropped_entry, entry_from_record, timestamp

QUEUE_CAPACITY: Final = 10_000
"""The most rows waiting to be written; a row beyond it is dropped and counted."""
BATCH_SIZE: Final = 500
"""The most rows one write transaction stores; a full batch wakes the writer at once."""
FLUSH_SECONDS: Final = 2.0
"""How long a row waits at most before the writer stores it."""
DRAIN_SECONDS: Final = 3.0
"""How long the writer goes on storing the queue after the server is told to stop."""
PURGE_SECONDS: Final = 3600.0
"""How often the writer removes what the log no longer keeps."""
PURGE_BATCH: Final = 2_000
"""The most rows one purge transaction removes."""

DEFAULT_KEEP_DAYS: Final = 90
DEFAULT_MAX_ROWS: Final = 1_000_000

DROPPED_QUEUE_FULL: Final = "queue_full"
DROPPED_UNREADABLE: Final = "unreadable"
DROPPED_WRITE_FAILED: Final = "write_failed"

# WRITER_LOGGER, spelled out so the log guard sees a logger in the ``tralala`` tree.
logger = logging.getLogger("tralala.log_store")


def _now() -> datetime:
    return datetime.now(UTC)


class LogQueue:
    """The rows waiting to be written, at most ``capacity``, and the count of those lost.

    Every thread that logs offers rows and the writer takes them, so both go through one lock.
    ``ready`` is set when a batch is full (or the writer is told to stop), which wakes the writer
    before its interval ends.
    """

    def __init__(self, capacity: int = QUEUE_CAPACITY, batch_size: int = BATCH_SIZE) -> None:
        self.capacity = capacity
        self.batch_size = batch_size
        self.ready = Event()
        self._lock = Lock()
        self._rows: deque[NewLogEntry] = deque()
        self._lost: Counter[str] = Counter()

    def __len__(self) -> int:
        with self._lock:
            return len(self._rows)

    def offer(self, entry: NewLogEntry) -> bool:
        """Queue ``entry``; False (and counted) when the queue is full. Never waits."""
        with self._lock:
            if len(self._rows) >= self.capacity:
                self._lost[DROPPED_QUEUE_FULL] += 1
                return False
            self._rows.append(entry)
            full = len(self._rows) >= self.batch_size
        if full:
            self.ready.set()
        return True

    def take(self, limit: int) -> list[NewLogEntry]:
        """The oldest ``limit`` rows, taken off the queue."""
        with self._lock:
            return [self._rows.popleft() for _ in range(min(limit, len(self._rows)))]

    def lose(self, reason: str, rows: int = 1) -> None:
        """Count ``rows`` rows lost for ``reason``."""
        if rows > 0:
            with self._lock:
                self._lost[reason] += rows

    def take_lost(self) -> dict[str, int]:
        """Every count of lost rows since the last call, by reason; the counts start again."""
        with self._lock:
            lost = dict(self._lost)
            self._lost.clear()
            return lost

    def give_back_lost(self, lost: dict[str, int]) -> None:
        """Counts taken for a write that failed, so the next write still reports them."""
        with self._lock:
            self._lost.update(lost)


class PurgeReport(TypedDict):
    """What one purge removed: rows older than ``keep_days`` and rows over the ceiling."""

    keep_days: int
    older: int
    over_ceiling: int


class LogHandler(logging.Handler):
    """Puts a row for every record on the queue; never raises and never waits."""

    def __init__(self, queue: LogQueue) -> None:
        super().__init__()
        self.queue = queue
        self._row_formatter = JsonFormatter()
        self.writer_thread: int | None = None
        """The id of the writer's thread, whose own lines are never stored."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.name == WRITER_LOGGER or (
                self.writer_thread is not None and record.thread == self.writer_thread
            ):
                return
            entry = entry_from_record(record, self._row_formatter)
            if entry is not None:
                self.queue.offer(entry)
        except Exception:  # noqa: BLE001 - the log never stops what it logs
            self.queue.lose(DROPPED_UNREADABLE)


class LogStore:
    """Writes the queue to ``log_entries`` on one daemon thread."""

    def __init__(
        self,
        store: RegistryUnitOfWork,
        *,
        keep_days: int = DEFAULT_KEEP_DAYS,
        max_rows: int = DEFAULT_MAX_ROWS,
        purge_batch: int = PURGE_BATCH,
        queue: LogQueue | None = None,
        clock: Callable[[], datetime] = _now,
        stream: TextIO | None = None,
    ) -> None:
        self.store = store
        self.keep_days = keep_days
        """The number of days while no person has set one."""
        self.max_rows = max_rows
        """The ceiling of rows; 0 switches it off."""
        self.purge_batch = max(1, purge_batch)
        # An empty queue is falsy (it has a length), so ``queue or ...`` would replace it.
        self.queue = queue if queue is not None else LogQueue()
        self.handler = LogHandler(self.queue)
        self._clock = clock
        self._stream = stream
        self._formatter = JsonFormatter()
        self._stop = Event()
        self._thread: Thread | None = None
        self._lock = Lock()
        self.failed_writes = 0
        """How many writes failed since the start."""

    # --- the handler and the thread ----------------------------------------------------------

    def attach(self) -> None:
        """Put the handler on the root ``tralala`` logger, once."""
        root = logging.getLogger(ROOT_LOGGER)
        if self.handler not in root.handlers:
            root.addHandler(self.handler)

    def detach(self) -> None:
        logging.getLogger(ROOT_LOGGER).removeHandler(self.handler)

    def start(self) -> None:
        """Attach the handler and start the writer; a second call does nothing."""
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = Thread(target=self._loop, name="tralala-log", daemon=True)
        self._thread.start()
        self.attach()

    def stop(self, timeout: float = DRAIN_SECONDS + 2.0) -> None:
        """Detach the handler, then let the writer store what is queued (at most
        :data:`DRAIN_SECONDS`) and end."""
        self.detach()
        self._stop.set()
        self.queue.ready.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            self._thread = None

    def _loop(self) -> None:
        self.handler.writer_thread = threading.get_ident()
        # The start has purged already (the lifespan), so the first purge here is an hour later.
        next_purge = time.monotonic() + PURGE_SECONDS
        while not self._stop.is_set():
            self.queue.ready.wait(FLUSH_SECONDS)
            self.queue.ready.clear()
            self.flush()
            if len(self.queue) >= self.queue.batch_size:
                self.queue.ready.set()  # a full batch is still waiting: write it at once
            if time.monotonic() >= next_purge:
                self.purge_safely()
                next_purge = time.monotonic() + PURGE_SECONDS
        self.drain(time.monotonic() + DRAIN_SECONDS, clock=time.monotonic)

    # --- the work, without the thread --------------------------------------------------------

    def flush(self, limit: int | None = None) -> int:
        """Store one batch of the queue (``limit`` rows, the queue's batch size by default), and
        the row with the lost counts when there are any; how many rows were stored. Never raises:
        a failed write is counted and said on stderr."""
        batch = self.queue.take(self.queue.batch_size if limit is None else limit)
        lost = self.queue.take_lost()
        rows = [*batch, dropped_entry(lost, at=self._clock())] if lost else batch
        if not rows:
            return 0
        try:
            with self.store.writer() as repos:
                repos.log.append(rows)
        except Exception as error:  # noqa: BLE001 - a failed write never stops the writer
            self.queue.give_back_lost(lost)
            self.queue.lose(DROPPED_WRITE_FAILED, len(batch))
            self._report_failure(error, len(batch))
            return 0
        return len(rows)

    def drain(self, deadline: float, *, clock: Callable[[], float]) -> int:
        """Store the queue until it is empty, a write fails or ``clock`` passes ``deadline``; how
        many rows were stored."""
        stored = 0
        while clock() < deadline:
            written = self.flush()
            if written == 0:
                break
            stored += written
        return stored

    def keep_days_in_force(self) -> int:
        """The number of days a person set, or the setting while nobody has."""
        with self.store.reader() as repos:
            row = repos.log.settings()
        return self.keep_days if row is None else row.keep_days

    def _remove_in_batches(self, remove: Callable[[LogRepository], int]) -> int:
        """Run ``remove`` in one write transaction after another until it removes less than a
        batch; how many rows it removed in all."""
        removed = 0
        while True:
            with self.store.writer() as repos:
                count = remove(repos.log)
            removed += count
            if count < self.purge_batch:
                return removed

    def purge(self) -> PurgeReport:
        """Remove the rows older than the number of days, then the oldest rows over the ceiling,
        :attr:`purge_batch` rows per transaction. Raises what the registry raises."""
        keep_days = self.keep_days_in_force()
        before = timestamp(self._clock() - timedelta(days=keep_days))
        limit = self.purge_batch
        ceiling = self.max_rows
        older = self._remove_in_batches(lambda log: log.delete_older_than(before, limit=limit))
        over_ceiling = (
            self._remove_in_batches(lambda log: log.delete_oldest_over(ceiling, limit=limit))
            if ceiling > 0
            else 0
        )
        return {"keep_days": keep_days, "older": older, "over_ceiling": over_ceiling}

    def purge_safely(self) -> PurgeReport | None:
        """:meth:`purge`, logged; a failure is logged with the error's type and never raises, so it
        never stops the start or the writer. The writer's logger is never stored, so these lines
        reach stderr only."""
        try:
            report = self.purge()
        except Exception as error:  # noqa: BLE001 - a failed purge waits for the next one
            logger.error("log_purge_failed", extra={"error_type": type(error).__name__})
            return None
        if report["older"] or report["over_ceiling"]:
            logger.info("log_purged", extra={**report})
        return report

    def _report_failure(self, error: Exception, rows: int) -> None:
        """One line on stderr, built by the formatter but never through a logger, so it is never
        offered to the handler."""
        with self._lock:
            self.failed_writes += 1
            failures = self.failed_writes
        record = logger.makeRecord(
            WRITER_LOGGER,
            logging.ERROR,
            __file__,
            0,
            "log_write_failed",
            (),
            None,
            extra={"error_type": type(error).__name__, "rows": rows, "failures": failures},
        )
        try:
            stream = self._stream or sys.stderr
            stream.write(self._formatter.format(record) + "\n")
            stream.flush()
        except Exception:  # noqa: BLE001, S110 - stderr itself is gone; nothing is left to tell
            pass


__all__ = [
    "BATCH_SIZE",
    "DEFAULT_KEEP_DAYS",
    "DEFAULT_MAX_ROWS",
    "DRAIN_SECONDS",
    "FLUSH_SECONDS",
    "PURGE_BATCH",
    "PURGE_SECONDS",
    "QUEUE_CAPACITY",
    "LogHandler",
    "LogQueue",
    "LogStore",
    "PurgeReport",
]
