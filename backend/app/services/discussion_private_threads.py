"""Opening a private thread out of a question, and what the question shows of them.

A question (a thread on the board itself, open to every reader: a global thread or a discussion on
a project's board) may get follow-ups that should not signal everyone: a private thread between
named participants, on the same board. Its parent is the question (``parent_discussion_id``); a
private thread is never the parent of another, and a thread on a Ticket is no question here, so a
private thread is always on the board itself as its question is.

Who may open one (``ensure_may_open``): a signed-in person; the key that asked the question, a key
that has written in it and a key the question's route reaches (``discussion_route_access``: it
worked with a routed board within the window); and a local agent that takes part in the question,
which is how an organisation role's step opens one. The one who opens it always takes part.

The participants are local agents (by agent id, enabled, with their role as it is now), keys (the
actor id a key's calls carry, enabled) and people (a user's actor id, enabled), at most twelve
besides the opener. An unknown one is ``422 participant_unknown``.

The rules are pure functions of the actor, the question and what the registry holds, so a unit
test decides them without a database.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final, TypedDict

from ..core.context import ActorContext
from ..core.errors import Conflict, Forbidden, ValidationFailure
from ..db.generated.board import DiscussionParticipantsRow, DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from ..repositories.registry import RegistryRepositories
from ..schemas.discussions import PrivateParticipantIn
from .agents import RoleSnapshot
from .board_work import BoardReach
from .discussion_privacy import (
    CLOSED,
    ParticipantKind,
    closed_by_silence,
    is_private,
    kind_of,
    opener_kind,
    signed_in_person,
)
from .discussion_route_access import routed_boards

PARENT_PRIVATE: Final = "parent_private"
"""The refusal of a private thread opened out of another private thread."""
PARENT_ON_TICKET: Final = "parent_on_ticket"
"""The refusal of a private thread opened out of a thread on a Ticket."""
NOT_IN_QUESTION: Final = "not_in_question"
"""The refusal of a key that neither asked, wrote in nor was routed the question."""
PARTICIPANT_UNKNOWN: Final = "participant_unknown"
"""The refusal of a participant that is no enabled agent, key or person."""

PRIVATE_MAX_ROUNDS: Final = 3
"""The rounds a private thread allows, as a thread opened without a choice does."""

NO_ROLE: Final = "none"
"""The ``role_source`` of a key or a person: they take part without a role prompt."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Member:
    """A participant as it will be stored: its kind, id and name now, and, for a local agent, its
    role as it is now (AGENTS.md rule 11)."""

    kind: ParticipantKind
    participant_id: str
    name: str
    snapshot: RoleSnapshot | None = None


class MemberView(TypedDict):
    """A participant as a private thread answers it."""

    kind: str
    participant_id: str
    name: str
    joined_at: str


class PrivateThreadView(TypedDict):
    """A private thread as its question lists it."""

    discussion_id: str
    title: str
    status: str
    state: str
    closed_by_silence: bool
    created_by_name: str
    # The opener's kind: person, key or agent (``discussion_privacy.opener_kind``).
    created_by_type: str
    created_at: str
    last_activity_at: str
    # What anyone but the opener wrote, not deleted (``discussion_inbox.replies_of``).
    reply_count: int
    participants: list[MemberView]


def ensure_parent(parent: DiscussionThreadsRow) -> None:
    """A private thread comes out of a question that is open to every reader (``409
    parent_private``) and on the board itself (``409 parent_on_ticket``)."""
    if is_private(parent):
        raise Conflict(
            "A private thread cannot be opened out of another private thread; open it out of "
            "the question",
            code=PARENT_PRIVATE,
            details={"discussion_id": parent.id},
        )
    if parent.card_id is not None:
        raise Conflict(
            "A private thread is opened out of a question on the board itself, not out of a "
            "discussion on a Ticket",
            code=PARENT_ON_TICKET,
            details={"discussion_id": parent.id},
        )


def route_reaches(parent: DiscussionThreadsRow, reach: BoardReach | None) -> bool:
    """Whether the question's route reaches the key: it names a live board the key worked with
    within the window. A question without a valid route reaches no key in particular."""
    if reach is None:
        return False
    return any(point["id"] in reach.worked for point in routed_boards(parent, reach))


def ensure_may_open(
    actor: ActorContext,
    parent: DiscussionThreadsRow,
    *,
    wrote_in_parent: bool,
    agent_in_parent: bool,
    reach: BoardReach | None,
) -> None:
    """Who may open a private thread out of the question (``403 not_in_question`` otherwise): a
    signed-in person; the one who asked it; a key that wrote in it or that its route reaches; a
    local agent that takes part in it (an organisation role's step)."""
    if signed_in_person(actor) or actor.actor_id == parent.created_by_actor_id:
        return
    kind = kind_of(actor)
    if kind == "key" and (wrote_in_parent or route_reaches(parent, reach)):
        return
    if kind == "agent" and agent_in_parent:
        return
    raise Forbidden(
        "Only a person, the one who asked the question, a key that wrote in it or that its route "
        "reaches, and an agent that takes part in it can open a private thread out of it",
        code=NOT_IN_QUESTION,
        details={"discussion_id": parent.id},
    )


