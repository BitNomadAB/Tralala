"""Private threads: what kind of actor takes part, and when a silent one counts as closed.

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

from datetime import timedelta
from typing import Final, Literal

from ..core.context import ActorContext
from ..core.dates import iso_utc, parse_moment
from ..db.generated.board import DiscussionThreadsRow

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


def kind_of(actor: ActorContext) -> ParticipantKind:
    """The participant kind of the actor that calls: a key for anything that came through a key,
    a person for a signed-in session, and a local agent for an internal actor (a role's round)."""
    if actor.credential_id is not None:
        return "key"
    if actor.is_user:
        return "person"
    return "agent"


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
    "OPEN",
    "PARTICIPANT_KINDS",
    "PRIVATE",
    "SILENCE",
    "ParticipantKind",
    "closed_by_silence",
    "effective",
    "is_private",
    "kind_of",
    "signed_in_person",
    "silent_close",
]
