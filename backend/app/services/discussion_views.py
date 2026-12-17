"""A thread and its messages as the API answers them.

``serialize`` builds a thread's entry, its columns with what the reader needs to read it, and
``detail`` what a thread's own page adds: who takes part, what was said, where each participant
stands and the runs. ``DiscussionService`` (``discussions``) answers through them.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from ..core.context import ActorContext
from ..db.generated.board import (
    CardsRow,
    DiscussionMessagesRow,
    DiscussionParticipantsRow,
    DiscussionRoundsRow,
    DiscussionThreadsRow,
)
from ..repositories.board import BoardRepositories
from ..repositories.discussions import NO_REPLIES, NamedVote, Replies
from .board_work import RouteKey
from .discussion_answers import DiscussionAnswer, read_answer
from .discussion_inbox import ReplyAuthor, decided_by, last_reply_by, replies_of
from .discussion_privacy import closed_by_silence, effective, is_private, opener_kind, thread_reader
from .discussion_private_threads import (
    MemberView,
    PrivateThreadView,
    member_view,
    private_thread_view,
    state_of,
)
from .discussion_routes import RouteView, Routing, read_routing
from .discussion_synthesis import Stance, latest_answers, positions, read_synthesis
from .global_roles import RolesView
from .runs import RunEntry, recent_runs


class ThreadEntry(TypedDict):
    """A thread as the API answers it: its columns plus counts, the replies anyone but its opener
    wrote (``reply_count``, ``last_reply_by``), its ticket and, in detail, its participants,
    messages (each with its structured ``answer``), the newest round's ``synthesis``, each
    participant's current ``positions``, the votes and the runs. A thread on the global board also
    says where the organisation's roles stand (``roles``) and where it is routed (``route``). Every
    thread says whether it is ``open`` or ``closed`` now (``state``; a private thread whose silence
    ran out is closed, ``closed_by_silence``) and its ``visibility``; a private thread names its
    question (``parent_discussion_id``, ``parent_title``) and who takes part (``members``), and a
    question's detail lists its private threads (``private_threads``) and, for a signed-in person,
    the keys its route reaches (``route_keys``).

    The thread's columns come first, as stored, but its route's (``route_json``, ``route_source``,
    ``route_changed_at``), which a global thread answers as ``route``; ``created_by_type`` says the
    opener's kind (``discussion_privacy.opener_kind``). ``DiscussionEntry`` adds the keys that are
    not always there: the detail's, present only in a thread's detail (``serialize(...,
    with_detail=True)``), and those the service adds: ``roles`` and ``route`` on the global board,
    ``private_threads`` and ``route_keys`` in ``DiscussionService.get``, ``auto_run`` in the answer
    to a posted message."""

    id: str
    card_id: str | None
    title: str
    goal: str
    mode: str
    status: str
    created_by_actor_id: str
    created_by_type: str
    created_by_name: str
    max_rounds: int
    origin_comment_id: str | None
    escalation_depth: int
    created_at: str
    updated_at: str
    last_activity_at: str
    round_count: int
    run_state: str
    tokens_used: int
    elapsed_ms: int
    closed_at: str | None
    closed_by_actor_id: str | None
    visibility: str
    parent_discussion_id: str | None
    closed_by_type: str | None
    deleted_at: str | None
    human_goal: str | None
    state: str
    closed_by_silence: bool
    members: list[MemberView]
    parent_title: str | None
    unread: bool
    opened_by_me: bool
    participant_count: int
    message_count: int
    reply_count: int
    last_reply_by: ReplyAuthor | None
    card_title: str | None
    ticket_key: str | None
    loop_id: str | None
    loop_key: str | None
    loop_name: str | None
    decided_by_name: str | None


class DiscussionEntry(ThreadEntry, total=False):
    """A thread's entry (``ThreadEntry``) with the keys that are not always there: its detail's
    and those the service adds."""

    participants: list[ParticipantEntry]
    messages: list[MessageEntry]
    positions: list[Stance]
    synthesis: dict[str, object] | None
    votes: list[NamedVote]
    runs: list[RunEntry]
    active_run: RunEntry | None
    roles: RolesView
    route: RouteView
    private_threads: list[PrivateThreadView]
    route_keys: list[RouteKey]
    auto_run: str | None


class DiscussionPage(TypedDict):
    """One page of a board's threads and how many the same filters find for the same reader."""

    items: list[DiscussionEntry]
    total: int


class DiscussionDetail(TypedDict):
    """What a thread's detail adds to its entry (``detail``)."""

    participants: list[ParticipantEntry]
    messages: list[MessageEntry]
    positions: list[Stance]
    synthesis: dict[str, object] | None
    votes: list[NamedVote]
    runs: list[RunEntry]
    active_run: RunEntry | None


class RefTicket(TypedDict):
    """The Ticket a message points at, as the message answers it."""

    card_id: str
    ticket_key: str | None
    title: str
    loop_id: str


