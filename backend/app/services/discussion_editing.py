"""Editing and soft-deleting discussion threads and messages.

A signed-in person may edit or soft-delete a discussion thread (or a message in it) to correct or
clean up mistakes, except while a run is active, once a person has decided the thread (``approved``
or ``vetoed``), or on a Ticket whose Loop is read-only (AGENTS.md rule 11b). A key may edit or
soft-delete a thread it opened only before anyone else has replied and before any run has started,
and may edit or soft-delete its own message in a writable, undecided thread.

Soft-deleting a thread stamps ``deleted_at`` so every list, search, inbox, read and notice query
drops it without breaking ``fk_discussion_threads_parent`` or audit history. Soft-deleting a parent
thread atomically soft-deletes its live private child threads, refusing if any child has an active
run or a human decision.

Deleted means deleted for every reader, and an edit is marked instead of kept. A thread's stored
events (``discussion_events``) are what its history and the stream's replay give anyone who reads
it, and a message's ``message_created`` event holds its text. So in the transaction of the change:
an edit stamps the message's ``edited_at``, rewrites the text every stored event of the message
holds to the new text and records ``message_updated`` (ids, the new text, ``edited_at``); a delete
removes the text from every stored event of the message, marks them ``deleted`` and records
``message_deleted`` (ids alone). Editing the opening question through the thread follows the same
rule for its first message.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.errors import Conflict, Forbidden, NotFound
from ..db.generated.board import DiscussionMessagesRow, DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from .activity import discussion_activity
from .discussion_closing import DECIDED, is_opener
from .discussion_privacy import effective, readable, signed_in_person
from .discussion_titles import checked_title
from .events import MESSAGE_DELETED, MESSAGE_UPDATED, STATUS_CHANGED, Event, EventService
from .loops import ensure_ticket_writable

DISCUSSION_HAS_ACTIVITY = "discussion_has_activity"
"""Refusal when a key attempts to edit or delete a thread after others replied or a run started."""

TEXT_FIELDS = ("content", "human_content")
"""The fields of a stored event's payload that hold a message's text."""

Payload = dict[str, JsonValue]


def _payload(raw: str) -> Payload | None:
    """A stored payload as a JSON object; ``None`` when it is not one."""
    try:
        value: JsonValue = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def edited_payload(
    payload: Payload, *, content: str, human_content: str | None, edited_at: str
) -> Payload | None:
    """The payload with the message's new text and ``edited_at``; ``None`` when it holds no text
    of the message, so it stays as it is."""
    if not any(field in payload for field in TEXT_FIELDS):
        return None
    return {**payload, "content": content, "human_content": human_content, "edited_at": edited_at}


def deleted_payload(payload: Payload, *, deleted_at: str) -> Payload | None:
    """The payload without the message's text, marked ``deleted``; ``None`` when it holds no text
    of the message, so it stays as it is."""
    if not any(field in payload for field in TEXT_FIELDS):
        return None
    kept = {key: value for key, value in payload.items() if key not in TEXT_FIELDS}
    return {**kept, "deleted": True, "deleted_at": deleted_at}


def rewrite_message_events(
    repos: BoardRepositories,
    *,
    discussion_id: str,
    message_id: str,
    rewrite: Callable[[Payload], Payload | None],
) -> int:
    """Rewrite every stored event of the thread that names the message and holds its text, in the
    caller's transaction; how many were rewritten."""
    rewritten = 0
    for row in repos.events.message_events(discussion_id, message_id):
        payload = _payload(row.payload_json)
        changed = None if payload is None else rewrite(payload)
        if changed is not None:
            repos.events.set_payload(row.seq, json.dumps(changed))
            rewritten += 1
    return rewritten


def _record_edit(
    repos: BoardRepositories,
    events: EventService | None,
    actor: ActorContext,
    message: DiscussionMessagesRow,
    edited_at: str,
) -> list[Event]:
    """The edited message's stored events take its new text, and ``message_updated`` says so."""
    rewrite_message_events(
        repos,
        discussion_id=message.discussion_id,
        message_id=message.id,
        rewrite=lambda payload: edited_payload(
            payload,
            content=message.content,
            human_content=message.human_content,
            edited_at=edited_at,
        ),
    )
    if events is None:
        return []
    return [
        events.record(
            repos,
            discussion_id=message.discussion_id,
            type=MESSAGE_UPDATED,
            payload={
                "message_id": message.id,
                "content": message.content,
                "human_content": message.human_content,
                "edited_at": edited_at,
            },
            actor=actor,
        )
    ]


