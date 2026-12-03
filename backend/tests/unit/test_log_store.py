"""The log's handler and writer, on the fakes and without the thread: the handler only queues and
never raises, a full queue drops new rows and the next write counts them, a write stores a batch,
and a write that fails is counted and said on stderr, never through the stored path."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Generator
from contextlib import contextmanager

from app.core.logging import ROOT_LOGGER
from app.core.request_log import request_line
from app.repositories.log_entries import NewLogEntry
from app.services import log_store
from app.services.log_rows import DROPPED_EVENT, HEALTH_PATH, WRITER_LOGGER
from app.services.log_store import LogHandler, LogQueue, LogStore
from tests.unit.fakes.registry import (
    FakeRegistryRepositories,
    FakeRegistryUnitOfWork,
    RegistryState,
)


class FailingStore(FakeRegistryUnitOfWork):
    """The registry's unit of work, whose writer fails while ``failing`` is set."""

    def __init__(self, state: RegistryState) -> None:
        super().__init__(state)
        self.failing = True

    @contextmanager
    def writer(self) -> Generator[FakeRegistryRepositories]:
        if self.failing:
            raise OSError("database is locked")
        with super().writer() as repos:
            yield repos


class Clock:
    """A monotonic clock that moves a second every time it is read."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


def record(
    message: str = "backup_created",
    *,
    name: str = "tralala.tests",
    level: int = logging.INFO,
    extra: dict[str, object] | None = None,
    args: tuple[object, ...] = (),
) -> logging.LogRecord:
    return logging.getLogger(name).makeRecord(
        name, level, __file__, 1, message, args, None, extra=extra
    )


def entry(event: str) -> NewLogEntry:
    return NewLogEntry(
        ts="2026-12-03T10:00:00.000Z", level="INFO", outcome="ok", event=event, logger="tralala"
    )


def stored_events(state: RegistryState) -> list[str]:
    return [row.event for row in state.log_entries.values()]


# --- the handler ---------------------------------------------------------------------------------


def test_the_handler_queues_a_row_for_a_record() -> None:
    queue = LogQueue()
    LogHandler(queue).emit(record(extra={"board_id": "b-1"}))
    [queued] = queue.take(10)
    assert (queued.event, queued.logger, queued.extra_json) == (
        "backup_created",
        "tralala.tests",
        '{"board_id":"b-1"}',
    )


def test_the_writer_logs_under_the_logger_the_handler_leaves_out() -> None:
    assert log_store.logger.name == WRITER_LOGGER


def test_the_handler_leaves_out_the_writers_own_lines() -> None:
    queue = LogQueue()
    handler = LogHandler(queue)
    handler.emit(record("log_write_failed", name=WRITER_LOGGER, level=logging.ERROR))
    on_the_writer = record("registry_busy")
    handler.writer_thread = on_the_writer.thread
    handler.emit(on_the_writer)
    assert len(queue) == 0


def test_the_handler_leaves_out_a_successful_health_check() -> None:
    queue = LogQueue()
    line = request_line(
        method="GET", path=HEALTH_PATH, status=200, duration_ms=1.0, actor_id=None, replayed=False
    )
    LogHandler(queue).emit(record("http_request", extra=line))
    assert len(queue) == 0


def test_the_handler_never_raises_and_counts_a_record_it_cannot_read() -> None:
    queue = LogQueue()
    LogHandler(queue).emit(record("agent %s has %s", args=("one",)))
    assert len(queue) == 0
    assert queue.take_lost() == {"unreadable": 1}


def test_attach_puts_the_handler_on_the_root_logger_once_and_detach_takes_it_off() -> None:
    log = LogStore(FakeRegistryUnitOfWork(RegistryState()))
    root = logging.getLogger(ROOT_LOGGER)
    try:
        log.attach()
        log.attach()
        assert root.handlers.count(log.handler) == 1
    finally:
        log.detach()
    assert log.handler not in root.handlers


# --- the queue -----------------------------------------------------------------------------------


def test_a_full_queue_drops_new_rows_and_counts_them() -> None:
    queue = LogQueue(capacity=2)
    assert [queue.offer(entry(name)) for name in ("a", "b", "c", "d")] == [
        True,
        True,
        False,
        False,
    ]
    assert [row.event for row in queue.take(10)] == ["a", "b"]
    assert queue.take_lost() == {"queue_full": 2}
    assert queue.take_lost() == {}


def test_a_full_batch_wakes_the_writer() -> None:
    queue = LogQueue(batch_size=2)
    queue.offer(entry("a"))
    assert not queue.ready.is_set()
    queue.offer(entry("b"))
    assert queue.ready.is_set()


# --- the writer ----------------------------------------------------------------------------------


def test_a_flush_stores_one_batch_in_order() -> None:
    state = RegistryState()
    log = LogStore(FakeRegistryUnitOfWork(state), queue=LogQueue())
    for name in ("a", "b", "c"):
        log.queue.offer(entry(name))
    assert log.flush(limit=2) == 2
    assert stored_events(state) == ["a", "b"]
    assert log.flush(limit=2) == 1
    assert stored_events(state) == ["a", "b", "c"]
    assert log.flush() == 0


def test_the_rows_a_full_queue_dropped_are_written_as_one_row() -> None:
    state = RegistryState()
    log = LogStore(FakeRegistryUnitOfWork(state), queue=LogQueue(capacity=1))
    for name in ("a", "b", "c"):
        log.queue.offer(entry(name))
    assert log.flush() == 2
    assert stored_events(state) == ["a", DROPPED_EVENT]
    dropped = state.log_entries[2]
    assert json.loads(dropped.extra_json or "") == {"queue_full": 2, "rows": 2}
    assert log.flush() == 0


def test_a_failed_write_is_counted_said_on_stderr_and_never_logged() -> None:
    state = RegistryState()
    store = FailingStore(state)
    stream = io.StringIO()
    log = LogStore(store, queue=LogQueue(), stream=stream)
    log.queue.offer(entry("a"))
    log.queue.offer(entry("b"))
    log.attach()
    try:
        assert log.flush() == 0
        assert len(log.queue) == 0
    finally:
        log.detach()
    assert log.failed_writes == 1
    line = json.loads(stream.getvalue())
    assert {key: line[key] for key in ("level", "event", "logger", "error_type", "rows")} == {
        "level": "ERROR",
        "event": "log_write_failed",
        "logger": WRITER_LOGGER,
        "error_type": "OSError",
        "rows": 2,
    }
    assert state.log_entries == {}


def test_the_rows_a_failed_write_lost_are_counted_when_the_writer_is_back() -> None:
    state = RegistryState()
    store = FailingStore(state)
    log = LogStore(store, queue=LogQueue(capacity=1), stream=io.StringIO())
    log.queue.offer(entry("a"))
    log.queue.offer(entry("b"))
    assert log.flush() == 0
    store.failing = False
    log.queue.offer(entry("c"))
    assert log.flush() == 2
    assert stored_events(state) == ["c", DROPPED_EVENT]
    counts = json.loads(state.log_entries[2].extra_json or "")
    assert counts == {"queue_full": 1, "write_failed": 1, "rows": 2}


def test_drain_stores_the_whole_queue_and_stops_when_it_is_empty() -> None:
    state = RegistryState()
    log = LogStore(FakeRegistryUnitOfWork(state), queue=LogQueue())
    for index in range(5):
        log.queue.offer(entry(f"e{index}"))
    clock = Clock()
    assert log.drain(100.0, clock=clock) == 5
    assert len(stored_events(state)) == 5
    assert clock.now < 10.0


def test_drain_stops_at_its_deadline() -> None:
    state = RegistryState()
    log = LogStore(FakeRegistryUnitOfWork(state), queue=LogQueue(batch_size=1))
    for index in range(5):
        log.queue.offer(entry(f"e{index}"))
    # The clock reads 1 and 2 before the deadline and 3 after it.
    assert log.drain(2.5, clock=Clock()) == 2
    assert len(log.queue) == 3


def test_drain_stops_when_a_write_fails() -> None:
    log = LogStore(FailingStore(RegistryState()), queue=LogQueue(), stream=io.StringIO())
    log.queue.offer(entry("a"))
    assert log.drain(100.0, clock=Clock()) == 0
    assert log.failed_writes == 1