class MessageEntry(TypedDict):
    """A message as the API answers it: its columns but the stored answer and the Ticket's id,
    ``after_closed`` as a boolean, the stored answer read as ``answer`` (and, for an organisation
    role's answer on a global thread, its guidance and checked route as ``routing``) and the
    Ticket it points at as ``ref_ticket``."""

    id: str
    discussion_id: str
    parent_message_id: str | None
    author_actor_id: str
    author_type: str
    author_name: str
    author_role: str | None
    content: str
    status: str
    model: str | None
    created_at: str
    deleted_at: str | None
    round_number: int
    content_sha256: str | None
    after_closed: bool
    human_content: str | None
    edited_at: str | None
    answer: DiscussionAnswer | None
    routing: Routing | None
    ref_ticket: RefTicket | None


def ref_ticket(card: CardsRow | None) -> RefTicket | None:
    """The Ticket a message points at, as the message answers it."""
    if card is None:
        return None
    return {
        "card_id": card.id,
        "ticket_key": card.ticket_key,
        "title": card.title,
        "loop_id": card.loop_id,
    }


def message_entry(row: DiscussionMessagesRow, ref: CardsRow | None = None) -> MessageEntry:
    """A message row as the API answers it (``MessageEntry``), with the Ticket it points at
    (``ref``)."""
    return {
        "id": row.id,
        "discussion_id": row.discussion_id,
        "parent_message_id": row.parent_message_id,
        "author_actor_id": row.author_actor_id,
        "author_type": row.author_type,
        "author_name": row.author_name,
        "author_role": row.author_role,
        "content": row.content,
        "status": row.status,
        "model": row.model,
        "created_at": row.created_at,
        "deleted_at": row.deleted_at,
        "round_number": row.round_number,
        "content_sha256": row.content_sha256,
        "after_closed": bool(row.after_closed),
        "human_content": row.human_content,
        "edited_at": row.edited_at,
        "answer": read_answer(row.answer_json),
        "routing": read_routing(row.answer_json),
        "ref_ticket": ref_ticket(ref),
    }


class ParticipantEntry(TypedDict):
    """A participant as a thread's detail answers it: who it is and which role it ran with, by
    name and by digest. The role text itself (``system_prompt``) never leaves the board: it may be
    an agent's private override, and reading a thread needs only ``discussions:read``."""

    id: str
    participant_id: str
    participant_type: str
    display_name: str
    role_template_id: str | None
    role_template_name: str | None
    role_source: str
    system_prompt_sha256: str
    snapshot_at: str


def participant_entry(row: DiscussionParticipantsRow) -> ParticipantEntry:
    """A participant row as the detail answers it: the fields ``DiscussionParticipantOut``
    declares, taken one by one, never the whole row."""
    return {
        "id": row.id,
        "participant_id": row.participant_id,
        "participant_type": row.participant_type,
        "display_name": row.display_name,
        "role_template_id": row.role_template_id,
        "role_template_name": row.role_template_name,
        "role_source": row.role_source,
        "system_prompt_sha256": row.system_prompt_sha256,
        "snapshot_at": row.snapshot_at,
    }


def round_synthesis(newest: DiscussionRoundsRow | None) -> dict[str, object] | None:
    """The decision support of a thread's newest round (the suggested verdict and who stands on
    which side), with the round's id; ``None`` before a round or without a stored synthesis."""
    if newest is None:
        return None
    stored = read_synthesis(newest.synthesis_json)
    return None if stored is None else {**stored, "round_id": newest.id}


def detail(
    repos: BoardRepositories,
    thread: DiscussionThreadsRow,
    messages: Sequence[DiscussionMessagesRow],
) -> DiscussionDetail:
    """What a thread's detail adds to its columns: who takes part, what was said (``messages``,
    the thread's own, oldest first) and where each participant stands, the decision support of
    the newest round, and the runs."""
    participants = repos.participants.for_thread(thread.id)
    synthesis = round_synthesis(repos.rounds.newest_for_thread(thread.id))
    runs: list[RunEntry] = recent_runs(repos, thread.id)
    refs = {
        card_id: repos.cards.get(card_id)
        for card_id in {row.ref_card_id for row in messages if row.ref_card_id is not None}
    }
    return {
        "participants": [participant_entry(row) for row in participants],
        "messages": [
            message_entry(row, refs.get(row.ref_card_id) if row.ref_card_id else None)
            for row in messages
        ],
        "positions": positions(participants, latest_answers(messages, participants)),
        "synthesis": synthesis,
        "votes": repos.votes.with_names(thread.id),
        "runs": runs,
        "active_run": next((run for run in runs if run["status"] in {"running", "paused"}), None),
    }


def opened_by(reader: ActorContext | None, thread: DiscussionThreadsRow) -> bool:
    """Whether the reader opened the thread; a caller without a reader opened none."""
    return reader is not None and reader.actor_id == thread.created_by_actor_id


