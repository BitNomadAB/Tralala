"""Private threads: who reads one, what kind of actor takes part, and when a silent one counts as
closed.

**Who reads a thread** (``may_read``, the one rule): a thread that is not private is read by
everyone who may read discussions at all. A private thread is read by every signed-in person
(``reads_every_thread``, the one place the rule for people sits, so access per project can narrow
it there later) and, among everyone else, only by its participants (``discussion_participants``, of
any kind). Every path that shows, counts, reads or writes a thread follows it: the statements that
list threads filter by the reader (``thread_reader``, ``repositories.discussions.ThreadReader``),
and a path that names one thread asks ``readable`` or ``ensure_may_write``. A key that does not
take part gets exactly the answer the path gives for a thread that does not exist (``404
not_found``, "Discussion not found"), so nothing tells it the thread is there. For a private thread
the participants decide alone; the route of a global thread (``discussion_route_access``) narrows
only a thread that is not private (``ensure_may_write``).

A private thread is a follow-up out of a question (``discussion_private_threads``) between named
participants of three kinds (``ParticipantKind``): a local agent, a key and a person. Its opener,
the one who asked it, closes it, and so may a signed-in person; it also counts as closed once
``SILENCE`` has passed since its last activity. That is computed whenever the thread is read
(``effective``), never by a scheduled job, and nothing is written for it until the next write in
the thread: then the close is stored as it was computed (``silent_close``), by nobody, so a comment
after it is marked ``after_closed`` and leaves the thread closed. Nothing is ever deleted.

The rules are pure functions of the actor, the thread and the time, so a unit test decides them
without a database.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import timedelta
from typing import Final, Literal

from ..core.context import ActorContext
from ..core.dates import iso_utc, parse_moment
from ..core.errors import NotFound
from ..db.generated.board import DiscussionParticipantsRow, DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from ..repositories.discussions import ThreadReader
from .board_work import BoardReach
from .discussion_route_access import ensure_route_admits

NOT_FOUND: Final = "Discussion not found"
"""The answer for a thread that does not exist, and for a private thread the caller may not read."""

OPEN: Final = "open"
"""The visibility of every thread opened the usual way."""
PRIVATE: Final = "private"
"""The visibility of a follow-up between named participants."""
CLOSED: Final = "closed"

SILENCE: Final = timedelta(days=7)
"""How long a private thread may go without activity before it counts as closed. Measured from
its ``last_activity_at`` (a message, a round, a close or a reopen), computed when it is read."""

type ParticipantKind = Literal["agent", "key", "person"]
"""A participant's kind: a local agent (by its agent id), a key (by the actor id its calls carry,
as ``created_by_actor_id`` and the registry's ``board_work`` name it) or a person (a user's actor
id)."""

PARTICIPANT_KINDS: Final[tuple[ParticipantKind, ...]] = ("agent", "key", "person")

FINISHED: Final = frozenset({CLOSED, "cancelled", "approved", "vetoed"})
"""The statuses a silence changes nothing in: the thread is closed, cancelled or decided."""


def signed_in_person(actor: ActorContext) -> bool:
    """A person in a signed-in session: a user, and not a call that came through a key."""
    return actor.is_user and actor.credential_id is None


def reads_every_thread(actor: ActorContext) -> bool:
    """Whether the actor reads every private thread: a signed-in person does (a session, never a
    call that came through a key). This is the one place the rule for people sits; access per
    project narrows it here."""
    return signed_in_person(actor)


def thread_reader(actor: ActorContext) -> ThreadReader:
    """The reader the statements that list threads filter private threads by."""
    return ThreadReader(actor_id=actor.actor_id, everyone=reads_every_thread(actor))


def may_read(
    actor: ActorContext, thread: DiscussionThreadsRow, member_ids: Collection[str]
) -> bool:
    """Whether the actor may read the thread, whose participants' ids are ``member_ids``: a thread
    that is not private always, a private one as a signed-in person or as a participant."""
    return thread_reader(actor).admits(thread, member_ids)


def _admitted(repos: BoardRepositories, actor: ActorContext, thread: DiscussionThreadsRow) -> bool:
    if not is_private(thread) or reads_every_thread(actor):
        return True
    members = {row.participant_id for row in repos.participants.members(thread.id)}
    return may_read(actor, thread, members)


def readable(
    repos: BoardRepositories, actor: ActorContext, discussion_id: str
) -> DiscussionThreadsRow:
    """The thread the actor may read; one that does not exist and one the actor may not read are
    the same ``404 not_found``."""
    thread = repos.threads.get(discussion_id)
    if thread is None or not _admitted(repos, actor, thread):
        raise NotFound(NOT_FOUND)
    return thread


def ensure_may_write(
    repos: BoardRepositories,
    actor: ActorContext,
    thread: DiscussionThreadsRow,
    reach: BoardReach | None,
) -> None:
    """Whether the actor may write in the thread, the participant rule and the route rule in one
    place: in a private thread the participants decide (``404`` for anyone who may not read it,
    as for a thread that does not exist), and no route applies; in any other thread a key outside
    a routed global thread's route is ``403 routed_elsewhere`` (``reach`` ``None``: no route can
    narrow the actor there)."""
    if is_private(thread):
        if not _admitted(repos, actor, thread):
            raise NotFound(NOT_FOUND)
        return
    if reach is not None:
        ensure_route_admits(actor, thread, reach)


def silent_before(now: str) -> str:
    """The last activity at or before which a private thread counts as closed at ``now``."""
    moment = parse_moment(now)
    if moment is None:
        raise ValueError("now must be a timestamp")
    return iso_utc(moment - SILENCE)


def kind_of(actor: ActorContext) -> ParticipantKind:
    """The participant kind of the actor that calls: a key for anything that came through a key,
    a person for a signed-in session, and a local agent for an internal actor (a role's round)."""
    if actor.credential_id is not None:
        return "key"
    if actor.is_user:
        return "person"
    return "agent"


def opener_kind(
    thread: DiscussionThreadsRow, members: Sequence[DiscussionParticipantsRow] = ()
) -> ParticipantKind:
    """The kind of the one who opened the thread, in the words ``closed_by_type`` names a close
    with (``kind_of``): person, key or agent. A private thread's opener always takes part, so its
    own row among the thread's ``members`` names its kind, a local agent's (an organisation role's
    step) too. Any other thread is opened by a signed-in person or a key, as the stored actor type
    tells (revision 0027 read a close the same way): ``user`` is a person, and every key acts as an
    actor of type ``agent``. That holds for the rows written before the kind was shown."""
    for row in members:
        if row.participant_id != thread.created_by_actor_id:
            continue
        if row.participant_type == "agent":
            return "agent"
        if row.participant_type == "person":
            return "person"
        if row.participant_type == "key":
            return "key"
    return "person" if thread.created_by_type == "user" else "key"


def is_private(thread: DiscussionThreadsRow) -> bool:
    return thread.visibility == PRIVATE


def silent_close(thread: DiscussionThreadsRow, now: str) -> str | None:
    """When a private thread that is not closed counts as closed after its silence, if that
    moment has come by ``now``; ``None`` for an open thread, a closed one, one that is still
    talked in, and a timestamp that cannot be read."""
    if not is_private(thread) or thread.status in FINISHED:
        return None
    try:
        last = parse_moment(thread.last_activity_at)
        current = parse_moment(now)
    except ValueError:
        return None
    if last is None or current is None:
        return None
    moment = last + SILENCE
    return iso_utc(moment) if moment <= current else None


def effective(thread: DiscussionThreadsRow, now: str) -> DiscussionThreadsRow:
    """The thread as it stands at ``now``: a private thread whose silence ran out reads as
    ``closed`` at that moment, by nobody; every other thread as it is stored."""
    moment = silent_close(thread, now)
    if moment is None:
        return thread
    return thread.__replace__(
        status=CLOSED, closed_at=moment, closed_by_actor_id=None, closed_by_type=None
    )


def closed_by_silence(thread: DiscussionThreadsRow) -> bool:
    """Whether a closed private thread was closed by its silence: closed by nobody."""
    return is_private(thread) and thread.status == CLOSED and thread.closed_by_actor_id is None


__all__ = [
    "CLOSED",
    "FINISHED",
    "NOT_FOUND",
    "OPEN",
    "PARTICIPANT_KINDS",
    "PRIVATE",
    "SILENCE",
    "ParticipantKind",
    "closed_by_silence",
    "effective",
    "ensure_may_write",
    "is_private",
    "kind_of",
    "may_read",
    "opener_kind",
    "readable",
    "reads_every_thread",
    "signed_in_person",
    "silent_before",
    "silent_close",
    "thread_reader",
]
