"""What waits for an actor in the discussions: the ``notices`` a worker's next tool answer carries.

The server never pushes anything to a client (the MCP revision in use has no server stream), so
when something waits for an actor, the answer to its next tool call says so. A thread waits for the
actor for one reason (``reason_of``), the first that holds:

- ``run_failed``: a run the actor started in the thread failed after its marker (or it has none),
  whatever else is new there: a participant that could not answer leaves an entry, which is news
  too, and the failure is what the actor has to hear;
- ``private_thread``: a private thread the actor takes part in and did not open, in which someone
  else wrote after the actor's read marker, whatever its state, whether or not the actor wrote in
  it; or one the actor never read, which is how a thread just opened with the actor reaches it,
  while it is not closed, cancelled, approved or vetoed, as an open question. Its opener gets the
  reasons below, as in any thread;
- ``comment_after_close``: the actor is involved (opened the thread or wrote in it), someone else
  wrote after the actor's read marker (or the actor has none), and the newest such message came
  after the thread was closed;
- ``answer``: the same, with the newest such message written while the thread was open;
- ``routed_question``: an open question (below) in the global threads whose route names a board
  the key worked with within the window (``discussion_route_access``);
- ``open_question``: a discussion on the board (no Ticket) that is not closed, cancelled, approved
  or vetoed, the actor is not involved in and has no marker for. A global thread routed to boards
  that still exist is an open question only for the keys of ``routed_question``; a person, and
  every key while the thread has no valid route, gets it as before.

Each thread is read as it stands now (``discussion_privacy.effective``): a private thread whose
days of silence ran out is closed, so it is no open question any more. A private thread is among
the notices only of those who may read it (the statement filters by ``thread_reader``), and it is
``private_thread`` only for its participants, whatever a route says: a signed-in person who takes
no part reads it but is not signalled until they write in it.

A thread leaves the notices once the actor reads it (``read_discussion`` moves the marker); an
open question also once it is closed. Notices name a thread by its id, its board and its title cut
to ``TITLE_CHARS``, never with a message's text; at most ``NOTICE_THREADS`` of them, newest
activity first, with ``more`` counting the rest. The rows come from one statement per board
(``repos.reads.notices``); the reasons, the order and the cap are pure functions of them.

The global board (the threads that belong to no project) is read beside the board a call names,
once (``read_notices``), and on its own for a call that names none (``read_global_notices``), so a
global thread reaches a key whatever board it works on. Its database that cannot be read now is
left out, as ``each_board`` leaves out a board, so it never takes the named board's notices along.
The global board's id, the boards a route still means and those the key worked with come from one
reader of the registry (``BoardWorkService.reach``), which the caller passes in. Every board is read
with the same reach; only a global thread has a route (``discussion_routes.ensure_global``), so it
narrows nothing elsewhere.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Final, TypedDict

from ..core.context import ActorContext
from ..core.errors import NotFound, ServiceUnavailable
from ..core.identifiers import canonical_board_id
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.discussions import NoticeThread, RouteReach
from ..repositories.registry import RegistryUnitOfWork
from .board_work import BoardReach
from .discussion_inbox import each_board
from .discussion_privacy import PRIVATE, effective, thread_reader
from .discussion_route_access import ROUTED_QUESTION, route_reach

OPEN_QUESTION_ENDS: Final = frozenset({"closed", "cancelled", "approved", "vetoed"})
"""The statuses in which a thread is no open question any more, nor news for one who never read
it."""
PRIVATE_THREAD: Final = "private_thread"
"""The reason of a private thread the actor takes part in and did not open, with something new."""
NOTICE_THREADS: Final = 5
TITLE_CHARS: Final = 80
# What one board may contribute to the count; a guard, not a page size.
BOARD_NOTICE_LIMIT: Final = 1000
NEXT_STEP: Final = (
    "Read each thread with read_discussion (board_id, discussion_id); reading it takes it out "
    "of notices."
)


class NoticeEntry(TypedDict):
    discussion_id: str
    board_id: str
    title: str
    reason: str


class Notices(TypedDict):
    count: int
    threads: list[NoticeEntry]
    more: int
    next_step: str


def reason_of(entry: NoticeThread) -> str | None:
    """Why the thread waits for the actor, or ``None`` when it does not."""
    if entry.run_failed:
        return "run_failed"
    private = entry.thread.visibility == PRIVATE
    still_open = entry.thread.status not in OPEN_QUESTION_ENDS
    if (
        private
        and entry.participant
        and not entry.opened
        and entry.news
        and (entry.marked or still_open)
    ):
        return PRIVATE_THREAD
    if entry.involved and entry.news:
        return "comment_after_close" if entry.news_after_closed else "answer"
    if (
        entry.thread.card_id is None
        and still_open
        and not entry.involved
        and not entry.marked
    ):
        if private:
            return PRIVATE_THREAD if entry.participant else None
        if entry.routed_here:
            return ROUTED_QUESTION
        return None if entry.route_valid else "open_question"
    return None


def short_title(title: str) -> str:
    """The title as notices give it: at most ``TITLE_CHARS`` characters."""
    return title[:TITLE_CHARS]


def collect(found: Iterable[tuple[str, Sequence[NoticeThread]]]) -> Notices | None:
    """The notices of the threads each board found, newest activity first over every board;
    ``None`` when nothing waits."""
    waiting = [
        (entry.thread.last_activity_at, board_id, entry, reason)
        for board_id, entries in found
        for entry in entries
        if (reason := reason_of(entry)) is not None
    ]
    if not waiting:
        return None
    waiting.sort(key=lambda item: (item[1], item[2].thread.id))
    waiting.sort(key=lambda item: item[0], reverse=True)
    threads: list[NoticeEntry] = [
        {
            "discussion_id": entry.thread.id,
            "board_id": board_id,
            "title": short_title(entry.thread.title),
            "reason": reason,
        }
        for _, board_id, entry, reason in waiting[:NOTICE_THREADS]
    ]
    return {
        "count": len(waiting),
        "threads": threads,
        "more": max(0, len(waiting) - NOTICE_THREADS),
        "next_step": NEXT_STEP,
    }


def global_board_id(registry: RegistryUnitOfWork) -> str | None:
    """The id of the global board; ``None`` before a start made it."""
    with registry.reader() as repos:
        row = repos.boards.get_global()
    return None if row is None else row.id


def _readable(
    store: BoardUnitOfWork, board_id: str, read: Callable[[BoardRepositories], list[NoticeThread]]
) -> list[tuple[str, Sequence[NoticeThread]]]:
    """``read`` on one board, or nothing when its database cannot be read now."""
    try:
        with store.reader(board_id) as repos:
            return [(board_id, read(repos))]
    except (NotFound, ServiceUnavailable):
        return []


def _reading(
    actor: ActorContext, reach: RouteReach, now: str
) -> Callable[[BoardRepositories], list[NoticeThread]]:
    def board_notices(repos: BoardRepositories) -> list[NoticeThread]:
        reader = thread_reader(actor)
        found = repos.reads.notices(reader, limit=BOARD_NOTICE_LIMIT, reach=reach)
        return [entry.__replace__(thread=effective(entry.thread, now)) for entry in found]

    return board_notices


def read_notices(
    registry: RegistryUnitOfWork,
    store: BoardUnitOfWork,
    actor: ActorContext,
    board_id: str | None,
    reach: BoardReach,
    *,
    now: str,
) -> Notices | None:
    """What waits for ``actor`` on one board and on the global board (read once, also when it is
    the board named), or without ``board_id`` on every board that is not archived, read the way
    the inbox reads them (``each_board``); ``reach`` names the global board and narrows a routed
    global thread's open question (``discussion_route_access``)."""
    board_notices = _reading(actor, route_reach(actor, reach), now)
    if board_id is not None:
        canonical = canonical_board_id(board_id)
        with store.reader(canonical) as repos:
            found: list[tuple[str, Sequence[NoticeThread]]] = [(canonical, board_notices(repos))]
        global_id = reach.global_id
        if global_id is not None and global_id != canonical:
            found.extend(_readable(store, global_id, board_notices))
        return collect(found)
    every = each_board(registry, store, board_notices)
    return collect((board.id, entries) for board, entries in every)


def read_global_notices(
    store: BoardUnitOfWork, actor: ActorContext, reach: BoardReach, *, now: str
) -> Notices | None:
    """What waits for ``actor`` on the global board alone (``reach.global_id``); ``None`` also
    before it exists."""
    if reach.global_id is None:
        return None
    reading = _reading(actor, route_reach(actor, reach), now)
    return collect(_readable(store, reach.global_id, reading))


__all__ = [
    "NEXT_STEP",
    "NOTICE_THREADS",
    "OPEN_QUESTION_ENDS",
    "PRIVATE_THREAD",
    "TITLE_CHARS",
    "NoticeEntry",
    "Notices",
    "collect",
    "global_board_id",
    "read_global_notices",
    "read_notices",
    "reason_of",
    "short_title",
]
