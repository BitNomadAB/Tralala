from __future__ import annotations

from pydantic import Field

from .common import CommentText, DeclaredOutModel, Name, OutModel, StrictModel


class LabelOut(DeclaredOutModel):
    """A label (``labels.LabelEntry``)."""

    id: str
    name: str
    color: str


class LabelCreate(StrictModel):
    name: Name
    color: str = "#64748b"


class LabelUpdate(StrictModel):
    name: Name | None = None
    color: str | None = None


class ChecklistItemCreate(StrictModel):
    text: Name
    position: int | None = Field(default=None, ge=0)


class ChecklistItemUpdate(StrictModel):
    text: Name | None = None
    # The text the caller read and is replacing; required with ``text`` (``409 checklist_stale``).
    expected_text: str | None = Field(default=None, max_length=200)
    completed: bool | None = None
    position: int | None = Field(default=None, ge=0)


class ChecklistItemOut(DeclaredOutModel):
    """A checklist item (``checklists.ChecklistItemEntry``)."""

    id: str
    checklist_id: str
    text: str
    completed: bool
    position: int


class ChecklistCreate(StrictModel):
    title: Name


class ChecklistUpdate(StrictModel):
    title: Name | None = None
    # The title the caller read and is replacing; required with ``title`` (``409 checklist_stale``).
    expected_title: str | None = Field(default=None, max_length=200)


class ChecklistOut(DeclaredOutModel):
    """A checklist with its items in display order (``checklists.ChecklistEntry``)."""

    id: str
    card_id: str
    title: str
    position: int
    items: list[ChecklistItemOut] = Field(default_factory=list[ChecklistItemOut])


class CommentCreate(StrictModel):
    content: CommentText
    human_content: CommentText | None = None


class CommentOut(DeclaredOutModel):
    """A comment, who wrote it, and whether after its Loop completed
    (``comments.CommentEntry``)."""

    id: str
    card_id: str
    actor_id: str
    actor_name: str | None = None
    actor_type: str | None = None
    content: str
    human_content: str | None = None
    created_at: str
    updated_at: str
    # Written (or last edited) after the Ticket's Loop was completed, so the Loop's history
    # snapshot does not hold it as it reads now.
    after_loop_completed: bool = False


class CommentMentionOut(DeclaredOutModel):
    """A mention job: the fields ``serialize_job`` gives (``MentionJobEntry``), no other."""

    id: str
    card_id: str
    comment_id: str
    agent_id: str
    agent_name: str
    status: str
    attempts: int = 0
    # The class of a failed job's failure, never the provider's words, and its plain sentence.
    error: str | None = None
    error_reason: str | None = None
    response_comment_id: str | None = None
    tokens_used: int = 0
    # The model that answered a completed job; None before that and for a job from before it was
    # recorded.
    model: str | None = None
    role_template_id: str | None = None
    role_template_name: str | None = None
    role_source: str | None = None
    system_prompt_sha256: str | None = None
    requested_by_actor_id: str
    requested_by_type: str
    requested_by_name: str
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    can_retry: bool = False


class CardEventOut(OutModel):
    seq: int
    id: str
    card_id: str
    type: str
    payload: dict[str, object] = Field(default_factory=dict)
    actor_id: str | None = None
    actor_type: str | None = None
    actor_name: str | None = None
    created_at: str


class CardEventListOut(OutModel):
    items: list[CardEventOut]
    total: int


class ActivityOut(OutModel):
    id: str
    actor_id: str
    actor_type: str
    action: str
    entity_type: str
    entity_id: str
    request_id: str | None = None
    timestamp: str
    changes: dict[str, object] | None = None
