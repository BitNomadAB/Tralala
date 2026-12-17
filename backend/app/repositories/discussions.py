"""Discussions on a Ticket or on the board: threads, messages, read markers, participants, votes,
runs, rounds and outcomes, as ``DiscussionService``, ``RunService`` and the round engine use
them."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, TypedDict

from ..db.generated.board import (
    CardsRow,
    DiscussionMessagesRow,
    DiscussionOutcomesRow,
    DiscussionParticipantsRow,
    DiscussionReadsRow,
    DiscussionRoundsRow,
    DiscussionRunsRow,
    DiscussionThreadsRow,
    DiscussionVotesRow,
    LoopsRow,
)

# A thread is closed when its status is ``closed``; every other status is open.
ThreadState = Literal["open", "closed"]

# Why a thread was found for a Ticket or a text, the first that holds in this order: a message in it
# points at the Ticket, the thread is on the Ticket, or its title, its question or a message holds
# the text.
type MentionReason = Literal["refers_to_ticket", "on_ticket", "mentions_text"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ThreadReader:
    """Who reads, as every statement that shows a thread filters private threads by it: the
    reader's actor id and whether it reads every private thread (``everyone``, decided in one
    place: ``services/discussion_privacy.reads_every_thread``). A thread that is not private is
    read by everyone; a private one only by ``everyone`` and by its participants, of any kind."""

    actor_id: str
    everyone: bool

    def admits(self, thread: DiscussionThreadsRow, member_ids: Collection[str]) -> bool:
        """Whether the reader reads ``thread``, whose participants' ids are ``member_ids``."""
        return thread.visibility != "private" or self.everyone or self.actor_id in member_ids


@dataclass(frozen=True, slots=True, kw_only=True)
class MentioningThread:
    """A thread found for a Ticket or a text, with the Ticket it is on (``None`` for a thread on
    the board) and why it was found."""

    thread: DiscussionThreadsRow
    card: CardsRow | None
    reason: MentionReason


@dataclass(frozen=True, slots=True, kw_only=True)
class Replies:
    """What anyone but a thread's opener wrote in it: how many messages that are not deleted
    (``count``; a participating agent's answer counts too) and the author of the newest of them
    (``last_by_name``, ``last_by_type``; both ``None`` while there is none)."""

    count: int
    last_by_name: str | None
    last_by_type: str | None


NO_REPLIES = Replies(count=0, last_by_name=None, last_by_type=None)


@dataclass(frozen=True, slots=True, kw_only=True)
class InboxThread:
    """A thread as the inbox reads it, with its rows side by side: the Ticket and its Loop (both
    ``None`` unless the Ticket and its Loop exist), the newest round over all its runs (whose
    synthesis is current), the newest outcome (who decided), how many local agents take part and
    what anyone
    but the opener wrote (``replies``)."""

    thread: DiscussionThreadsRow
    card: CardsRow | None
    loop: LoopsRow | None
    latest_round: DiscussionRoundsRow | None
    outcome: DiscussionOutcomesRow | None
    participant_count: int
    replies: Replies


@dataclass(frozen=True, slots=True, kw_only=True)
class NoticeThread:
    """A thread that may wait for an actor, with the facts that say why.

    ``involved``: the actor opened the thread or wrote a message in it. ``marked``: the actor has
    a read marker for it. ``news``: someone else wrote a message, not deleted, after the message
    the marker names (or there is no marker); ``news_after_closed``: the newest such message came
    after the close. ``run_failed``: a run the actor started failed after the marker's time (or
    there is no marker). ``route_valid``: the thread's route names a board of ``RouteReach.live``;
    ``routed_here``: it names one of ``RouteReach.worked``. Both are false for a thread without a
    route and for a reach that narrows nothing (``UNROUTED``). ``participant``: the actor takes
    part in the thread (``discussion_participants``), which decides a private thread instead of a
    route. ``opened``: the actor opened the thread (a part of ``involved``)."""

    thread: DiscussionThreadsRow
    involved: bool
    marked: bool
    news: bool
    news_after_closed: bool
    run_failed: bool
    route_valid: bool = False
    routed_here: bool = False
    participant: bool = False
    opened: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class RouteReach:
    """What a global thread's route means for the actor reading the notices: ``live`` the project
    boards a route still means (in the registry, not archived), ``worked`` those of them the actor
    worked with within the window. A route that names no board of ``live`` is no route."""

    live: frozenset[str]
    worked: frozenset[str]


