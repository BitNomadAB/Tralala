"""A thread and its messages as the API answers them.

``serialize`` builds a thread's entry, its columns with what the reader needs to read it, and
``detail`` what a thread's own page adds: who takes part, what was said, where each participant
stands and the runs. ``DiscussionService`` (``discussions``) answers through them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import TypedDict

from ..core.context import ActorContext
from ..db.generated.board import (
    CardsRow,
    DiscussionMessagesRow,
    DiscussionParticipantsRow,
    DiscussionThreadsRow,
)
from ..repositories.board import BoardRepositories
from ..repositories.discussions import NO_REPLIES, Replies
from .discussion_answers import read_answer
from .discussion_inbox import decided_by, last_reply_by, replies_of
from .discussion_privacy import closed_by_silence, effective, is_private, opener_kind, thread_reader
from .discussion_private_threads import (
    PrivateThreadView,
    member_view,
    private_thread_view,
    state_of,
)
from .discussion_routes import read_routing
from .discussion_synthesis import latest_answers, positions, read_synthesis
from .runs import RunEntry, recent_runs

DiscussionEntry = dict[str, object]
"""A thread as the API answers it: its columns plus counts, the replies anyone but its opener
wrote (``reply_count``, ``last_reply_by``), its ticket and, in detail, its
participants, messages (each with its structured ``answer``), the newest round's ``synthesis``,
each participant's current ``positions``, the votes and the runs. A thread on the global board
also says where the organisation's roles stand (``roles``, a ``global_roles.RolesView``) and where
it is routed (``route``, a ``discussion_routes.RouteView``). Every thread says whether it is
``open`` or ``closed`` now (``state``; a private thread whose silence ran out is closed,
``closed_by_silence``) and its ``visibility``; a private thread names its question
(``parent_discussion_id``, ``parent_title``) and who takes part (``members``), and a question's
detail lists its private threads (``private_threads``) and, for a signed-in person, the keys its
route reaches (``route_keys``)."""


def ref_ticket(card: CardsRow | None) -> dict[str, object] | None:
    """The Ticket a message points at, as the message answers it."""
    if card is None:
        return None
    return {
        "card_id": card.id,
        "ticket_key": card.ticket_key,
        "title": card.title,
        "loop_id": card.loop_id,
    }


def message_entry(row: DiscussionMessagesRow, ref: CardsRow | None = None) -> dict[str, object]:
    """A message as the API answers it: its columns, with the stored answer read as ``answer``
    (and, for an organisation role's answer on a global thread, its guidance and checked route as
    ``routing``), ``after_closed`` as a boolean and the Ticket it points at (``ref``) as
    ``ref_ticket``."""
    entry: dict[str, object] = dict(asdict(row))
    entry.pop("answer_json", None)
    entry.pop("ref_card_id", None)
    entry["answer"] = read_answer(row.answer_json)
    entry["routing"] = read_routing(row.answer_json)
    entry["after_closed"] = bool(row.after_closed)
    entry["ref_ticket"] = ref_ticket(ref)
    return entry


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


def detail(
    repos: BoardRepositories,
    thread: DiscussionThreadsRow,
    messages: Sequence[DiscussionMessagesRow],
) -> DiscussionEntry:
    """What a thread's detail adds to its columns: who takes part, what was said (``messages``,
    the thread's own, oldest first) and where each participant stands, the decision support of
    the newest round, and the runs."""
    participants = repos.participants.for_thread(thread.id)
    newest = repos.rounds.newest_for_thread(thread.id)
    synthesis: dict[str, object] | None = None
    if newest is not None:
        stored = read_synthesis(newest.synthesis_json)
        synthesis = None if stored is None else {**stored, "round_id": newest.id}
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
    entry: DiscussionEntry = dict(asdict(thread))
    # The route is a global thread's and is answered as ``route`` there (``on_global``).
    for column in ("route_json", "route_source", "route_changed_at"):
        entry.pop(column, None)
    members = repos.participants.members(thread.id) if is_private(thread) else []
    entry["created_by_type"] = opener_kind(thread, members)
    entry["state"] = state_of(thread)
    entry["closed_by_silence"] = closed_by_silence(thread)
    entry["members"] = [member_view(row) for row in members]
    entry["parent_title"] = parent_title(repos, thread)
    entry["unread"] = unread
    entry["opened_by_me"] = opened_by(reader, thread)
    entry["participant_count"] = repos.participants.count(thread.id)
    entry["message_count"] = repos.messages.count(thread.id)
    entry["reply_count"] = replies.count
    entry["last_reply_by"] = last_reply_by(replies)
    card = repos.cards.get(thread.card_id) if thread.card_id is not None else None
    loop = repos.loops.get(card.loop_id) if card is not None and card.loop_id else None
    # The ticket is read with its Loop joined, so a card without a Loop reads as no ticket.
    joined = card is not None and loop is not None
    entry["card_title"] = card.title if joined and card else None
    entry["ticket_key"] = card.ticket_key if joined and card else None
    entry["loop_id"] = card.loop_id if joined and card else None
    entry["loop_key"] = loop.key if joined and loop else None
    entry["loop_name"] = loop.name if joined and loop else None
    entry["round_count"] = thread.round_count
    entry["tokens_used"] = thread.tokens_used
    entry["elapsed_ms"] = thread.elapsed_ms
    entry["run_state"] = thread.run_state or "idle"
    entry["decided_by_name"] = decided_by(repos.outcomes.newest(thread.id))
    if messages is not None:
        entry.update(detail(repos, thread, messages))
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
