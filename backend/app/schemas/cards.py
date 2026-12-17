from __future__ import annotations

from typing import Annotated, ClassVar, Literal, Self, get_args

from pydantic import Field, StringConstraints, field_validator, model_validator

from ..core.dates import normalize_timestamp
from .common import (
    DeclaredOutModel,
    DeclaredSparseOutModel,
    FaceList,
    FaceText,
    Id,
    LongText,
    Name,
    Priority,
    StrictModel,
    Summary,
)
from .subresources import ChecklistOut, CommentOut, LabelOut

# What a Ticket is: a card a person or a key made, one a published plan made, or a QA task. The
# progress counts take a Ticket by it; board revision 0037 holds the same set as a CHECK.
CardKind = Literal["manual", "ticket", "qa"]
CARD_KINDS: tuple[str, ...] = get_args(CardKind)
# Where a Ticket's work is done: it describes the work and assigns nothing. ``unknown`` is what
# every Ticket created before the field existed reads, so nothing old claims what nobody said.
Workplace = Literal["codebase", "outside", "unknown"]
WORKPLACES: tuple[str, ...] = get_args(Workplace)
# What a Ticket waits for; ``access`` is a system, key, account, setting or machine, ``third_party``
# a supplier, a customer, a lawyer and the like.
WaitingFor = Literal["nothing", "decision", "information", "access", "third_party"]
WAITING_FOR: tuple[str, ...] = get_args(WaitingFor)
# A wait someone sets: every value but ``nothing``.
Wait = Literal["decision", "information", "access", "third_party"]
WAITS: tuple[str, ...] = get_args(Wait)
WAITING_REASON_CHARS = 500
WaitingReason = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=WAITING_REASON_CHARS)
]
# The stop-list line a wait names, by its text or its 1-based number (``services/loop_stops.py``).
WAITING_STOP_CHARS = 140
WaitingStop = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=WAITING_STOP_CHARS)
]


# The face for people on a create or an edit: each field is optional, and when any is given the
# whole face (the summary included) is held to its template (``services/ticket_face.py``).


class FaceFields(StrictModel):
    """The face's fields besides the summary, each optional (``None`` leaves it as it is)."""

    why: FaceText | None = None
    if_skipped: FaceText | None = None
    pros: FaceList | None = None
    cons: FaceList | None = None
    steps: FaceList | None = None

    def face_given(self) -> bool:
        """True when the request gives any face field."""
        return any(
            value is not None
            for value in (self.why, self.if_skipped, self.pros, self.cons, self.steps)
        )


def wait_needs_reason(waiting_for: str, reason: str) -> None:
    """A wait says why; waiting for nothing has no reason."""
    if waiting_for != "nothing" and not reason:
        raise ValueError("waiting_reason is required when waiting_for is not nothing")
    if waiting_for == "nothing" and reason:
        raise ValueError("waiting_reason is only given with a wait")


class CardCreate(FaceFields):
    list_id: Id
    title: Name
    description: LongText = ""
    summary: Summary = Field(
        default="", description="What the Ticket means in at most 20 plain words (plain text)"
    )
    priority: Priority = "none"
    due_at: str | None = None
    labels: list[str] = Field(default_factory=list, max_length=20)
    workplace: Workplace = Field(
        default="unknown",
        description="Where the work is done: codebase, outside or unknown; it assigns nothing",
    )
    waiting_for: WaitingFor = Field(
        default="nothing", description="nothing, decision, information, access or third_party"
    )
    waiting_reason: WaitingReason = Field(
        default="", description="Why it waits; required with a wait"
    )

    @field_validator("due_at", mode="after")
    @classmethod
    def _normalize_due_at(cls, value: str | None) -> str | None:
        return normalize_timestamp(value)

    @model_validator(mode="after")
    def _reason(self) -> Self:
        wait_needs_reason(self.waiting_for, self.waiting_reason)
        return self


class TicketWorkplaceUpdate(StrictModel):
    """Where a Ticket's work is done; it describes the work, so ``cards:write`` may change it."""

    version: int = Field(ge=1, description="Expected current version for optimistic concurrency")
    workplace: Workplace


