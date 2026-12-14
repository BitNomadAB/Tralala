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
"""

from __future__ import annotations

from collections.abc import Callable

from ..core.context import ActorContext
from ..core.errors import Conflict, Forbidden, NotFound
from ..db.generated.board import DiscussionMessagesRow, DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from .activity import discussion_activity
from .discussion_closing import DECIDED, is_opener
from .discussion_privacy import effective, readable, signed_in_person
from .discussion_titles import checked_title
from .events import STATUS_CHANGED, Event, EventService
from .loops import ensure_ticket_writable

DISCUSSION_HAS_ACTIVITY = "discussion_has_activity"
"""Refusal when a key attempts to edit or delete a thread after others replied or a run started."""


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
) -> DiscussionThreadsRow:
    """Edit a discussion thread's title, goal and optional human_goal. A new title is a short
    title for people (``discussion_titles``; on a Ticket its length alone), else ``422
    title_invalid``. A title sent unchanged (equal to the stored one, both stripped) keeps the
    stored title unchecked, so a title written before the rule never blocks an edit of the
    question alone."""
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
    if goal is not None and messages:
        first = messages[0]
        if (
            first.round_number == 0
            and first.author_actor_id == thread.created_by_actor_id
            and first.content == thread.goal
        ):
            repos.messages.edit(first.id, content=next_goal, human_content=next_human)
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
    updated = repos.threads.get(discussion_id)
    if updated is None:
        raise NotFound("Discussion not found")
    return updated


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
    discussion_id: str,
    message_id: str,
    *,
    content: str,
    human_content: str | None,
    keep_human_content: bool,
    now: str,
    new_id: Callable[[], str],
) -> DiscussionMessagesRow:
    """Edit one live message in a discussion thread."""
    thread = _writable_thread(repos, actor, discussion_id, now)
    message = repos.messages.get(message_id)
    if message is None or message.discussion_id != discussion_id:
        raise NotFound("Message not found")
    ensure_may_modify_message(actor, thread, message, action="edited")
    next_human = message.human_content if keep_human_content else human_content
    repos.messages.edit(message_id, content=content, human_content=next_human)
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
    return updated


def delete_message(
    repos: BoardRepositories,
    actor: ActorContext,
    discussion_id: str,
    message_id: str,
    *,
    now: str,
    new_id: Callable[[], str],
) -> None:
    """Soft-delete one live message in a discussion thread."""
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
