"""What a reader has read of a thread: which threads hold something new, and the marker that says
when the actor last read one.

``DiscussionService.mark_read`` and ``handed_over`` (``discussions``) hand their work to the
functions of the same name here, which read the service's parts through ``DiscussionHost``. A
private thread the actor may not read is ``404`` (``discussion_privacy.readable``).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from ..core.context import ActorContext
from ..db.generated.board import DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from .discussion_parts import DiscussionHost
from .discussion_privacy import readable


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
    now = host.clock()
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