UNROUTED = RouteReach(live=frozenset(), worked=frozenset())
"""The reach of an actor no route narrows (a signed-in person): every route reads as none."""


class NamedVote(TypedDict):
    """A vote with the display name of the participant who cast it."""

    participant_id: str
    display_name: str | None
    position: str
    justification: str
    round_number: int
    created_at: str


class DiscussionThreadRepository(Protocol):
    """The threads of a board. Every read that lists threads keeps those the ``reader`` reads
    (``ThreadReader.admits``, in the statement itself); ``get`` reads one by id for every caller,
    which checks it (``services/discussion_privacy.readable``)."""

    def get(self, discussion_id: str) -> DiscussionThreadsRow | None: ...

    def by_id_prefix(self, prefix: str, *, reader: ThreadReader) -> list[DiscussionThreadsRow]:
        """The threads the reader reads whose id starts with ``prefix`` (a whole id is its own
        start), every status included, by id."""
        ...

    def newest(
        self,
        *,
        status: str | None,
        card_id: str | None,
        limit: int,
        reader: ThreadReader,
        silent_before: str,
        board_level: bool | None = None,
        state: ThreadState | None = None,
    ) -> list[DiscussionThreadsRow]:
        """The threads the reader reads by most recent activity, optionally in one status and on
        one Ticket.

        ``board_level`` True keeps the threads on the board itself (no Ticket), False those on a
        Ticket; ``state`` ``"open"`` keeps the threads that are not closed, ``"closed"`` the closed
        ones, where a private thread that is not closed, cancelled, approved or vetoed and was
        last active at or before ``silent_before`` counts as closed by its silence. ``None``
        filters nothing."""
        ...

    def count_newest(
        self,
        *,
        status: str | None,
        card_id: str | None,
        reader: ThreadReader,
        silent_before: str,
        board_level: bool | None = None,
        state: ThreadState | None = None,
    ) -> int:
        """How many threads ``newest`` finds with the same filters and no limit: the threads the
        reader reads, never one more."""
        ...

    def inbox(self, *, limit: int, reader: ThreadReader) -> list[InboxThread]:
        """Every thread the reader reads that is not cancelled, by most recent activity, read in
        one statement with its Ticket, its Loop, its newest round, its newest outcome, how many
        local agents take part and its replies (``Replies``)."""
        ...

    def mentioning(
        self, text: str, *, card_id: str | None, limit: int, reader: ThreadReader
    ) -> list[MentioningThread]:
        """The threads the reader reads that are not cancelled (closed ones included) where a
        message that is not deleted points at ``card_id`` (``ref_card_id``), that are on
        ``card_id``, or whose title, question (``goal``) or a message that is not deleted holds
        ``text`` as it is written (ASCII letters ignore case), read in one statement with the
        Ticket each is on: one row per thread with the first reason that holds
        (``MentionReason``), by most recent activity, then by id, at most ``limit``. ``card_id``
        ``None`` looks for the text alone."""
        ...

    def add(self, row: DiscussionThreadsRow) -> None: ...

    def decide(self, discussion_id: str, status: str, *, now: str) -> None:
        """Set the thread's status and mark it active now."""
        ...

    def close(self, discussion_id: str, *, actor_id: str, by_type: str, now: str) -> None:
        """The thread is ``closed`` by ``actor_id``, an actor of the kind ``by_type`` (``person``,
        ``key`` or ``agent``), now, and marked active now."""
        ...

    def close_silently(self, discussion_id: str, *, closed_at: str) -> None:
        """The thread is ``closed`` at ``closed_at`` by nobody (``closed_by_actor_id`` and
        ``closed_by_type`` NULL): a private thread whose days of silence ran out, written when
        the next write comes. Its activity and its last update are left as they are."""
        ...

    def children(self, parent_id: str, *, reader: ThreadReader) -> list[DiscussionThreadsRow]:
        """The private threads opened out of the thread ``parent_id`` that the reader reads,
        oldest first (then by id)."""
        ...

    def all_children(self, parent_id: str) -> list[DiscussionThreadsRow]:
        """All live private threads opened out of ``parent_id`` regardless of reader."""
        ...

    def edit(
        self,
        discussion_id: str,
        *,
        title: str,
        goal: str,
        human_goal: str | None,
        now: str,
    ) -> None:
        """Update the thread's title, goal, human_goal and updated_at."""
        ...

    def soft_delete(self, discussion_id: str, *, now: str) -> None:
        """Soft-delete the thread by stamping ``deleted_at`` and ``updated_at``."""
        ...

    def reopen(self, discussion_id: str, *, now: str) -> None:
        """The thread is ``discussing`` again, closed by nobody of no kind, and marked active
        now."""
        ...

    def note_message(self, discussion_id: str, *, now: str) -> None:
        """Mark it active now; an ``open`` thread becomes ``discussing``."""
        ...

    def set_run_state(self, discussion_id: str, run_state: str, *, now: str) -> None: ...

    def set_route(self, discussion_id: str, *, route_json: str, source: str, now: str) -> None:
        """The thread's route is route_json, set by source now."""
        ...

    def record_round(
        self, discussion_id: str, *, status: str, tokens: int, elapsed_ms: int, now: str
    ) -> None:
        """Count one more round, add its tokens and time, and set the thread's status."""
        ...

    def settle_run_states(self) -> None:
        """A thread marked running or paused without such a run goes back to idle."""
        ...