def ensure_may_modify_thread(
    actor: ActorContext,
    thread: DiscussionThreadsRow,
    *,
    has_other_messages: bool,
    has_runs: bool,
    action: str,
) -> None:
    """Enforce permissions and lifecycle guards for editing or soft-deleting a thread."""
    if thread.status in DECIDED:
        raise Conflict(
            f"A person has decided this discussion, so it cannot be {action}",
            details={"status": thread.status},
        )
    if signed_in_person(actor):
        return
    if not is_opener(actor, thread):
        raise Forbidden(
            f"Only a signed-in person or the opener can {action} this discussion",
            code="not_opener",
            details={"discussion_id": thread.id},
        )
    if has_other_messages or has_runs:
        raise Forbidden(
            f"A key can only {action} its own discussion before others reply or a run starts",
            code=DISCUSSION_HAS_ACTIVITY,
            details={"discussion_id": thread.id},
        )


def ensure_may_modify_message(
    actor: ActorContext,
    thread: DiscussionThreadsRow,
    message: DiscussionMessagesRow,
    *,
    action: str,
) -> None:
    """Enforce permissions and lifecycle guards for editing or soft-deleting a message."""
    if thread.status in DECIDED:
        raise Conflict(
            f"A person has decided this discussion, so messages cannot be {action}",
            details={"status": thread.status},
        )
    if message.round_number > 0:
        raise Conflict(
            f"Agent round answers cannot be {action} individually",
            details={"message_id": message.id, "round_number": message.round_number},
        )
    if signed_in_person(actor):
        return
    if message.author_actor_id != actor.actor_id:
        raise Forbidden(
            f"Only a signed-in person or the author can {action} this message",
            code="not_author",
            details={"message_id": message.id},
        )


def _writable_thread(
    repos: BoardRepositories, actor: ActorContext, discussion_id: str, now: str
) -> DiscussionThreadsRow:
    thread = effective(readable(repos, actor, discussion_id), now)
    if thread.card_id is not None:
        ensure_ticket_writable(repos, thread.card_id)
    if repos.runs.active(discussion_id) is not None:
        raise Conflict("A run is still active; stop it before changing the discussion")
    return thread


def edit_thread(
    repos: BoardRepositories,
    actor: ActorContext,
    discussion_id: str,
    *,
    title: str | None,
    goal: str | None,
    human_goal: str | None,
    keep_human_goal: bool,
    now: str,
    new_id: Callable[[], str],
    events: EventService | None = None,
) -> list[Event]:
    """Edit a discussion thread's title, goal and optional human_goal. A new title is a short
    title for people (``discussion_titles``; on a Ticket its length alone), else ``422
    title_invalid``. A title sent unchanged (equal to the stored one, both stripped) keeps the
    stored title unchecked, so a title written before the rule never blocks an edit of the
    question alone. A new goal edits the opening message too, as an edit of a message: stamped,
    its stored events rewritten and ``message_updated`` recorded; the events to publish are
    returned."""
    thread = _writable_thread(repos, actor, discussion_id, now)
    messages = repos.messages.for_thread(discussion_id)
    has_other = any(m.author_actor_id != thread.created_by_actor_id for m in messages)
    has_runs = bool(repos.runs.recent(discussion_id, limit=1))
    ensure_may_modify_thread(
        actor, thread, has_other_messages=has_other, has_runs=has_runs, action="edited"
    )
    if title is None or title.strip() == thread.title.strip():
        next_title = thread.title
    else:
        next_title = checked_title(title, on_ticket=thread.card_id is not None)
    next_goal = thread.goal if goal is None else goal
    next_human = thread.human_goal if keep_human_goal else human_goal
    repos.threads.edit(
        discussion_id,
        title=next_title,
        goal=next_goal,
        human_goal=next_human,
        now=now,
    )
    recorded: list[Event] = []
    if goal is not None and messages:
        first = messages[0]
        if (
            first.round_number == 0
            and first.author_actor_id == thread.created_by_actor_id
            and first.content == thread.goal
        ):
            repos.messages.edit(
                first.id, content=next_goal, human_content=next_human, edited_at=now
            )
            edited = first.__replace__(content=next_goal, human_content=next_human)
            recorded = _record_edit(repos, events, actor, edited, now)
    repos.activity.add(
        discussion_activity(
            actor,
            action="discussion.updated",
            card_id=thread.card_id,
            discussion_id=discussion_id,
            changes={"discussion_id": discussion_id, "title": next_title},
            entry_id=new_id(),
            timestamp=now,
        )
    )
    if repos.threads.get(discussion_id) is None:
        raise NotFound("Discussion not found")
    return recorded


