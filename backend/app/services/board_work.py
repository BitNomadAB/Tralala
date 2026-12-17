"""Which key has worked with which board, remembered in the registry (``board_work``).

Every tool call of a key that names a board records the time for that key's actor and board
(``record``), at most once a minute per pair and never for the global board, which holds no
project. A key counts as working with a board for ``window_days`` after its last call there
(``workers``, ``recent``); the organisation's roles read it to say who works where, and a global
thread routed to project boards reaches the keys that work with one of them (``reach``), and a
person sees which keys those are (``route_keys``).

The minute is kept in memory, per process (AGENTS.md rule 8), behind a lock because requests run
in parallel. The clock is passed in, so the minute and the window are decided in a unit test
without a database or a wait.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Lock
from typing import Final, TypedDict

from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import NotFound
from ..core.identifiers import canonical_board_id
from ..db.generated.registry import BoardWorkRow
from ..repositories.registry import RegistryUnitOfWork

WRITE_INTERVAL: Final = timedelta(minutes=1)
"""The least time between two writes for the same key and board."""

DEFAULT_WINDOW_DAYS: Final = 14


class BoardWorker(TypedDict):
    """A key that has worked with a board: its actor, the actor's name and its last call there."""

    actor_id: str
    name: str
    worked_at: str


class ActiveKey(TypedDict):
    """An enabled worker key active on a board within the window: safe for read_board."""

    id: str
    name: str
    last_active_at: str


class RouteKey(TypedDict):
    """A key a global thread's route reaches: its actor, the actor's name and the names of the
    routed boards it worked with within the window, in the route's order."""

    actor_id: str
    name: str
    boards: list[str]


@dataclass(frozen=True, slots=True, kw_only=True)
class BoardReach:
    """The boards as a global thread's route reads them for one actor, from one reader of the
    registry: the global board's id (``None`` before a start made it), the project boards a route
    still means (``live``: each id with its name now; a board that is archived or deleted is not
    there) and those of them the actor worked with within the window (``worked``; empty when no
    actor was named)."""

    global_id: str | None
    live: Mapping[str, str]
    worked: frozenset[str]