def _unknown(kind: str, participant_id: str) -> ValidationFailure:
    return ValidationFailure(
        "A participant must be an enabled local agent, key or person",
        code=PARTICIPANT_UNKNOWN,
        details={"field": "participants", "kind": kind, "id": participant_id},
    )


def resolve_member(
    registry: RegistryRepositories, kind: ParticipantKind, participant_id: str
) -> Member:
    """The participant as the registry holds it now: an enabled local agent, a key's enabled
    actor (an ``agent`` actor, which only a key has) or an enabled person; anything else is
    ``422 participant_unknown``. A local agent's role is snapshotted by the caller."""
    if kind == "agent":
        agent = registry.agents.get(participant_id)
        if agent is None or not agent.enabled:
            raise _unknown(kind, participant_id)
        return Member(kind=kind, participant_id=agent.id, name=agent.name)
    actor = registry.actors.enabled(participant_id)
    wanted = "user" if kind == "person" else "agent"
    if actor is None or actor.type != wanted:
        raise _unknown(kind, participant_id)
    return Member(kind=kind, participant_id=actor.id, name=actor.name)


def requested_members(
    actor: ActorContext, requested: Sequence[PrivateParticipantIn]
) -> list[tuple[ParticipantKind, str]]:
    """The opener first, then each participant named once, in the order given; naming no one
    besides the opener is ``422``."""
    opener: tuple[ParticipantKind, str] = (kind_of(actor), actor.actor_id)
    seen = {actor.actor_id}
    found: list[tuple[ParticipantKind, str]] = [opener]
    for entry in requested:
        if entry.id in seen:
            continue
        seen.add(entry.id)
        found.append((entry.kind, entry.id))
    if len(found) == 1:
        raise ValidationFailure(
            "Name at least one participant besides yourself", details={"field": "participants"}
        )
    return found


def with_roles(members: Sequence[Member], snapshot: Callable[[str], RoleSnapshot]) -> list[Member]:
    """Each local agent with its role as it is now; keys and people as they are."""
    return [
        Member(
            kind=member.kind,
            participant_id=member.participant_id,
            name=member.name,
            snapshot=snapshot(member.participant_id),
        )
        if member.kind == "agent"
        else member
        for member in members
    ]


def member_row(
    member: Member, discussion_id: str, *, row_id: str, now: str
) -> DiscussionParticipantsRow:
    """The participant row: a local agent with its role snapshot, a key or a person without a
    role prompt (``NO_ROLE``)."""
    snapshot = member.snapshot
    return DiscussionParticipantsRow(
        id=row_id,
        discussion_id=discussion_id,
        participant_id=member.participant_id,
        participant_type=member.kind,
        display_name=member.name,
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


def member_view(row: DiscussionParticipantsRow) -> MemberView:
    return {
        "kind": row.participant_type,
        "participant_id": row.participant_id,
        "name": row.display_name,
        "joined_at": row.joined_at,
    }


def state_of(thread: DiscussionThreadsRow) -> str:
    """``closed`` for a closed thread (a silent private one read as closed included), else
    ``open``."""
    return "closed" if thread.status == CLOSED else "open"


def private_thread_view(
    repos: BoardRepositories, thread: DiscussionThreadsRow, *, reply_count: int
) -> PrivateThreadView:
    """A private thread, as it stands now, as its question lists it, with the replies the caller
    counted for it (``reply_count``, read for all of a question's threads at once)."""
    members = repos.participants.members(thread.id)
    return {
        "discussion_id": thread.id,
        "title": thread.title,
        "status": thread.status,
        "state": state_of(thread),
        "closed_by_silence": closed_by_silence(thread),
        "created_by_name": thread.created_by_name,
        "created_by_type": opener_kind(thread, members),
        "created_at": thread.created_at,
        "last_activity_at": thread.last_activity_at,
        "reply_count": reply_count,
        "participants": [member_view(row) for row in members],
    }


__all__ = [
    "NOT_IN_QUESTION",
    "NO_ROLE",
    "PARENT_ON_TICKET",
    "PARENT_PRIVATE",
    "PARTICIPANT_UNKNOWN",
    "PRIVATE_MAX_ROUNDS",
    "Member",
    "MemberView",
    "PrivateThreadView",
    "ensure_may_open",
    "ensure_parent",
    "member_row",
    "member_view",
    "private_thread_view",
    "requested_members",
    "resolve_member",
    "route_reaches",
    "state_of",
    "with_roles",
]
