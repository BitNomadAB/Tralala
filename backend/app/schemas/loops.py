"""Schemas for a Loop itself: creating and changing it, and the overview of where it stands.

The enumerations a Loop's documents, plan and stages share live here, so every domain module of
a Loop reads them from one place. A Loop's documents, plan, generation runs, QA, history and
notes each have a module of their own (``loop_documents``, ``loop_plans``, ``loop_generation``,
``loop_qa``, ``loop_history``, ``loop_notes``).
"""

from __future__ import annotations

from typing import Annotated, Literal, get_args

from pydantic import Field

from .common import DeclaredOutModel, LongText, Name, OutModel, StrictModel
from .poc_decisions import PocCountsOut

DocumentKind = Literal["info", "analysis_ai", "analysis", "roadmap_ai", "roadmap"]
DOCUMENT_KINDS: tuple[str, ...] = get_args(DocumentKind)
LoopStage = Literal[
    "draft",
    "analysis_review",
    "planning",
    "roadmap_review",
    "ready",
    "in_progress",
    "replanning",
    "awaiting_qa",
    "completed",
    "cancelled",
]
# One authority per enumeration: the literals above feed both the validators and the services.
LOOP_STAGES: tuple[str, ...] = get_args(LoopStage)
ApprovalScope = Literal["analysis", "roadmap", "implementation", "qa"]
APPROVAL_SCOPES: tuple[str, ...] = get_args(ApprovalScope)
# A Ticket is a person's own work only while it says exactly ``human`` (rule 11a). Plan items and
# cards hold both sets as CHECKs (board revisions 0008 and 0037).
RequiredActor = Literal["any", "human"]
REQUIRED_ACTORS: tuple[str, ...] = get_args(RequiredActor)
ExecutionMode = Literal["normal", "pre_phase_gate"]
EXECUTION_MODES: tuple[str, ...] = get_args(ExecutionMode)
ExecutionPolicy = Literal["gated", "analysis_gate", "autopilot"]
EXECUTION_POLICIES: tuple[str, ...] = get_args(ExecutionPolicy)

ShortText = Annotated[str, Field(max_length=500)]
BodyText = Annotated[str, Field(max_length=40_000)]
# One acceptance criterion of a planned Ticket: a testable sentence, sometimes naming the columns,
# filters or refusals it covers, so it gets more room than a list item.
CRITERION_MAX_CHARS = 1_000
Criterion = Annotated[str, Field(max_length=CRITERION_MAX_CHARS)]


class LoopCreate(StrictModel):
    name: Name
    goal: LongText = ""
    column_names: list[Name] | None = Field(
        default=None,
        max_length=30,
        description="Optional column names; defaults to the board's Loop defaults",
    )
    execution_policy: ExecutionPolicy | None = Field(
        default=None,
        description=(
            "Optional execution policy; defaults to 'gated' on Strict boards and the board's "
            "default_execution_policy on Fasttrack boards"
        ),
    )


class LoopUpdate(StrictModel):
    version: int = Field(ge=1)
    name: Name | None = None
    goal: LongText | None = None
    execution_policy: ExecutionPolicy | None = None


class LoopCancel(StrictModel):
    version: int = Field(ge=1)
    reason: LongText = ""


class LoopOut(OutModel):
    id: str
    board_id: str
    name: str
    goal: str
    key: str
    key_prefix: str
    sequence: int
    stage: LoopStage
    execution_policy: ExecutionPolicy = "gated"
    version: int
    created_at: str
    updated_at: str
    archived_at: str | None = None
    cancelled_at: str | None = None
    completed_at: str | None = None
    history_id: str | None = None
    without_plan: bool = False
    documents: dict[str, object] = Field(default_factory=dict)
    plan: dict[str, object] | None = None
    qa: dict[str, object] | None = None
    progress: dict[str, object] = Field(default_factory=dict)
    warnings: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])


class LoopTicketCountsOut(DeclaredOutModel):
    """A Loop's Tickets by state and by column (``agent_tools_loops.LoopTicketCounts``)."""

    ready: int
    needs_input: int
    blocked: int
    not_done: int
    completed: int
    total: int
    needs_person: int
    awaiting_confirmation: int
    by_column: dict[str, int]


type PersonActionOut = Literal[
    "approve_analysis",
    "approve_roadmap",
    "clear_wait",
    "confirm_ticket",
    "accept_work",
    "close_loop",
    "review_qa",
]


class LoopSummaryOut(DeclaredOutModel):
    """One Loop as its summary row answers it (``agent_tools_loops.LoopSummaryRow``)."""

    id: str
    key: str
    name: str
    goal: str
    stage: str
    execution_policy: str
    without_plan: bool
    next: str
    waiting_on: Literal["person", "agent", "anyone", "nobody"]
    decision_link: str | None
    person_action: PersonActionOut | None = Field(
        description="The decision a person takes next in the Loop, or null when the next step is "
        "no person's decision"
    )
    can_quick_close: bool = Field(
        description="True when that decision closes the Loop at once, with no QA, as the server "
        "accepts it: every Ticket is done, on a board in use, and the Loop runs without a plan or "
        "its board is Fasttrack"
    )
    execution_allowed: bool
    tickets: LoopTicketCountsOut
    documents: dict[str, str]
    poc_decisions: PocCountsOut


class UnreportedTicketOut(DeclaredOutModel):
    """A Ticket the calling key took and has not reported on since
    (``agent_tools_reports.UnreportedRow``)."""

    id: str
    key: str | None
    title: str
    loop: str
    taken_at: str


class LoopSummariesOut(DeclaredOutModel):
    """Where each Loop of a board stands (``agent_tools_loops.LoopSummariesEntry``)."""

    board_id: str
    workflow_mode: str
    default_execution_policy: str
    loops: list[LoopSummaryOut]
    count: int
    unreported: list[UnreportedTicketOut]
    next_step: str


class LoopContextOut(OutModel):
    loop_id: str
    loop_key: str
    loop_name: str
    stage: str
    documents: dict[str, object]
    plan: dict[str, object] | None = None
    tickets: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    schemas: dict[str, object] = Field(default_factory=dict)
