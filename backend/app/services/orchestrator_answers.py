"""What a participant's turn in a discussion round is kept as: its answer's stored form, its
message and vote rows and the payloads of their events, and the entry of one that could not
answer."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from ..db.generated.board import (
    DiscussionMessagesRow,
    DiscussionParticipantsRow,
    DiscussionVotesRow,
)
from ..repositories.board import BoardRepositories
from .discussion_answers import ROUND_INSTRUCTIONS_VERSION, DiscussionAnswer
from .discussion_ask import COULD_NOT_ANSWER, Asked
from .discussion_routes import Routing
from .discussion_rows import agent_message_row
from .events import AGENT_FAILED, MESSAGE_CREATED, VOTE_RECORDED, Event, EventService
from .orchestrator_round import RoundStep, Tally, turn_identity


def record_round_event(
    events: EventService | None,
    repos: BoardRepositories,
    discussion_id: str,
    type: str,
    payload: Mapping[str, object],
) -> Event | None:
    if events is None:
        return None
    return events.record(repos, discussion_id=discussion_id, type=type, payload=payload)


def content_hash(value: str) -> str:
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def stored_form(
    structured: DiscussionAnswer, routing: Routing | None, build: str
) -> dict[str, object]:
    """The answer as its message keeps it: its structure, the words the participant was told to
    answer in, the build that told it and, for a role, what it said about the route."""
    stored: dict[str, object] = dict(structured)
    # The words the participant was told to answer in, and the build that told it.
    stored["instructions_version"] = ROUND_INSTRUCTIONS_VERSION
    stored["build"] = build
    if routing is not None:
        stored["routing"] = routing
    return stored


@dataclass(frozen=True, slots=True)
class KeptAnswer:
    """A participant's answer as the round keeps it: who answered in which round, what it
    answered and how long its call took, its stored form, its route, its digest and when."""

    step: RoundStep
    participant: DiscussionParticipantsRow
    asked: Asked
    duration_ms: int
    stored: dict[str, object]
    routing: Routing | None
    digest: str
    now: str


def keep_message(
    repos: BoardRepositories,
    kept: KeptAnswer,
    tally: Tally,
    *,
    new_id: Callable[[], str],
    events: EventService | None,
) -> tuple[Event | None, Event | None]:
    """The answer's message and, when its position changed, its vote, with their events;
    neither for an answer that repeats the participant's last text."""
    discussion_id = kept.step.thread.id
    previous = repos.messages.last_digest(discussion_id, kept.participant.participant_id)
    if previous is not None and previous == kept.digest:
        tally.repeats += 1
        return None, None
    message_id = new_id()
    repos.messages.add(answer_message_row(kept, message_id))
    message_event = record_round_event(
        events, repos, discussion_id, MESSAGE_CREATED, answer_message_payload(kept, message_id)
    )
    vote_event = _keep_vote(repos, kept, new_id=new_id, events=events)
    tally.answers += 1
    return message_event, vote_event


def _keep_vote(
    repos: BoardRepositories,
    kept: KeptAnswer,
    *,
    new_id: Callable[[], str],
    events: EventService | None,
) -> Event | None:
    """The participant's vote and its event, when its position differs from its last one."""
    discussion_id = kept.step.thread.id
    previous_position = repos.votes.latest_position(discussion_id, kept.participant.participant_id)
    if previous_position == kept.asked["answer"]["position"]:
        return None
    repos.votes.add(vote_row(kept, new_id()))
    return record_round_event(events, repos, discussion_id, VOTE_RECORDED, vote_payload(kept))


def answer_message_row(kept: KeptAnswer, message_id: str) -> DiscussionMessagesRow:
    participant = kept.participant
    return agent_message_row(
        message_id=message_id,
        discussion_id=kept.step.thread.id,
        participant_id=participant.participant_id,
        name=participant.display_name,
        role=participant.role_template_name,
        content=kept.asked["content"],
        status="posted",
        model=kept.asked["model"],
        round_number=kept.step.round_number,
        content_sha256=kept.digest,
        answer_json=json.dumps(kept.stored),
        now=kept.now,
    )


