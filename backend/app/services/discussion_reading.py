"""What a reader has read of a thread: which threads hold something new, and the marker that says
when the actor last read one.

``DiscussionService.mark_read`` and ``handed_over`` (``discussions``) hand their work to the
functions of the same name here, and ``list`` and ``list_page`` theirs to ``list_threads`` and
``thread_page``; each reads the service's parts through ``DiscussionHost``. A private thread the
actor may not read is ``404`` (``discussion_privacy.readable``), and one it may not list is never
listed or counted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypedDict

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..db.generated.board import DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from ..repositories.discussions import NO_REPLIES, ThreadQuery, ThreadState
from ..schemas.discussions import DiscussionScope
from .discussion_parts import DiscussionHost, is_global
from .discussion_privacy import effective, readable, silent_before, thread_reader
from .discussion_routes import route_view
from .discussion_views import DiscussionEntry, DiscussionPage, round_synthesis, serialize
from .global_roles import read_roles


class ReadMarker(TypedDict):
    """When an actor last read a thread."""

    discussion_id: str
    actor_id: str
    last_read_at: str


def unread_for(
    repos: BoardRepositories, reader: ActorContext | None, threads: Sequence[DiscussionThreadsRow]
) -> set[str]:
    """Which of the threads hold something new for the reader, in one read for all of them; a
    caller without a reader reads nothing as new."""
    if reader is None or not threads:
        return set()
    return repos.reads.unread_ids(reader.actor_id, [thread.id for thread in threads])


def mark_read(
    host: DiscussionHost, actor: ActorContext, board_id: str, *, discussion_id: str
) -> ReadMarker:
    """``DiscussionService.mark_read`` once the actor's scope is checked: the actor's marker on
    the thread moves to now."""
    host.board_service.require_row(board_id)
    now = iso_utc(host.clock())
    with host.store.writer(board_id) as repos:
        readable(repos, actor, discussion_id)
        repos.reads.mark(discussion_id, actor.actor_id, now=now)
    return {"discussion_id": discussion_id, "actor_id": actor.actor_id, "last_read_at": now}


def handed_over(
    host: DiscussionHost, actor: ActorContext, board_id: str, *, discussion_id: str
) -> None:
    """``DiscussionService.handed_over``: the marker moves only for an actor who may read
    discussions."""
    if actor.has_scope("discussions:read"):
        mark_read(host, actor, board_id, discussion_id=discussion_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscussionFilters:
    """The threads a board's list keeps; every field that is set narrows it: ``status`` one
    status, ``card_id`` the threads on one Ticket (its Discussions tab), ``scope`` those on the
    board itself (``board``) or those on a Ticket (``ticket``), ``state`` the open or the closed
    ones."""

    status: str | None = None
    card_id: str | None = None
    scope: DiscussionScope | None = None
    state: ThreadState | None = None


def _thread_query(filters: DiscussionFilters, now: str) -> ThreadQuery:
    return ThreadQuery(
        status=filters.status or None,
        card_id=filters.card_id or None,
        board_level=None if filters.scope is None else filters.scope == "board",
        state=filters.state,
        silent_before=silent_before(now),
    )


def list_threads(
    host: DiscussionHost,
    board_id: str,
    filters: DiscussionFilters,
    *,
    limit: int,
    reader: ActorContext,
) -> list[DiscussionEntry]:
    """``DiscussionService.list``: at most ``limit`` of the board's threads ``filters`` keeps, by
    most recent activity. Each row says whether it holds something new for ``reader``
    (``unread``) and whether the reader opened it (``opened_by_me``). Only the threads the reader
    may read are listed: a private one only for a signed-in person and its participants
    (``discussion_privacy``). Reading never moves a marker."""
    host.board_service.require_row(board_id)
    on_global = is_global(host, board_id)
    now = iso_utc(host.clock())
    query = _thread_query(filters, now)
    with host.store.reader(board_id) as repos:
        threads = repos.threads.newest(query, limit=limit, reader=thread_reader(reader))
        current = [effective(thread, now) for thread in threads]
        return _entries(repos, current, reader=reader, on_global=on_global)


def thread_page(
    host: DiscussionHost,
    board_id: str,
    filters: DiscussionFilters,
    *,
    limit: int,
    reader: ActorContext,
) -> DiscussionPage:
    """``DiscussionService.list_page``: the threads ``list_threads`` lists, and ``total``, every
    thread the same filters find for the same reader."""
    host.board_service.require_row(board_id)
    on_global = is_global(host, board_id)
    now = iso_utc(host.clock())
    query = _thread_query(filters, now)
    with host.store.reader(board_id) as repos:
        threads = repos.threads.newest(query, limit=limit, reader=thread_reader(reader))
        total = repos.threads.count_newest(query, reader=thread_reader(reader))
        current = [effective(thread, now) for thread in threads]
        return {
            "items": _entries(repos, current, reader=reader, on_global=on_global),
            "total": total,
        }


def _entries(
    repos: BoardRepositories,
    threads: Sequence[DiscussionThreadsRow],
    *,
    reader: ActorContext,
    on_global: bool,
) -> list[DiscussionEntry]:
    """The listed threads (as they stand now, ``effective``), with what is new for the reader,
    their replies and the newest round's verdict; on the global board also their roles and
    route."""
    unread = unread_for(repos, reader, threads)
    ids = [thread.id for thread in threads]
    replies = repos.messages.replies(ids) if threads else {}
    # Each thread's newest round, read once for the page: the verdict and the sides a
    # Ticket's Discussions tab shows without reading every thread's detail.
    rounds = repos.rounds.newest_for_threads(ids) if threads else {}
    entries: list[DiscussionEntry] = []
    for thread in threads:
        entry = serialize(
            repos,
            thread,
            reader=reader,
            unread=thread.id in unread,
            replies=replies.get(thread.id, NO_REPLIES),
        )
        entry["synthesis"] = round_synthesis(rounds.get(thread.id))
        if on_global:
            entry["roles"] = read_roles(repos, thread.id)
            entry["route"] = route_view(thread)
        entries.append(entry)
    return entries
