"""What a reader has read of a thread: which threads hold something new, and the marker that says
when the actor last read one.

``DiscussionService.mark_read`` and ``handed_over`` (``discussions``) hand their work to the
functions of the same name here, and ``list`` and ``list_page`` theirs to ``list_threads``; each
reads the service's parts through ``DiscussionHost``. A private thread the actor may not read is
``404`` (``discussion_privacy.readable``), and one it may not list is never listed or counted.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..db.generated.board import DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from ..repositories.discussions import NO_REPLIES, ThreadState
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
    host: DiscussionHost, actor: ActorContext, board_id: str, discussion_id: str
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
    host: DiscussionHost, actor: ActorContext, board_id: str, discussion_id: str
) -> None:
    """``DiscussionService.handed_over``: the marker moves only for an actor who may read
    discussions."""
    if actor.has_scope("discussions:read"):
        mark_read(host, actor, board_id, discussion_id)


def list_threads(
    host: DiscussionHost,
    board_id: str,
    *,
    status: str | None,
    card_id: str | None,
    limit: int,
    scope: DiscussionScope | None,
    state: ThreadState | None,
    reader: ActorContext,
    counted: bool,
) -> DiscussionPage:
    """``DiscussionService.list`` and ``list_page``: the board's threads by most recent activity,
    optionally in one status or on one Ticket (its Discussions tab); ``scope`` keeps those on the
    board itself (``board``) or those on a Ticket (``ticket``), ``state`` the open or the closed
    ones. Each row says whether it holds something new for ``reader`` (``unread``) and whether the
    reader opened it (``opened_by_me``). Only the threads the reader may read are listed: a private
    one only for a signed-in person and its participants (``discussion_privacy``). Reading never
    moves a marker. ``total`` counts, when ``counted``, every thread the same filters find for
    the same reader, else the threads listed."""
    host.board_service.require_row(board_id)
    on_global = is_global(host, board_id)
    now = iso_utc(host.clock())
    board_level = None if scope is None else scope == "board"
    with host.store.reader(board_id) as repos:
        threads = repos.threads.newest(
            status=status or None,
            card_id=card_id or None,
            limit=limit,
            board_level=board_level,
            state=state,
            reader=thread_reader(reader),
            silent_before=silent_before(now),
        )
        total = len(threads)
        if counted:
            total = repos.threads.count_newest(
                status=status or None,
                card_id=card_id or None,
                board_level=board_level,
                state=state,
                reader=thread_reader(reader),
                silent_before=silent_before(now),
            )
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
                effective(thread, now),
                reader=reader,
                unread=thread.id in unread,
                replies=replies.get(thread.id, NO_REPLIES),
            )
            entry["synthesis"] = round_synthesis(rounds.get(thread.id))
            if on_global:
                entry["roles"] = read_roles(repos, thread.id)
                entry["route"] = route_view(thread)
            entries.append(entry)
        return {"items": entries, "total": total}