def answer_message_payload(kept: KeptAnswer, message_id: str) -> dict[str, object]:
    participant, structured = kept.participant, kept.asked["answer"]
    return {
        "message_id": message_id,
        "author_actor_id": participant.participant_id,
        "author_type": "agent",
        "author_name": participant.display_name,
        "author_role": participant.role_template_name,
        "round_number": kept.step.round_number,
        "model": kept.asked["model"],
        "position": structured["position"],
        "answer": structured,
        "routing": kept.routing,
        "content": kept.asked["content"],
    }


def vote_row(kept: KeptAnswer, vote_id: str) -> DiscussionVotesRow:
    structured = kept.asked["answer"]
    return DiscussionVotesRow(
        id=vote_id,
        discussion_id=kept.step.thread.id,
        participant_id=kept.participant.participant_id,
        position=structured["position"],
        justification=structured["recommendation"] or "Answered in prose only.",
        created_at=kept.now,
        round_number=kept.step.round_number,
    )


def vote_payload(kept: KeptAnswer) -> dict[str, object]:
    return {
        "participant_id": kept.participant.participant_id,
        "agent": kept.participant.display_name,
        "position": kept.asked["answer"]["position"],
        "round_number": kept.step.round_number,
    }


def completed_payload(kept: KeptAnswer, *, duplicate: bool) -> dict[str, object]:
    """What the participant's turn came to: its position, the answer's format, the repairs it
    took, its tokens, whether it repeated the last text and how long the call took."""
    structured = kept.asked["answer"]
    return {
        **turn_identity(kept.step, kept.participant),
        "position": structured["position"],
        "format": structured["format"],
        "repairs": kept.asked["repairs"],
        "tokens": kept.asked["tokens"],
        "duplicate": duplicate,
        "duration_ms": kept.duration_ms,
    }


@dataclass(frozen=True, slots=True)
class FailedTurn:
    """A participant that could not answer: its round and who it is, as its events name it, the
    class of the failure, how long the call took, and the entry the thread keeps for it."""

    step: RoundStep
    participant: DiscussionParticipantsRow
    identity: Mapping[str, object]
    kind: str
    duration_ms: int
    message_id: str
    content: str
    now: str


def record_failure(
    repos: BoardRepositories, failed: FailedTurn, events: EventService | None
) -> tuple[Event | None, Event | None]:
    """The entry that says the participant could not answer, with its event and the
    ``agent_failed`` event."""
    step, participant = failed.step, failed.participant
    discussion_id = step.thread.id
    message_id, content = failed.message_id, failed.content
    repos.messages.add(could_not_answer_row(step, participant, message_id, content, failed.now))
    message_event = record_round_event(
        events,
        repos,
        discussion_id,
        MESSAGE_CREATED,
        could_not_answer_payload(step, participant, message_id, content),
    )
    failed_event = record_round_event(
        events,
        repos,
        discussion_id,
        AGENT_FAILED,
        {**failed.identity, "error": failed.kind, "duration_ms": failed.duration_ms},
    )
    return message_event, failed_event


def could_not_answer_row(
    step: RoundStep,
    participant: DiscussionParticipantsRow,
    message_id: str,
    content: str,
    now: str,
) -> DiscussionMessagesRow:
    """The entry under a participant's name that says it could not answer: no answer, no model
    and no digest."""
    return agent_message_row(
        message_id=message_id,
        discussion_id=step.thread.id,
        participant_id=participant.participant_id,
        name=participant.display_name,
        role=participant.role_template_name,
        content=content,
        status=COULD_NOT_ANSWER,
        model=None,
        round_number=step.round_number,
        content_sha256=None,
        answer_json="{}",
        now=now,
    )


def could_not_answer_payload(
    step: RoundStep, participant: DiscussionParticipantsRow, message_id: str, content: str
) -> dict[str, object]:
    return {
        "message_id": message_id,
        "author_actor_id": participant.participant_id,
        "author_type": "agent",
        "author_name": participant.display_name,
        "author_role": participant.role_template_name,
        "round_number": step.round_number,
        "status": COULD_NOT_ANSWER,
        "content": content,
    }