def parent_title(repos: BoardRepositories, thread: DiscussionThreadsRow) -> str | None:
    """The title of the question a private thread came out of; ``None`` for any other thread. The
    question is open to every reader (``discussion_private_threads.ensure_parent``), so whoever
    reads the private thread may read its title."""
    if thread.parent_discussion_id is None:
        return None
    parent = repos.threads.get(thread.parent_discussion_id)
    return None if parent is None else parent.title


def serialize(
    repos: BoardRepositories,
    thread: DiscussionThreadsRow,
    *,
    with_detail: bool = False,
    reader: ActorContext | None = None,
    unread: bool = False,
    replies: Replies | None = None,
) -> DiscussionEntry:
    """A thread as the API answers it, as it stands now (the caller passes it through
    ``discussion_privacy.effective``); ``unread`` (from ``unread_for``) and ``opened_by_me`` are
    the reader's. ``reply_count`` and ``last_reply_by`` say what anyone but the opener wrote:
    from ``replies`` when a list read them for all its threads at once, from the messages the
    detail loads, else read for this thread."""
    messages = repos.messages.for_thread(thread.id) if with_detail else None
    if messages is not None:
        replies = replies_of(thread.created_by_actor_id, messages)
    elif replies is None:
        replies = repos.messages.replies([thread.id]).get(thread.id, NO_REPLIES)
    members = repos.participants.members(thread.id) if is_private(thread) else []
    card = repos.cards.get(thread.card_id) if thread.card_id is not None else None
    loop = repos.loops.get(card.loop_id) if card is not None and card.loop_id else None
    # The ticket is read with its Loop joined, so a card without a Loop reads as no ticket.
    joined = card is not None and loop is not None
    entry: DiscussionEntry = {
        "id": thread.id,
        "card_id": thread.card_id,
        "title": thread.title,
        "goal": thread.goal,
        "mode": thread.mode,
        "status": thread.status,
        "created_by_actor_id": thread.created_by_actor_id,
        "created_by_type": opener_kind(thread, members),
        "created_by_name": thread.created_by_name,
        "max_rounds": thread.max_rounds,
        "origin_comment_id": thread.origin_comment_id,
        "escalation_depth": thread.escalation_depth,
        "created_at": thread.created_at,
        "updated_at": thread.updated_at,
        "last_activity_at": thread.last_activity_at,
        "round_count": thread.round_count,
        "run_state": thread.run_state or "idle",
        "tokens_used": thread.tokens_used,
        "elapsed_ms": thread.elapsed_ms,
        "closed_at": thread.closed_at,
        "closed_by_actor_id": thread.closed_by_actor_id,
        # The route is a global thread's and is answered as ``route`` there (``on_global``).
        "visibility": thread.visibility,
        "parent_discussion_id": thread.parent_discussion_id,
        "closed_by_type": thread.closed_by_type,
        "deleted_at": thread.deleted_at,
        "human_goal": thread.human_goal,
        "state": state_of(thread),
        "closed_by_silence": closed_by_silence(thread),
        "members": [member_view(row) for row in members],
        "parent_title": parent_title(repos, thread),
        "unread": unread,
        "opened_by_me": opened_by(reader, thread),
        "participant_count": repos.participants.count(thread.id),
        "message_count": repos.messages.count(thread.id),
        "reply_count": replies.count,
        "last_reply_by": last_reply_by(replies),
        "card_title": card.title if joined and card else None,
        "ticket_key": card.ticket_key if joined and card else None,
        "loop_id": card.loop_id if joined and card else None,
        "loop_key": loop.key if joined and loop else None,
        "loop_name": loop.name if joined and loop else None,
        "decided_by_name": decided_by(repos.outcomes.newest(thread.id)),
    }
    if messages is not None:
        shown = detail(repos, thread, messages)
        entry["participants"] = shown["participants"]
        entry["messages"] = shown["messages"]
        entry["positions"] = shown["positions"]
        entry["synthesis"] = shown["synthesis"]
        entry["votes"] = shown["votes"]
        entry["runs"] = shown["runs"]
        entry["active_run"] = shown["active_run"]
    return entry


def private_views(
    repos: BoardRepositories, parent: DiscussionThreadsRow, now: str, reader: ActorContext
) -> list[PrivateThreadView]:
    """The private threads opened out of the question that the reader may read, oldest first,
    each as it stands now with who takes part; none for a private thread or a thread on a
    Ticket."""
    if is_private(parent) or parent.card_id is not None:
        return []
    children = repos.threads.children(parent.id, reader=thread_reader(reader))
    replies = repos.messages.replies([child.id for child in children]) if children else {}
    return [
        private_thread_view(
            repos,
            effective(child, now),
            reply_count=replies.get(child.id, NO_REPLIES).count,
        )
        for child in children
    ]
