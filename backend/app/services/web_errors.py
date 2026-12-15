"""An error a page of the web caught, stored in the installation's own log as a row from the web.

The web's root error handler (``frontend/src/app/errorReporting.ts``) tells its own server about an
error that crashed a page, and nobody else: nothing here ever sends anything out of the
installation. The row goes on the log's bounded queue (``LogStore.queue``) and is written by the
log's writer like every other row, so a report never waits for the registry; a full queue drops it
and counts it, as it does any row.

Only a signed-in person's session may report (:func:`require_session`, the first line of
:meth:`WebErrorService.record`): a key, an administrator's own key too, and every internal actor get
``403 session_required``. A member may report; nothing is read. Each session may store
:data:`WEB_ERRORS_PER_MINUTE` rows within a minute; one more is ``429 web_errors_limited`` and no
row. The minute is kept in memory, per process (AGENTS.md rule 8), behind a lock because requests
run in parallel, and the clock is passed in, so a unit test decides the minute.

The row (:func:`web_entry`): source ``web``, outcome ``error`` and level ``ERROR``; the error's
name as ``error_type``, its message cut to a text column as ``error_message`` (which the public
export leaves out), the route's pattern as ``path`` (a UUID that reached it anyway becomes
``{id}``, and a query or a fragment is cut off), and the web's build and the component stack, a
bounded number of bounded lines, in ``extra_json``. Name and route are text a member sent, so the
public export keeps them only as an identifier and as one of the web's route patterns
(``private_log.public_row``). The stack is not ``trace_json``: React's
component stack names components and script addresses, not a file, a line and a function the trace
could hold.
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Final

from ..core.context import ActorContext
from ..core.errors import Forbidden, RateLimited
from ..repositories.log_entries import NewLogEntry
from .log_rows import SOURCE_WEB, TEXT_COLUMN_CHARS, extra_json, outcome, timestamp
from .log_store import LogQueue
from .private_log import public_path

WEB_ERRORS_PER_MINUTE: Final = 5
"""The most rows one session stores within :data:`WEB_ERRORS_WINDOW`."""
WEB_ERRORS_WINDOW: Final = timedelta(minutes=1)

WEB_ERROR_EVENT: Final = "web_error_caught"
"""The row's event: an error a page of the web caught."""
WEB_LOGGER: Final = "tralala.web"
"""The row's logger: the web, never a logger of the backend."""
STACK_LINES: Final = 20
"""At most this many lines of the component stack, the innermost (first) kept."""
STACK_LINE_CHARS: Final = 160
"""At most this many characters of one line of the component stack."""

_TRACKED_SESSIONS: Final = 10_000
"""Past this many sessions in memory, those without a row in the window are forgotten."""


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True, kw_only=True)
class WebErrorReport:
    """What the web says about an error it caught, already bounded in length by the request."""

    name: str
    message: str
    component_stack: str
    route: str
    build: str


def require_session(actor: ActorContext) -> None:
    """A signed-in person's session, never a context that came through a key (``credential_id``)
    and never an internal actor."""
    if not actor.is_user or actor.credential_id is not None or actor.session_id is None:
        raise Forbidden(
            "Only a signed-in person's session may report an error from the web",
            code="session_required",
            details={"actor_type": actor.actor_type},
        )


def route_pattern(route: str) -> str:
    """The route as a row's ``path``: without a query or a fragment, every UUID as ``{id}``, at
    most a text column long."""
    for mark in ("?", "#"):
        route = route.split(mark, 1)[0]
    return (public_path(route.strip()) or "")[:TEXT_COLUMN_CHARS]


def stack_lines(stack: str) -> list[str]:
    """The component stack's lines without their indentation, empty lines left out, at most
    :data:`STACK_LINES` of :data:`STACK_LINE_CHARS` characters each."""
    lines = [line.strip() for line in stack.splitlines()]
    return [line[:STACK_LINE_CHARS] for line in lines if line][:STACK_LINES]


