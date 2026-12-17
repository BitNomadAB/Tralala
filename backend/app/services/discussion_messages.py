"""A thread's messages: posting one, editing it, deleting it, and the round a post may start.

``DiscussionService.add_message``, ``edit_message`` and ``delete_message`` (``discussions``) check
the actor's scope and hand the rest to the functions of the same name here, which read the
service's parts through ``DiscussionHost``. Who may write in a thread is
``discussion_privacy.ensure_may_write``'s, checked inside the transaction that writes; editing and
deleting a message is ``discussion_editing``'s. Every message row is built in ``discussion_rows``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import Conflict, ValidationFailure
from ..db.generated.board import CardsRow, DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from ..schemas.discussions import DiscussionMessageCreate, DiscussionMessageUpdate
from .discussion_closing import CLOSED
from .discussion_editing import delete_message as soft_delete_message
from .discussion_editing import edit_message as update_message
from .discussion_parts import (
    DiscussionHost,
    human_text,
    installation_names,
    log,
    publish,
    record,
    resolve_ticket,
    stored_thread,
)
from .discussion_privacy import effective, ensure_may_write, silent_close
from .discussion_rows import posted_message_row
from .discussion_views import DiscussionEntry, ref_ticket
from .events import MESSAGE_CREATED, Event
from .mentions_text import extract_mentions

# A human message starts one round in these modes; manual threads wait for an explicit run.
AUTO_RUN_MODES = frozenset({"roundtable", "autonomous"})
AGENT_TRIGGER = re.compile(r"(?<![\w.-])@agents?\b", re.IGNORECASE)


def requests_agent_reply(content: str, participants: Sequence[Mapping[str, object]]) -> bool:
    """`@agents` or a participant's name asks the thread to answer, whatever the mode."""
    if AGENT_TRIGGER.search(content):
        return True
    names = [
        {"id": str(participant["participant_id"]), "name": str(participant["display_name"])}
        for participant in participants
    ]
    return bool(extract_mentions(content, names))


def edit_message(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    *,
    discussion_id: str,
    message_id: str,
    payload: DiscussionMessageUpdate,
) -> DiscussionEntry:
    """``DiscussionService.edit_message`` once the actor's scope is checked."""
    board = host.board_service.ensure_active(board_id)
    board_name = board.name
    install_names = installation_names(host) if actor.credential_id is not None else []
    reach = host.write_reach(actor, board_id)
    with host.store.writer(board_id) as repos:
        thread = stored_thread(repos, discussion_id)
        ensure_may_write(repos, actor, thread, reach)
        human_content = human_text(
            actor,
            payload.human_content,
            known=[board_name, *install_names, thread.title],
        )
        recorded = update_message(
            repos,
            actor,
            discussion_id=discussion_id,
            message_id=message_id,
            content=payload.content,
            human_content=human_content,
            keep_human_content=False,
            now=iso_utc(host.clock()),
            new_id=host.new_id,
            events=host.events,
        )
    publish(host, board_id, *recorded)
    return host.get(board_id, discussion_id=discussion_id, reader=actor)


def delete_message(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    *,
    discussion_id: str,
    message_id: str,
) -> DiscussionEntry:
    """``DiscussionService.delete_message`` once the actor's scope is checked."""
    host.board_service.ensure_active(board_id)
    reach = host.write_reach(actor, board_id)
    with host.store.writer(board_id) as repos:
        ensure_may_write(repos, actor, stored_thread(repos, discussion_id), reach)
        recorded = soft_delete_message(
            repos,
            actor,
            discussion_id=discussion_id,
            message_id=message_id,
            now=iso_utc(host.clock()),
            new_id=host.new_id,
            events=host.events,
        )
    publish(host, board_id, *recorded)
    return host.get(board_id, discussion_id=discussion_id, reader=actor)


@dataclass(frozen=True, slots=True)
class _Posting:
    """A message about to be posted: who posts what in which thread, when, and the names its
    text for people may use besides the thread's title and the Ticket it points at."""

    actor: ActorContext
    discussion_id: str
    payload: DiscussionMessageCreate
    now: str
    known: tuple[str, ...]


class _Posted(NamedTuple):
    """The message as it was stored: its id, its text for people, the Ticket it points at and
    whether the thread was closed when it came."""

    message_id: str
    human_content: str | None
    ref: CardsRow | None
    closed: bool


