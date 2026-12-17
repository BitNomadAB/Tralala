"""A mention job as the API answers it, field by field, and the role snapshot it was queued with,
which never leaves the board whole."""

from __future__ import annotations

import json
from typing import TypedDict, TypeGuard

from ..db.generated.board import CommentMentionJobsRow
from .failure_kinds import reader_kind, reason_words


class MentionJobEntry(TypedDict):
    """A job as the API answers it: the fields ``CommentMentionOut`` declares, taken one by one,
    never the whole row. The role it ran with is answered by name and digest; the role snapshot,
    which may hold an agent's private prompt override, never leaves the board."""

    id: str
    card_id: str
    comment_id: str
    agent_id: str
    agent_name: str
    status: str
    attempts: int
    # The class of a failed job's failure, never the provider's words, and its plain sentence.
    error: str | None
    error_reason: str | None
    response_comment_id: str | None
    tokens_used: int
    # The model that answered a completed job; None before that and for a job from before it was
    # recorded.
    model: str | None
    role_template_id: str | None
    role_template_name: str | None
    role_source: str | None
    system_prompt_sha256: str | None
    requested_by_actor_id: str
    requested_by_type: str
    requested_by_name: str
    created_at: str
    started_at: str | None
    finished_at: str | None
    # Whether a person may retry it.
    can_retry: bool


def _is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def role_snapshot(job: CommentMentionJobsRow) -> dict[str, object]:
    """The role the job was queued with; an unreadable snapshot reads as none."""
    try:
        snapshot: object = json.loads(job.role_snapshot_json or "{}")
    except ValueError:
        return {}
    return snapshot if _is_object(snapshot) else {}


def _text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def serialize_job(job: CommentMentionJobsRow) -> MentionJobEntry:
    """A job as the API answers it: the declared fields, taken one by one. A job stored before the
    rule may hold the call's own error: it answers its class, and the plain words a person reads
    for it."""
    snapshot = role_snapshot(job)
    return {
        "id": job.id,
        "card_id": job.card_id,
        "comment_id": job.comment_id,
        "agent_id": job.agent_id,
        "agent_name": job.agent_name,
        "status": job.status,
        "attempts": job.attempts,
        "error": None if job.error is None else reader_kind(job.error),
        "error_reason": None if job.error is None else reason_words(job.error),
        "response_comment_id": job.response_comment_id,
        "tokens_used": job.tokens_used,
        "model": job.model,
        "role_template_id": _text_or_none(snapshot.get("role_template_id")),
        "role_template_name": _text_or_none(snapshot.get("role_template_name")),
        "role_source": _text_or_none(snapshot.get("role_source")),
        "system_prompt_sha256": _text_or_none(snapshot.get("system_prompt_sha256")),
        "requested_by_actor_id": job.requested_by_actor_id,
        "requested_by_type": job.requested_by_type,
        "requested_by_name": job.requested_by_name,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "can_retry": job.status == "failed" and not job.response_comment_id,
    }
