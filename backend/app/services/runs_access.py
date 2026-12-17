"""Whether an actor may write in a run's thread: as a run action is admitted, and as a run's
next round asks again for the one who stands behind it."""

from __future__ import annotations

from ..core.context import ActorContext
from ..core.errors import Forbidden, NotFound
from ..db.generated.board import DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from .board_work import BoardReach
from .discussion_privacy import NOT_FOUND, ensure_may_write


def admit(
    repos: BoardRepositories,
    actor: ActorContext,
    discussion_id: str,
    reach: BoardReach | None,
) -> DiscussionThreadsRow:
    """The thread, when the actor may write in it as it stands in ``repos``: a thread that
    does not exist and a private one the actor may not read are the same ``404``, and a key
    outside a routed global thread's route is ``403 routed_elsewhere``. Every run action calls
    it first inside the transaction that writes, so the thread, its route and its participants
    are the ones the write is made against and no change of them falls between the check and
    the write. ``reach`` was read from the registry just before, as for every other write in
    a thread."""
    thread = repos.threads.get(discussion_id)
    if thread is None:
        raise NotFound(NOT_FOUND)
    ensure_may_write(repos, actor, thread, reach)
    return thread


def thread_write_ended(
    repos: BoardRepositories,
    actor: ActorContext,
    discussion_id: str,
    reach: BoardReach | None,
) -> str | None:
    """``thread`` when the thread's own rule no longer lets the actor write in it, else ``None``;
    a thread that is gone raises."""
    thread = repos.threads.get(discussion_id)
    if thread is None:
        raise NotFound(NOT_FOUND)
    try:
        ensure_may_write(repos, actor, thread, reach)
    except (NotFound, Forbidden):
        return "thread"
    return None
