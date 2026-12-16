"""The rows of a discussion thread, its participants and its messages, built in one place.

Every way of opening a thread (on a Ticket, on the board, on the global board, a private one)
writes its thread row through ``new_thread_row`` and its question through ``opening_message_row``,
so a change to a thread's fields is made once. Every participant is built here too, with its role
snapshot when it is a local agent (``participant_row``, and ``agent_participant_row`` for an agent
a thread is opened or routed with; AGENTS.md rule 11). Every message is built here as well: a
person's (``posted_message_row``) and an agent's in a round (``agent_message_row``). The module
imports only the generated rows at run time, so the round engine builds its rows here without an
import cycle.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from ..core.context import ActorContext
from ..db.generated.board import (
    DiscussionMessagesRow,
    DiscussionParticipantsRow,
    DiscussionThreadsRow,
)

if TYPE_CHECKING:
    from .agents import RoleSnapshot

NO_ROLE: Final = "none"
"""The ``role_source`` of a key or a person: they take part without a role prompt."""


def new_thread_row(
    actor: ActorContext,
    *,
    discussion_id: str,
    card_id: str | None,
    title: str,
    goal: str,
    mode: str,
    max_rounds: int,
    visibility: str,
    parent_discussion_id: str | None,
    human_goal: str | None,
    now: str,
) -> DiscussionThreadsRow:
    """An open, idle thread the actor opens now, with no round, route or close yet."""
    return DiscussionThreadsRow(
        id=discussion_id,
        card_id=card_id,
        title=title,
        goal=goal,
        mode=mode,
        status="open",
        created_by_actor_id=actor.actor_id,
        created_by_type=actor.actor_type,
        created_by_name=actor.actor_name,
        max_rounds=max_rounds,
        origin_comment_id=None,
        escalation_depth=0,
        created_at=now,
        updated_at=now,
        last_activity_at=now,
        round_count=0,
        run_state="idle",
        tokens_used=0,
        elapsed_ms=0,
        closed_at=None,
        closed_by_actor_id=None,
        route_json="{}",
        route_source=None,
        route_changed_at=None,
        visibility=visibility,
        parent_discussion_id=parent_discussion_id,
        closed_by_type=None,
        deleted_at=None,
        human_goal=human_goal,
    )


def participant_row(
    *,
    row_id: str,
    discussion_id: str,
    participant_id: str,
    participant_type: str,
    display_name: str,
    snapshot: RoleSnapshot | None,
    now: str,
) -> DiscussionParticipantsRow:
    """A participant joining a thread now: a local agent with its role as it is now (AGENTS.md
    rule 11), a key or a person without a role prompt (``NO_ROLE``)."""
    return DiscussionParticipantsRow(
        id=row_id,
        discussion_id=discussion_id,
        participant_id=participant_id,
        participant_type=participant_type,
        display_name=display_name,
        role_template_id=None if snapshot is None else snapshot["role_template_id"],
        role_template_name=None if snapshot is None else snapshot["role_template_name"],
        role_template_updated_at=(
            None if snapshot is None else snapshot["role_template_updated_at"]
        ),
        role_source=NO_ROLE if snapshot is None else snapshot["role_source"],
        system_prompt="" if snapshot is None else snapshot["system_prompt"],
        system_prompt_sha256="" if snapshot is None else snapshot["system_prompt_sha256"],
        snapshot_at=now,
        joined_at=now,
    )


def agent_participant_row(
    snapshot: RoleSnapshot, discussion_id: str, *, row_id: str, now: str
) -> DiscussionParticipantsRow:
    """A local agent taking part in a thread, named and identified by its role snapshot."""
    return participant_row(
        row_id=row_id,
        discussion_id=discussion_id,
        participant_id=snapshot["agent_id"],
        participant_type="agent",
        display_name=snapshot["agent_name"],
        snapshot=snapshot,
        now=now,
    )


def opening_message_row(
    actor: ActorContext,
    *,
    message_id: str,
    discussion_id: str,
    content: str,
    ref_card_id: str | None,
    human_content: str | None,
    now: str,
) -> DiscussionMessagesRow:
    """The thread's question, the first message, posted by its opener."""
    return posted_message_row(
        actor,
        message_id=message_id,
        discussion_id=discussion_id,
        parent_message_id=None,
        content=content,
        after_closed=False,
        ref_card_id=ref_card_id,
        human_content=human_content,
        now=now,
    )


def posted_message_row(
    actor: ActorContext,
    *,
    message_id: str,
    discussion_id: str,
    parent_message_id: str | None,
    content: str,
    after_closed: bool,
    ref_card_id: str | None,
    human_content: str | None,
    now: str,
) -> DiscussionMessagesRow:
    """A message the actor posts now, outside a round; ``after_closed`` when the thread was
    closed, so it is a comment after the close."""
    return DiscussionMessagesRow(
        id=message_id,
        discussion_id=discussion_id,
        parent_message_id=parent_message_id,
        author_actor_id=actor.actor_id,
        author_type=actor.actor_type,
        author_name=actor.actor_name,
        author_role=None,
        content=content,
        status="posted",
        model=None,
        created_at=now,
        deleted_at=None,
        round_number=0,
        content_sha256=None,
        answer_json="{}",
        after_closed=int(after_closed),
        ref_card_id=ref_card_id,
        human_content=human_content,
        edited_at=None,
    )


def agent_message_row(
    *,
    message_id: str,
    discussion_id: str,
    participant_id: str,
    name: str,
    role: str | None,
    content: str,
    status: str,
    model: str | None,
    round_number: int,
    content_sha256: str | None,
    answer_json: str,
    now: str,
) -> DiscussionMessagesRow:
    """What a participant agent wrote in a round: its answer, or the entry that says it could not
    answer."""
    return DiscussionMessagesRow(
        id=message_id,
        discussion_id=discussion_id,
        parent_message_id=None,
        author_actor_id=participant_id,
        author_type="agent",
        author_name=name,
        author_role=role,
        content=content,
        status=status,
        model=model,
        created_at=now,
        deleted_at=None,
        round_number=round_number,
        content_sha256=content_sha256,
        answer_json=answer_json,
        after_closed=0,
        ref_card_id=None,
        human_content=None,
        edited_at=None,
    )