class BoardWorkService:
    """Records and answers which key has worked with which board."""

    def __init__(
        self,
        store: RegistryUnitOfWork,
        *,
        window_days: int = DEFAULT_WINDOW_DAYS,
        clock: Clock = utc_moment,
    ) -> None:
        self.store = store
        self.window_days = window_days
        self._clock = clock
        self._written: dict[tuple[str, str], datetime] = {}
        self._lock = Lock()

    def _claim(self, key: tuple[str, str], now: datetime) -> bool:
        """Whether this call may write the pair: none did within the last minute. A claim taken
        is the pair's minute, so a parallel call for the same pair does not write too."""
        with self._lock:
            last = self._written.get(key)
            if last is not None and now - last < WRITE_INTERVAL:
                return False
            self._written[key] = now
            return True

    def _release(self, key: tuple[str, str], now: datetime) -> None:
        """A write that failed gives its minute back, so the next call tries again."""
        with self._lock:
            if self._written.get(key) == now:
                del self._written[key]

    def record(self, *, actor_id: str, board_id: str) -> bool:
        """The key's actor worked with the board now; whether a row was written. Nothing is
        written within a minute of the pair's last write, for the global board or for a board
        the registry does not know. A failure to write raises, and the next call tries again."""
        try:
            board_id = canonical_board_id(board_id)
        except NotFound:
            return False
        key = (actor_id, board_id)
        now = self._clock()
        if not self._claim(key, now):
            return False
        try:
            with self.store.writer() as repos:
                board = repos.boards.get(board_id)
                if board is None or board.is_global == 1:
                    return False
                repos.board_work.record(
                    BoardWorkRow(actor_id=actor_id, board_id=board_id, worked_at=iso_utc(now))
                )
        except Exception:
            self._release(key, now)
            raise
        return True

    def _since(self, days: int | None) -> str:
        window = self.window_days if days is None else days
        return iso_utc(self._clock() - timedelta(days=max(0, window)))

    def workers(self, board_id: str, *, days: int | None = None) -> list[BoardWorker]:
        """The keys that worked with the board within ``days`` (the window when None), newest
        first; a key whose actor is disabled no longer counts."""
        since = self._since(days)
        with self.store.reader() as repos:
            rows = repos.board_work.on_board(board_id, since=since)
            actors = repos.actors.many([row.actor_id for row in rows])
        return [
            {"actor_id": row.actor_id, "name": actor.name, "worked_at": row.worked_at}
            for row in rows
            if (actor := actors.get(row.actor_id)) is not None and actor.disabled_at is None
        ]

    def active_keys(
        self,
        board_id: str,
        *,
        readable_board_ids: Collection[str] | None = None,
        days: int | None = None,
    ) -> list[ActiveKey]:
        """The enabled worker keys active on ``board_id`` within ``days`` (the window when None),
        newest activity first. For the global board, only keys that worked on a board in
        ``readable_board_ids`` are returned (deduplicated by newest activity), never keys from
        boards the caller may not read and never disabled keys or user accounts."""
        since = self._since(days)
        with self.store.reader() as repos:
            board = repos.boards.get(board_id)
            if board is None:
                return []
            if board.is_global == 1:
                if not readable_board_ids:
                    return []
                rows = repos.board_work.on_boards(list(readable_board_ids), since=since)
            else:
                rows = repos.board_work.on_board(board_id, since=since)
            actors = repos.actors.many({row.actor_id for row in rows})
        latest: dict[str, tuple[str, str]] = {}
        for row in rows:
            actor = actors.get(row.actor_id)
            if actor is None or actor.disabled_at is not None or actor.type != "agent":
                continue
            previous = latest.get(row.actor_id)
            if previous is None or row.worked_at > previous[1]:
                latest[row.actor_id] = (actor.name, row.worked_at)
        ranked = sorted(
            latest.items(),
            key=lambda item: (-ord(item[1][1][0]) if item[1][1] else 0, item[1][0].casefold()),
        )
        ranked.sort(key=lambda item: item[1][1], reverse=True)
        return [
            {"id": actor_id, "name": name, "last_active_at": last_active_at}
            for actor_id, (name, last_active_at) in ranked
        ]

    def reach(self, actor_id: str | None) -> BoardReach:
        """The global board, the project boards that are not archived and, for ``actor_id``, the
        ones of them it worked with within the window, read in one reader of the registry."""
        since = self._since(None)
        with self.store.reader() as repos:
            boards = repos.boards.all()
            rows = [] if actor_id is None else repos.board_work.of_actor(actor_id, since=since)
        global_id = next((board.id for board in boards if board.is_global == 1), None)
        live = {
            board.id: board.name
            for board in boards
            if board.is_global != 1 and board.status != "archived"
        }
        worked = frozenset(row.board_id for row in rows if row.board_id in live)
        return BoardReach(global_id=global_id, live=live, worked=worked)

    def route_keys(self, boards: Mapping[str, str], *, days: int | None = None) -> list[RouteKey]:
        """The keys that worked with any of ``boards`` (each id with its name, in the route's
        order) within ``days`` (the window when None), the one that worked most recently first,
        each with the names of those boards it worked with in the route's order; a key whose actor
        is disabled no longer counts. No board, no key."""
        if not boards:
            return []
        since = self._since(days)
        with self.store.reader() as repos:
            rows = repos.board_work.on_boards(list(boards), since=since)
            actors = repos.actors.many({row.actor_id for row in rows})
        worked: dict[str, set[str]] = {}
        for row in rows:
            actor = actors.get(row.actor_id)
            if actor is None or actor.disabled_at is not None:
                continue
            worked.setdefault(row.actor_id, set()).add(row.board_id)
        return [
            {
                "actor_id": actor_id,
                "name": actors[actor_id].name,
                "boards": [name for board_id, name in boards.items() if board_id in ids],
            }
            for actor_id, ids in worked.items()
        ]

    def recent(self, *, days: int | None = None) -> dict[str, list[BoardWorker]]:
        """``workers`` for every board at once, by board id; a board nobody worked with within
        the window is absent."""
        since = self._since(days)
        with self.store.reader() as repos:
            rows = repos.board_work.everywhere(since=since)
            actors = repos.actors.many({row.actor_id for row in rows})
        found: dict[str, list[BoardWorker]] = {}
        for row in rows:
            actor = actors.get(row.actor_id)
            if actor is None or actor.disabled_at is not None:
                continue
            found.setdefault(row.board_id, []).append(
                {"actor_id": row.actor_id, "name": actor.name, "worked_at": row.worked_at}
            )
        return found