def delete_thread(
    repos: BoardRepositories,
    actor: ActorContext,
    discussion_id: str,
    *,
    now: str,
    new_id: Callable[[], str],
    events: EventService | None,
) -> list[Event]:
    """Soft-delete a discussion thread (and its live private child threads atomically)."""
    thread = _writable_thread(repos, actor, discussion_id, now)
    messages = repos.messages.for_thread(discussion_id)
    has_other = any(m.author_actor_id != thread.created_by_actor_id for m in messages)
    has_runs = bool(repos.runs.recent(discussion_id, limit=1))
    ensure_may_modify_thread(
        actor, thread, has_other_messages=has_other, has_runs=has_runs, action="deleted"
    )
    children = repos.threads.all_children(discussion_id)
    for child in children:
        if child.status in DECIDED:
            raise Conflict(
                "A private follow-up thread has a person's decision, so this thread cannot be "
                "deleted",
                details={"discussion_id": child.id, "status": child.status},
            )
        if repos.runs.active(child.id) is not None:
            raise Conflict(
                "A private follow-up thread has an active run; stop it before deleting",
                details={"discussion_id": child.id},
            )
    recorded: list[Event] = []
    for child in children:
        repos.threads.soft_delete(child.id, now=now)
        repos.activity.add(
            discussion_activity(
                actor,
                action="discussion.deleted",
                card_id=child.card_id,
                discussion_id=child.id,
                changes={"discussion_id": child.id, "parent_discussion_id": discussion_id},
                entry_id=new_id(),
                timestamp=now,
            )
        )
        if events is not None:
            recorded.append(
                events.record(
                    repos,
                    discussion_id=child.id,
                    type=STATUS_CHANGED,
                    payload={"status": "deleted", "deleted_at": now},
                    actor=actor,
                )
            )
    repos.threads.soft_delete(discussion_id, now=now)
    repos.activity.add(
        discussion_activity(
            actor,
            action="discussion.deleted",
            card_id=thread.card_id,
            discussion_id=discussion_id,
            changes={"discussion_id": discussion_id},
            entry_id=new_id(),
            timestamp=now,
        )
    )
    if events is not None:
        recorded.append(
            events.record(
                repos,
                discussion_id=discussion_id,
                type=STATUS_CHANGED,
                payload={"status": "deleted", "deleted_at": now},
                actor=actor,
            )
        )
    return recorded


def edit_message(
    repos: BoardRepositories,
    actor: ActorContext,
    *,
    discussion_id: str,
    message_id: str,
    content: str,
    human_content: str | None,
    keep_human_content: bool,
    now: str,
    new_id: Callable[[], str],
    events: EventService | None = None,
) -> list[Event]:
    """Edit one live message in a discussion thread: its text, ``edited_at``, the text its stored
    events hold and ``message_updated``; the events to publish are returned."""
    thread = _writable_thread(repos, actor, discussion_id, now)
    message = repos.messages.get(message_id)
    if message is None or message.discussion_id != discussion_id:
        raise NotFound("Message not found")
    ensure_may_modify_message(actor, thread, message, action="edited")
    next_human = message.human_content if keep_human_content else human_content
    repos.messages.edit(message_id, content=content, human_content=next_human, edited_at=now)
    repos.activity.add(
        discussion_activity(
            actor,
            action="discussion.message_updated",
            card_id=thread.card_id,
            discussion_id=discussion_id,
            changes={"discussion_id": discussion_id, "message_id": message_id},
            entry_id=new_id(),
            timestamp=now,
        )
    )
    updated = repos.messages.get(message_id)
    if updated is None:
        raise NotFound("Message not found")
    return _record_edit(repos, events, actor, updated, now)


def delete_message(
    repos: BoardRepositories,
    actor: ActorContext,
    *,
    discussion_id: str,
    message_id: str,
    now: str,
    new_id: Callable[[], str],
    events: EventService | None = None,
) -> list[Event]:
    """Soft-delete one live message in a discussion thread: its text leaves every stored event of
    it, which say ``deleted``, and ``message_deleted`` (ids alone) is recorded; the events to
    publish are returned."""
    thread = _writable_thread(repos, actor, discussion_id, now)
    message = repos.messages.get(message_id)
    if message is None or message.discussion_id != discussion_id:
        raise NotFound("Message not found")
    ensure_may_modify_message(actor, thread, message, action="deleted")
    repos.messages.soft_delete(message_id, now=now)
    repos.activity.add(
        discussion_activity(
            actor,
            action="discussion.message_deleted",
            card_id=thread.card_id,
            discussion_id=discussion_id,
            changes={"discussion_id": discussion_id, "message_id": message_id},
            entry_id=new_id(),
            timestamp=now,
        )
    )
    rewrite_message_events(
        repos,
        discussion_id=discussion_id,
        message_id=message_id,
        rewrite=lambda payload: deleted_payload(payload, deleted_at=now),
    )
    if events is None:
        return []
    return [
        events.record(
            repos,
            discussion_id=discussion_id,
            type=MESSAGE_DELETED,
            payload={"message_id": message_id},
            actor=actor,
        )
    ]