def encodable(text: str) -> str:
    """``text`` with every character UTF-8 cannot hold (a lone surrogate, which a browser may send
    when it cuts a text between the two halves of a character) as ``?``, so the row can be written:
    a row that cannot be encoded would fail the whole batch it is written in."""
    return text.encode("utf-8", "replace").decode("utf-8")


def web_entry(actor: ActorContext, given: WebErrorReport, *, at: datetime) -> NewLogEntry:
    """The row for ``given``, from ``actor`` at ``at``."""
    report = WebErrorReport(
        name=encodable(given.name),
        message=encodable(given.message),
        component_stack=encodable(given.component_stack),
        route=encodable(given.route),
        build=encodable(given.build),
    )
    extra: dict[str, object] = {"build": report.build}
    lines = stack_lines(report.component_stack)
    if lines:
        extra["component_stack"] = lines
    return NewLogEntry(
        ts=timestamp(at),
        level=logging.getLevelName(logging.ERROR),
        outcome=outcome(level=logging.ERROR, status=None),
        source=SOURCE_WEB,
        event=WEB_ERROR_EVENT,
        logger=WEB_LOGGER,
        request_id=actor.request_id or None,
        path=route_pattern(report.route) or None,
        actor_id=actor.actor_id,
        error_message=report.message[:TEXT_COLUMN_CHARS] or None,
        error_type=report.name[:TEXT_COLUMN_CHARS] or None,
        extra_json=extra_json(extra),
    )


class WebErrorLimit:
    """How many rows each session stored within the window; shared by parallel requests."""

    def __init__(self, per_window: int, window: timedelta) -> None:
        self.per_window = per_window
        self.window = window
        self._stored: dict[str, deque[datetime]] = {}
        self._lock = Lock()

    def claim(self, key: str, now: datetime) -> bool:
        """Whether ``key`` may store one more row at ``now``; a claim taken counts at once, so a
        parallel request cannot pass the limit too."""
        with self._lock:
            stored = self._stored.setdefault(key, deque())
            while stored and now - stored[0] >= self.window:
                stored.popleft()
            if len(stored) >= self.per_window:
                return False
            stored.append(now)
            if len(self._stored) > _TRACKED_SESSIONS:
                self._forget(now)
            return True

    def _forget(self, now: datetime) -> None:
        for key in [k for k, v in self._stored.items() if not v or now - v[-1] >= self.window]:
            del self._stored[key]


class WebErrorService:
    """Puts an error the web caught on the log's queue, a few per session and minute."""

    def __init__(
        self,
        queue: LogQueue,
        *,
        per_minute: int = WEB_ERRORS_PER_MINUTE,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.queue = queue
        self.limit = WebErrorLimit(per_minute, WEB_ERRORS_WINDOW)
        self._clock = clock

    def record(self, actor: ActorContext, report: WebErrorReport) -> bool:
        """Queue the row for ``report``; whether the queue took it (a full queue drops it and
        counts it). ``403 session_required`` for anything but a signed-in person's session, and
        ``429 web_errors_limited``, with no row, past the session's limit."""
        require_session(actor)
        now = self._clock()
        if not self.limit.claim(actor.session_id or "", now):
            raise RateLimited(
                "Too many errors reported from the web; try again in a minute",
                code="web_errors_limited",
                details={
                    "limit": self.limit.per_window,
                    "window_seconds": int(WEB_ERRORS_WINDOW.total_seconds()),
                },
            )
        return self.queue.offer(web_entry(actor, report, at=now))


__all__ = [
    "STACK_LINES",
    "STACK_LINE_CHARS",
    "WEB_ERRORS_PER_MINUTE",
    "WEB_ERRORS_WINDOW",
    "WEB_ERROR_EVENT",
    "WEB_LOGGER",
    "WebErrorLimit",
    "WebErrorReport",
    "WebErrorService",
    "encodable",
    "require_session",
    "route_pattern",
    "stack_lines",
    "web_entry",
]