def add_message(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    *,
    discussion_id: str,
    payload: DiscussionMessageCreate,
) -> DiscussionEntry:
    """``DiscussionService.add_message`` once the actor's scope is checked."""
    board = host.board_service.ensure_active(board_id)
    board_name = board.name
    install_names = installation_names(host) if actor.credential_id is not None else []
    reach = host.write_reach(actor, board_id)
    posting = _Posting(
        actor=actor,
        discussion_id=discussion_id,
        payload=payload,
        now=iso_utc(host.clock()),
        known=(board_name, *install_names),
    )
    with host.store.writer(board_id) as repos:
        thread = stored_thread(repos, discussion_id)
        ensure_may_write(repos, actor, thread, reach)
        thread = _closed_when_silent(repos, thread, posting)
        posted = _store_message(host, repos, thread, posting)
        participants: list[Mapping[str, object]] = [
            {"participant_id": row.participant_id, "display_name": row.display_name}
            for row in repos.participants.for_thread(discussion_id)
        ]
        message_event = _record_posted(host, repos, posting, posted)
    publish(host, board_id, message_event)
    auto_run = (
        "thread_closed"
        if posted.closed
        else _auto_run(
            host,
            actor,
            board_id,
            discussion_id=discussion_id,
            mode=thread.mode,
            content=payload.content,
            participants=participants,
        )
    )
    detail = host.get(board_id, discussion_id=discussion_id, reader=actor)
    detail["auto_run"] = auto_run
    return detail


def _closed_when_silent(
    repos: BoardRepositories, thread: DiscussionThreadsRow, posting: _Posting
) -> DiscussionThreadsRow:
    """A private thread whose silence ran out is closed from then on: the close is written now,
    before the message, so the message is a comment after it and the thread stays closed
    although the message makes it active again."""
    silenced = silent_close(thread, posting.now)
    if silenced is None:
        return thread
    repos.threads.close_silently(posting.discussion_id, closed_at=silenced)
    return effective(thread, posting.now)


def _store_message(
    host: DiscussionHost,
    repos: BoardRepositories,
    thread: DiscussionThreadsRow,
    posting: _Posting,
) -> _Posted:
    """The message checked against the thread, stored, noted on the thread and logged."""
    actor, payload, now = posting.actor, posting.payload, posting.now
    discussion_id = posting.discussion_id
    if payload.parent_message_id and not repos.messages.belongs(
        payload.parent_message_id, discussion_id
    ):
        raise ValidationFailure("Parent message does not belong to this discussion")
    ref = resolve_ticket(repos, payload.ticket) if payload.ticket else None
    human_content = human_text(
        actor,
        payload.human_content,
        known=[*posting.known, thread.title, ref.title if ref is not None else ""],
    )
    closed = thread.status == CLOSED
    message_id = host.new_id()
    repos.messages.add(
        posted_message_row(
            actor,
            message_id=message_id,
            discussion_id=discussion_id,
            parent_message_id=payload.parent_message_id,
            content=payload.content,
            after_closed=closed,
            ref_card_id=ref.id if ref is not None else None,
            human_content=human_content,
            now=now,
        )
    )
    # A closed thread keeps its status: only an open one becomes ``discussing``.
    repos.threads.note_message(discussion_id, now=now)
    log(
        host,
        repos,
        actor,
        "discussion.message_posted",
        thread,
        {"discussion_id": discussion_id, "message_id": message_id},
        now,
    )
    return _Posted(message_id, human_content, ref, closed)


def _record_posted(
    host: DiscussionHost, repos: BoardRepositories, posting: _Posting, posted: _Posted
) -> Event:
    actor, payload = posting.actor, posting.payload
    return record(
        host,
        repos,
        posting.discussion_id,
        MESSAGE_CREATED,
        {
            "message_id": posted.message_id,
            "parent_message_id": payload.parent_message_id,
            "author_actor_id": actor.actor_id,
            "author_type": actor.actor_type,
            "author_name": actor.actor_name,
            "content": payload.content,
            "human_content": posted.human_content,
            "after_closed": posted.closed,
            "ref_ticket": ref_ticket(posted.ref),
        },
        actor,
    )


def _auto_run(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    *,
    discussion_id: str,
    mode: str,
    content: str,
    participants: Sequence[Mapping[str, object]],
) -> str | None:
    """Answer a human message automatically when the thread asks for it.

    In roundtable/autonomous threads every human message starts one background round. In a
    manual thread the message must opt in with `@agents` or a participant's name. One round is
    the least surprising spend; a thread that is closed or already running keeps the message,
    and the post itself never fails because no run could be started. Returns what happened so
    the client can explain a skipped answer.
    """
    if not actor.is_user:
        return None
    if mode not in AUTO_RUN_MODES and not requests_agent_reply(content, participants):
        return None
    try:
        host.runs.start(
            actor,
            board_id,
            discussion_id=discussion_id,
            rounds=1,
            autonomous=False,
            background=True,
        )
    except Conflict as exc:
        details: Mapping[str, object] = exc.details or {}
        return "already_running" if details.get("run_id") else "thread_closed"
    except ValidationFailure:
        return "no_participants"
    return "started"