class DiscussionMessageRepository(Protocol):
    def get(self, message_id: str) -> DiscussionMessagesRow | None:
        """One live (not deleted) message by id."""
        ...

    def for_thread(self, discussion_id: str) -> list[DiscussionMessagesRow]:
        """The thread's messages that are not deleted, oldest first."""
        ...

    def newest(self, discussion_id: str, *, limit: int) -> list[DiscussionMessagesRow]:
        """The thread's latest messages that are not deleted, newest first."""
        ...

    def count(self, discussion_id: str) -> int: ...

    def agent_answers(self, discussion_id: str) -> int:
        """How many answers the thread's role agents wrote: messages that are not deleted, by an
        agent that is one of the thread's participants of kind ``agent``. A key's own message
        (also ``author_type`` ``agent``), a key that takes part in a private thread included, and
        a role's entry that says it could not answer (status ``failed``) do not count."""
        ...

    def replies(self, discussion_ids: Sequence[str]) -> dict[str, Replies]:
        """Each of the threads' ``Replies``, in one statement for all of them: the messages that
        are not deleted and not written by the thread's opener, and the author of the newest
        (latest ``created_at``, the later one written on a tie). Every id of a thread that exists
        is a key."""
        ...

    def last_digest(self, discussion_id: str, author_actor_id: str) -> str | None:
        """The content digest of the author's latest message in the thread, if any."""
        ...

    def belongs(self, message_id: str, discussion_id: str) -> bool: ...

    def add(self, row: DiscussionMessagesRow) -> None: ...

    def edit(
        self, message_id: str, *, content: str, human_content: str | None, edited_at: str
    ) -> None:
        """Update the live message's content and human_content and stamp ``edited_at``."""
        ...

    def soft_delete(self, message_id: str, *, now: str) -> None:
        """Soft-delete the message by stamping ``deleted_at``."""
        ...


class DiscussionReadRepository(Protocol):
    """When each actor last read each thread: what is new for a person or an API key."""

    def get(self, discussion_id: str, actor_id: str) -> DiscussionReadsRow | None: ...

    def mark(self, discussion_id: str, actor_id: str, *, now: str) -> None:
        """The actor has read the thread now: its marker is set to ``now`` and to the thread's
        newest message at this moment (``last_read_message_id``, NULL while it has none), made if
        it is new."""
        ...

    def unread_ids(self, actor_id: str, discussion_ids: Sequence[str]) -> set[str]:
        """Of ``discussion_ids``, the threads holding a message that is not deleted, that someone
        other than the actor wrote, and that was written after the message the actor's marker
        names (any, when it names none) or meets no marker at all. Written after is the order of
        writing, not the second, so a reply in the same second as the marker is new."""
        ...

    def notices(
        self, reader: ThreadReader, *, limit: int, reach: RouteReach
    ) -> list[NoticeThread]:
        """The threads the reader reads that may wait for it, newest activity first, at most
        ``limit``, in one statement: one the reader is involved in that has news, a private one
        the reader takes part in and did not open that has news, one where a run the reader
        started failed after its marker, and an open question: a thread on the board (no Ticket)
        that is not closed, cancelled, approved or vetoed, the reader is not involved in and holds
        no marker for, and that is private and has the reader as a participant, or is not private
        and its route (``route_json``'s ``boards``, by ``id``) names no board of ``reach.live`` or
        names one of ``reach.worked``. Each row says which of these holds (``participant``,
        ``opened``, ``route_valid``, ``routed_here``)."""
        ...