class TicketWaitSet(StrictModel):
    """A wait on a Ticket with its reason: what has to be answered before the work goes on."""

    version: int = Field(ge=1, description="Expected current version for optimistic concurrency")
    waiting_for: Wait
    reason: WaitingReason = Field(min_length=1, description="What is needed, at most 500 chars")
    stop: WaitingStop | None = Field(
        default=None,
        description=(
            "Optional: the line of the Loop's stop list the wait is for, by its text or its "
            "number; without it the wait names no stop"
        ),
    )


class TicketReturnCreate(StrictModel):
    """A person sends the Ticket in the review column back, saying why. The reason is required and
    holds at most 2 000 characters once trimmed (the service's rule:
    ``services/ticket_returns.py``)."""

    version: int = Field(ge=1, description="Expected current version for optimistic concurrency")
    reason: LongText = Field(description="Why the work is sent back, in the person's own words")


class TicketWaitClear(StrictModel):
    """Clearing a wait is a person's act."""

    version: int = Field(ge=1, description="Expected current version for optimistic concurrency")
    stop: WaitingStop | None = Field(
        default=None,
        description=(
            "The stop-list line the wait names, by its text. A decision through a Fasttrack key "
            "must give it when the wait names a stop (409 stop_not_named otherwise), so the "
            "record says which stop was passed; a signed-in person may leave it out"
        ),
    )


class CardUpdate(FaceFields):
    version: int = Field(ge=1, description="Expected current version for optimistic concurrency")
    title: Name | None = None
    description: LongText | None = None
    summary: Summary | None = Field(
        default=None, description="Replace the summary; an empty string removes it"
    )
    priority: Priority | None = None
    due_at: str | None = None
    clear_due_at: bool = False
    completed: bool | None = None
    labels: list[str] | None = Field(default=None, max_length=20)
    assignee_actor_id: Id | None = Field(
        default=None, description="Human actor id or enabled agent id"
    )
    clear_assignee: bool = False

    @field_validator("due_at", mode="after")
    @classmethod
    def _normalize_due_at(cls, value: str | None) -> str | None:
        return normalize_timestamp(value)


class CardMove(StrictModel):
    version: int = Field(ge=1)
    list_id: Id
    position: int = Field(ge=0, description="Target index within the destination list")


class BulkCardCreate(StrictModel):
    cards: list[CardCreate] = Field(min_length=1, max_length=100)


class TicketFaceOut(DeclaredOutModel):
    """The face for people: the summary, why, if skipped, for and against, the steps
    (``ticket_face.FaceView``)."""

    summary: str
    why: str
    if_skipped: str
    pros: list[str]
    cons: list[str]
    steps: list[str]


class TicketReturnedOut(DeclaredOutModel):
    """A Ticket's open return: why a person sent the work back from the review column, who and
    when (``cards_views.ReturnedView``)."""

    reason: str
    actor_name: str
    created_at: str


class BlockerOut(DeclaredSparseOutModel):
    """Why a Ticket cannot start (``plan_views.Blocker``): an incomplete Phase, Ticket or gate.
    A Phase names its ``name``, a Ticket its ``key`` and ``title``; each is answered only when the
    blocker carries it."""

    given_only: ClassVar[frozenset[str]] = frozenset({"phase_number", "name", "key", "title"})

    type: str
    id: str
    reason: str
    phase_number: int | None = None
    name: str | None = None
    key: str | None = None
    title: str | None = None


class ConfirmationOut(DeclaredOutModel):
    """A human-only Ticket a person has not confirmed yet (``plan_views.Confirmation``)."""

    id: str
    key: str
    title: str


class TicketFieldsOut(DeclaredSparseOutModel):
    """What every answer about a Ticket carries: its row (``cards_views.CardRecord``), its
    labels and counts and its readiness. A list that leaves the readiness out answers its
    defaults, as it always has."""

    id: str
    board_id: str
    loop_id: str
    list_id: str
    title: str
    description: str
    summary: str = ""
    summary_source: str = Field(default="", description="plan, person, agent; empty without one")
    summary_stale: bool = Field(
        default=False, description="The title or description changed after the summary was written"
    )
    face: TicketFaceOut | None = Field(
        default=None, description="The face for people; null for a Ticket written without one"
    )
    position: int
    priority: Priority
    due_at: str | None = None
    completed_at: str | None = None
    assignee_actor_id: str | None = None
    assignee_type: str | None = None
    assignee_name: str | None = None
    assigned_at: str | None = None
    assigned_by_actor_id: str | None = None
    created_at: str
    updated_at: str
    archived_at: str | None = None
    version: int
    labels: list[LabelOut] = Field(default_factory=list[LabelOut])
    checklist_total: int = 0
    checklist_completed: int = 0
    comment_count: int = 0
    ticket_key: str | None = None
    kind: str = "manual"
    phase_id: str | None = None
    phase_number: int | None = None
    required_actor: str = "any"
    execution_mode: str = "normal"
    human_action_required: bool = False
    human_action_reason: str = ""
    human_instructions: str = ""
    human_confirmed_at: str | None = None
    human_confirmed_by_actor_id: str | None = None
    acceptance_criteria: list[str] = Field(default_factory=list)
    expected_evidence: list[str] = Field(default_factory=list)
    ready: bool = True
    blockers: list[BlockerOut] = Field(default_factory=list[BlockerOut])
    downstream_phase_numbers: list[int] = Field(default_factory=list[int])
    plan_item_id: str | None = None
    plan_revision_id: str | None = None
    workplace: Workplace = "unknown"
    waiting_for: WaitingFor = "nothing"
    waiting_reason: str = ""
    waiting_set_at: str | None = None
    waiting_set_by: str | None = None
    waiting_stop: str | None = Field(
        default=None, description="The stop-list line the wait names; null for none"
    )
    state: str | None = Field(
        default=None,
        description=(
            "ready, needs_input or blocked, or not_done when the Loop was completed or cancelled "
            "before the Ticket was done; computed on every read, null once completed"
        ),
    )
    needs_person: bool = Field(
        default=False, description="needs_input, or ready with human_action_required"
    )
    unreported_since: str | None = Field(
        default=None,
        description=(
            "When a key (an API token) took the Ticket and has not reported on it since (a "
            "comment, a wait or a completion): the earliest such key's first move, ISO 8601 UTC; "
            "null otherwise and for a person's move. Computed on every read, never stored"
        ),
    )
    returned: TicketReturnedOut | None = Field(
        default=None,
        description=(
            "The open return: a person sent the work back from the review column with this "
            "reason and it was not completed since; null otherwise"
        ),
    )
    read_only: bool = Field(
        default=False,
        description=(
            "The Ticket takes no change: its board is not in use, or its Loop is completed, "
            "cancelled or archived. Answered by a Loop's Ticket reads and writes"
        ),
    )
    can_comment: bool = Field(
        default=True,
        description=(
            "The Ticket takes a comment: its board is in use, whatever its Loop's state, so a "
            "read-only Ticket may still take one. Answered by a Loop's Ticket reads and writes"
        ),
    )


class CardOut(TicketFieldsOut):
    """A Ticket (``cards_views.CardEntry``): its fields, whether it awaits a person's
    confirmation and of what, and, when the request asks for them (``?include=``), its
    checklists and comments."""

    given_only: ClassVar[frozenset[str]] = frozenset({"checklists", "comments"})

    awaiting_confirmation: bool = False
    confirmations: list[ConfirmationOut] = Field(default_factory=list[ConfirmationOut])
    checklists: list[ChecklistOut] | None = None
    comments: list[CommentOut] | None = None


class BoardTicketOut(TicketFieldsOut):
    """Aggregate Board read (``cards_views.BoardTicketEntry``); each item names the Loop that
    owns the Ticket."""

    loop_key: str | None = None
    loop_name: str | None = None
    loop_stage: str | None = None


class SearchHitOut(TicketFieldsOut):
    """A Ticket a search found (``search.SearchHit``), with its Loop; the search across boards
    adds the board's name."""

    given_only: ClassVar[frozenset[str]] = frozenset({"board_name"})

    loop_key: str
    loop_name: str
    board_name: str | None = None


class BulkFailureOut(DeclaredOutModel):
    """A Ticket of a bulk create that was not created (``cards_views.BulkFailure``)."""

    index: int
    code: str
    message: str


class BulkCreateResult(DeclaredOutModel):
    """What a bulk create answers (``cards_views.BulkResult``)."""

    created: list[CardOut]
    failed: list[BulkFailureOut]