class DiscussionParticipantRepository(Protocol):
    """Who takes part in a thread. A participant is a local agent (``participant_type``
    ``agent``, by its agent id), a key (``key``, by the actor id its calls carry) or a person
    (``person``, a user's actor id). Only a local agent answers in a round, so ``for_thread`` and
    ``count`` read the agents; ``members`` reads every kind."""

    def for_thread(self, discussion_id: str) -> list[DiscussionParticipantsRow]:
        """The thread's local agents in the order they joined."""
        ...

    def count(self, discussion_id: str) -> int:
        """How many local agents take part in the thread."""
        ...

    def members(self, discussion_id: str) -> list[DiscussionParticipantsRow]:
        """Every participant of the thread, of every kind, in the order they joined."""
        ...

    def add(self, row: DiscussionParticipantsRow) -> None: ...


class DiscussionVoteRepository(Protocol):
    def with_names(self, discussion_id: str) -> list[NamedVote]:
        """The thread's votes in the order they were cast, with each participant's name."""
        ...

    def latest_position(self, discussion_id: str, participant_id: str) -> str | None: ...

    def newest_first(self, discussion_id: str) -> list[DiscussionVotesRow]: ...

    def add(self, row: DiscussionVotesRow) -> None: ...


class DiscussionRunRepository(Protocol):
    def get(self, run_id: str) -> DiscussionRunsRow | None: ...

    def recent(self, discussion_id: str, *, limit: int) -> list[DiscussionRunsRow]:
        """The thread's runs, newest first."""
        ...

    def active(self, discussion_id: str) -> DiscussionRunsRow | None:
        """The thread's newest running or paused run."""
        ...

    def add(self, row: DiscussionRunsRow) -> None: ...

    def pause(self, run_id: str, reason: str | None) -> None:
        """A running run pauses with ``reason``; any other run is left as it is."""
        ...

    def resume(self, run_id: str) -> None: ...

    def end(
        self, run_id: str, *, status: str, reason: str | None, now: str, error: str | None = None
    ) -> None:
        """A run that is running or paused ends in ``status`` with ``error`` (None for none):
        what a round brought ends the run also when a pause came while the round was answered.
        A run that is over (stopped by a person, failed) is left as it is."""
        ...

    def stop(self, run_id: str, *, now: str) -> None:
        """A running or paused run stops at a person's request."""
        ...

    def fail(self, run_id: str, *, error: str, now: str) -> None:
        """A running or paused run fails with ``error``."""
        ...

    def fail_interrupted(self, *, now: str) -> int:
        """Every running or paused run fails as interrupted by a restart; how many did."""
        ...

    def record_round(self, run_id: str, *, round_number: int, elapsed_ms: int) -> None: ...

    def add_tokens(self, run_id: str, tokens: int) -> None: ...


class DiscussionRoundRepository(Protocol):
    def for_run(self, run_id: str) -> list[DiscussionRoundsRow]:
        """The run's rounds in order."""
        ...

    def last_for_run(self, run_id: str) -> DiscussionRoundsRow | None: ...

    def newest_for_thread(self, discussion_id: str) -> DiscussionRoundsRow | None:
        """The thread's latest round over all its runs, the one whose synthesis is current."""
        ...

    def newest_for_threads(self, discussion_ids: Sequence[str]) -> dict[str, DiscussionRoundsRow]:
        """``newest_for_thread`` for every thread named, in one read, by thread id; a thread
        without a round is not in it."""
        ...

    def add(self, row: DiscussionRoundsRow) -> None: ...


class DiscussionOutcomeRepository(Protocol):
    def newest(self, discussion_id: str) -> DiscussionOutcomesRow | None:
        """The thread's latest outcome: the decision a person recorded last."""
        ...

    def add(self, row: DiscussionOutcomesRow) -> None: ...
