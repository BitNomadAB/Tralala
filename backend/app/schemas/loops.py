"""Schemas for Loop planning, delivery, QA and history.

Machine-oriented payloads are strict: unknown fields are rejected and the structured plan is the
authoritative representation. Human-facing Markdown is rendered by the server from validated
structures, so a model cannot invent, omit or reorder work only in the summary view.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self, get_args

from pydantic import Field, JsonValue, field_validator, model_validator

from .briefs import HumanBrief, RoadmapBrief
from .cards import WaitingFor, WaitingReason, Workplace, wait_needs_reason
from .common import (
    DeclaredOutModel,
    FaceList,
    FaceText,
    Id,
    LongText,
    Name,
    OutModel,
    Priority,
    StrictModel,
    Summary,
)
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

# --- Loop ownership ---------------------------------------------------------------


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


# --- Documents --------------------------------------------------------------------


class InfoRevisionWrite(StrictModel):
    content: BodyText
    note: ShortText = ""
    expected_revision_id: Id | None = Field(
        default=None,
        description=(
            "Current Info revision the author edited from; a mismatch returns document_stale. "
            "A signed-in person sends it once Info has a revision; a key may leave it out"
        ),
    )


class AnalysisFinding(StrictModel):
    id: Annotated[str, Field(min_length=1, max_length=40)]
    title: ShortText
    category: Literal[
        "reuse", "change", "risk", "blocker", "decision", "legal", "security", "question"
    ]
    technical_detail: BodyText
    plain_language: ShortText
    evidence: BodyText = ""
    sources: list[ShortText] = Field(default_factory=list, max_length=30)


class AnalysisPayload(StrictModel):
    schema_version: int = Field(default=1, ge=1, le=1)
    outcome: ShortText
    scope: list[ShortText] = Field(default_factory=list, max_length=30)
    non_goals: list[ShortText] = Field(default_factory=list, max_length=30)
    findings: list[AnalysisFinding] = Field(default_factory=list[AnalysisFinding], max_length=100)
    assumptions: list[ShortText] = Field(default_factory=list, max_length=50)
    open_questions: list[ShortText] = Field(default_factory=list, max_length=50)
    options: list[ShortText] = Field(default_factory=list, max_length=20)
    recommendation: BodyText = ""
    verification: list[ShortText] = Field(default_factory=list, max_length=30)
    sources: list[ShortText] = Field(default_factory=list, max_length=50)
    repository_revision: Annotated[str, Field(max_length=120)] = ""

    @field_validator("findings")
    @classmethod
    def _unique_finding_ids(cls, value: list[AnalysisFinding]) -> list[AnalysisFinding]:
        seen: set[str] = set()
        for finding in value:
            if finding.id in seen:
                raise ValueError(f"duplicate finding id: {finding.id}")
            seen.add(finding.id)
        return value


class PlanTicket(StrictModel):
    id: Id
    title: Name
    objective: LongText = ""
    instructions: LongText = ""
    required_actor: RequiredActor = "any"
    execution_mode: ExecutionMode = "normal"
    prerequisite_phase_ids: list[Id] = Field(default_factory=list, max_length=50)
    prerequisite_ticket_ids: list[Id] = Field(default_factory=list, max_length=50)
    acceptance_criteria: list[Criterion] = Field(default_factory=list, max_length=30)
    expected_evidence: list[ShortText] = Field(default_factory=list, max_length=30)
    human_action_reason: LongText = ""
    human_instructions: LongText = ""
    note: LongText = ""
    priority: Priority = "none"
    # Where the work is done and what it waits for describe the work and assign nothing.
    workplace: Workplace = Field(default="unknown", description="codebase, outside or unknown")
    waiting_for: WaitingFor = Field(
        default="nothing",
        description=(
            "nothing, decision, information, access or third_party; a wait only for a stop on "
            "the Loop's stop list"
        ),
    )
    waiting_reason: WaitingReason = Field(default="", description="What is needed, with a wait")
    labels: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=10,
        description="Area labels, by the names the board has (context.labels)",
    )
    # The face for people, last so it is written with the whole Ticket before it (read by name, so
    # a plan stored with the summary earlier parses); its rules are ``services/ticket_face.py``'s.
    summary: Summary = Field(
        default="",
        description=(
            "What the Ticket means in at most 20 plain words, for a list of Tickets and the "
            "first line of its face for people; no file paths or code"
        ),
    )
    why: FaceText = Field(default="", description="Face: why it is needed, at most 3 sentences")
    if_skipped: FaceText = Field(default="", description="Face: if we skip it, at most 3 sentences")
    pros: FaceList = Field(default_factory=list, description="Face: at most 3 points for")
    cons: FaceList = Field(default_factory=list, description="Face: at most 3 points against")
    steps: FaceList = Field(
        default_factory=list,
        description="Face: 1 to 5 steps saying what changes for the person; split a longer Ticket",
    )

    @field_validator("human_action_reason", "human_instructions")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def _reason(self) -> Self:
        wait_needs_reason(self.waiting_for, self.waiting_reason)
        return self


class PlanPhase(StrictModel):
    id: Id
    number: int = Field(ge=1, le=99)
    name: Name
    objective: LongText = ""
    entry_conditions: list[ShortText] = Field(default_factory=list, max_length=30)
    exit_conditions: list[ShortText] = Field(default_factory=list, max_length=30)
    prerequisite_phase_ids: list[Id] = Field(default_factory=list, max_length=50)
    prerequisite_ticket_ids: list[Id] = Field(default_factory=list, max_length=50)
    narrative: LongText = ""
    tickets: list[PlanTicket] = Field(default_factory=list[PlanTicket], max_length=100)


class PlanPayload(StrictModel):
    """A structured RoadMapAI payload. Ticket keys and Loop references are added by the server."""

    schema_version: int = Field(default=1, ge=1, le=1)
    summary: LongText = ""
    phases: list[PlanPhase] = Field(min_length=1, max_length=30)


class CandidateSubmission(StrictModel):
    kind: Literal["analysis", "roadmap"]
    analysis: AnalysisPayload | None = None
    plan: PlanPayload | None = None
    # The human view the candidate brings: stored with it (no board agent writes one), held to the
    # same coverage and text rules as any brief.
    analysis_brief: HumanBrief | None = None
    roadmap_brief: RoadmapBrief | None = None
    source_info_revision_id: Id | None = None
    source_analysis_ai_revision_id: Id | None = None
    source_analysis_revision_id: Id | None = None
    expected_info_revision_id: Id | None = Field(
        default=None, description="Current Info revision the candidate was written from"
    )
    expected_analysis_revision_id: Id | None = Field(
        default=None,
        description="Current technical analysis (analysis_ai) revision a RoadMap was written from",
    )
    provenance: dict[str, object] = Field(default_factory=dict)

    @field_validator("provenance")
    @classmethod
    def _bounded_provenance(cls, value: dict[str, object]) -> dict[str, object]:
        if len(value) > 20:
            raise ValueError("provenance accepts at most 20 entries")
        return value


class DocumentOut(OutModel):
    loop_id: str
    kind: str
    state: str
    current_revision_id: str | None = None
    current_revision_number: int | None = None
    current_content: str | None = None
    current_payload: dict[str, object] | None = None
    current_created_at: str | None = None
    current_provenance: dict[str, object] = Field(default_factory=dict)
    approved_revision_id: str | None = None
    approved_revision_number: int | None = None
    approved_content: str | None = None
    source_revisions: dict[str, object] = Field(default_factory=dict)
    stale: bool = False
    stale_reasons: list[str] = Field(default_factory=list)
    revisions: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    generation_available: bool = True
    render: list[str] = Field(default_factory=list)


class DocumentListOut(OutModel):
    loop_id: str
    loop_version: int
    documents: dict[str, DocumentOut]
    approvals: dict[str, dict[str, object] | None] = Field(default_factory=dict)


class ApprovalRequest(StrictModel):
    decision: Literal["approved", "changes_requested"]
    version: int = Field(ge=1)
    revisions: dict[str, Id] = Field(
        default_factory=dict,
        description="Exact revisions the reviewer saw, keyed by document kind",
    )
    feedback: LongText = ""


class ApprovalOut(OutModel):
    id: str
    loop_id: str
    scope: str
    decision: str
    reviewer_actor_id: str
    reviewer_name: str
    feedback: str = ""
    revisions: dict[str, object] = Field(default_factory=dict)
    created_at: str
    superseded_at: str | None = None


class ScopeResetRequest(StrictModel):
    version: int = Field(ge=1)


class ScopeResetOut(OutModel):
    scope: str
    approval_id: str | None = None
    cleared: list[str] = Field(default_factory=list)
    version: int


# --- Publication ------------------------------------------------------------------

class PlanItemOut(OutModel):
    id: str
    key: str
    title: str
    phase_id: str
    phase_number: int
    objective: str = ""
    instructions: str = ""
    required_actor: str
    execution_mode: str
    acceptance_criteria: list[str] = Field(default_factory=list)
    expected_evidence: list[str] = Field(default_factory=list)
    human_action_reason: str = ""
    human_instructions: str = ""
    prerequisite_ticket_ids: list[str] = Field(default_factory=list)
    prerequisite_phase_ids: list[str] = Field(default_factory=list)
    card_id: str | None = None
    completed_at: str | None = None
    ready: bool = True
    blockers: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    human_action_required: bool = False
    workplace: str = "unknown"
    waiting_for: str = "nothing"
    state: str | None = Field(
        default=None,
        description=(
            "ready, needs_input or blocked, or not_done once the Loop is closed; null once "
            "completed"
        ),
    )


class PhaseOut(OutModel):
    id: str
    number: int
    name: str
    objective: str = ""
    entry_conditions: list[str] = Field(default_factory=list)
    exit_conditions: list[str] = Field(default_factory=list)
    prerequisite_phase_ids: list[str] = Field(default_factory=list)
    prerequisite_ticket_ids: list[str] = Field(default_factory=list)
    seat: str = "pending"
    blocked_by: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    tickets: list[PlanItemOut] = Field(default_factory=list[PlanItemOut])


class PlanOut(OutModel):
    loop_id: str
    plan_id: str | None = None
    revision_number: int | None = None
    status: str = "none"
    activated_at: str | None = None
    approved_at: str | None = None
    phases: list[PhaseOut] = Field(default_factory=list[PhaseOut])
    warnings: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])


class UnplannedTicketOut(OutModel):
    id: str
    key: str | None = None
    title: str
    completed_at: str | None = None
    archived_at: str | None = None
    workplace: str = "unknown"
    waiting_for: str = "nothing"
    state: str | None = None


class OpenDeliveryTicketOut(OutModel):
    id: str
    ticket_key: str | None = None
    title: str
    completed_at: str | None = None
    archived_at: str | None = None


class ReadinessOut(OutModel):
    loop_id: str
    stage: LoopStage
    execution_allowed: bool
    blocked_reason: dict[str, object] | None = None
    items: list[PlanItemOut] = Field(default_factory=list[PlanItemOut])
    phases: list[PhaseOut] = Field(default_factory=list[PhaseOut])
    unplanned: list[UnplannedTicketOut] = Field(
        default_factory=list["UnplannedTicketOut"],
        description=(
            "Tickets added by hand: outside the plan while it executes, where they never block, "
            "or every Ticket of a Loop without a plan, which is its work"
        ),
    )
    open_delivery: list[OpenDeliveryTicketOut] = Field(
        default_factory=list["OpenDeliveryTicketOut"],
        description=(
            "Tickets a plan published that are not completed, or in a Loop without a plan its "
            "Tickets that are neither completed nor archived; accepting the implementation "
            "(which closes a Loop without a plan) is refused while there is one, unless a person "
            "accepts it without them"
        ),
    )


class HumanConfirmation(StrictModel):
    version: int = Field(ge=1)
    note: ShortText = ""
    evidence: BodyText = ""


class BulkHumanConfirmation(StrictModel):
    note: ShortText = ""
    evidence: BodyText = ""
    card_ids: list[Id] | None = Field(
        default=None,
        max_length=1000,
        description=(
            "The ids of the Tickets the person saw and confirms. Only these are confirmed; a "
            "ready Ticket that is not named is left and reported under not_named, and an id that "
            "is no longer an open Ticket of a person's is refused with 409 tickets_changed. "
            "Required for a decision through a Fasttrack key; without it a signed-in person "
            "confirms every ready Ticket"
        ),
    )
    versions: dict[Id, int] | None = Field(
        default=None,
        max_length=1000,
        description=(
            "The version of each named Ticket as the person saw it, by its id. A named Ticket "
            "whose version is another one now is refused with 409 tickets_changed, so a Ticket "
            "changed after the person looked is not confirmed. Required for a decision through "
            "a Fasttrack key, with a version for every id in card_ids"
        ),
    )


class BulkHumanConfirmationItem(OutModel):
    id: str
    ticket_key: str | None = None
    title: str


class BulkHumanBlockedItem(OutModel):
    id: str
    ticket_key: str | None = None
    title: str
    reason: str
    blockers: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])


class BulkHumanConfirmationOut(OutModel):
    confirmed_count: int
    confirmed: list[BulkHumanConfirmationItem] = Field(
        default_factory=list[BulkHumanConfirmationItem]
    )
    blocked: list[BulkHumanBlockedItem] = Field(default_factory=list[BulkHumanBlockedItem])
    not_named: list[BulkHumanConfirmationItem] = Field(
        default_factory=list[BulkHumanConfirmationItem],
        description="Open Tickets of a person's that the call did not name, left as they were",
    )


# --- Generation -------------------------------------------------------------------

class GenerationRequest(StrictModel):
    # analysis_human and roadmap_human: a board agent writes the brief a person reads
    # (schemas/briefs.py) from the current technical analysis or RoadMap; the brief is checked for
    # coverage and plain text before it is stored.
    purpose: Literal["analysis", "analysis_human", "roadmap", "roadmap_human", "qa"]
    agent_id: Id | None = None
    instructions: LongText = ""


class LoopAgentPreferencesUpdate(StrictModel):
    """Agent per generation purpose for one Loop.

    Omitted fields keep their stored value; an explicit ``null`` clears that purpose.
    """

    analysis_agent_id: Id | None = None
    roadmap_agent_id: Id | None = None
    qa_agent_id: Id | None = None


class LoopAgentPreferencesOut(OutModel):
    loop_id: str
    analysis_agent_id: str | None = None
    roadmap_agent_id: str | None = None
    qa_agent_id: str | None = None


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
    (``agent_tools_read.UnreportedRow``)."""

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


class GenerationRunOut(DeclaredOutModel):
    """A generation run: the fields ``serialize_run`` gives (``GenerationRunEntry``), no other."""

    id: str
    loop_id: str
    purpose: str
    status: str
    input_hash: str = ""
    error_code: str | None = None
    error_message: str | None = None
    attempts: int = 0
    agent_id: str | None = None
    agent_name: str | None = None
    model: str | None = None
    output: dict[str, object] = Field(default_factory=dict)
    source_revisions: dict[str, object] = Field(default_factory=dict)
    usage: dict[str, object] = Field(default_factory=dict)
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    # The step the run is on while it works, and its process tree.
    phase: str | None = None
    trace: list[JsonValue] = Field(default_factory=list[JsonValue])


class LoopContextOut(OutModel):
    loop_id: str
    loop_key: str
    loop_name: str
    stage: str
    documents: dict[str, object]
    plan: dict[str, object] | None = None
    tickets: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    schemas: dict[str, object] = Field(default_factory=dict)


# --- QA ---------------------------------------------------------------------------

class ImplementationAcceptance(StrictModel):
    version: int = Field(ge=1)
    accepted: bool = True
    qa_status: Literal["not_tested", "tested_with_issues", "passed", "fasttrack_verified"] = (
        "not_tested"
    )
    attestation: dict[str, object] = Field(default_factory=dict)
    note: LongText = ""
    accept_open_poc_decisions: bool = Field(
        default=False,
        description=(
            "Approve all open POC decisions (kind 'decision') on the Loop as 'ok' in the same "
            "transaction before closing; missing-from-person records stay open"
        ),
    )
    poc_decision_ids: list[Id] | None = Field(
        default=None,
        max_length=1000,
        description=(
            "With accept_open_poc_decisions through a Fasttrack key, required: the ids of the "
            "open POC decisions the person saw. They must be exactly the POC decisions open now, "
            "or the decision is refused with 409 poc_decisions_changed and the current list"
        ),
    )
    accept_unfinished: bool = Field(
        default=False,
        description=(
            "Accept although delivery Tickets (in a Loop without a plan, its open Tickets) are "
            "not completed. They stay as they are and read not_done once the Loop is completed"
        ),
    )
    unfinished_ids: list[Id] | None = Field(
        default=None,
        max_length=1000,
        description=(
            "With accept_unfinished, required: the ids of the Tickets the person saw as not "
            "completed and leaves as not done. The decision applies to that list only; when the "
            "Tickets not completed now are others than these and completed_tickets together, it "
            "is refused with 409 unfinished_changed and the current list"
        ),
    )

    completed_tickets: list[Id] = Field(
        default_factory=list,
        max_length=1000,
        description=(
            "A signed-in person only: the ids of the Tickets not completed that the person says "
            "are done. Each is completed by this decision, whatever the plan's order, and one only "
            "a person can do counts as confirmed by them. With unfinished_ids it must name exactly "
            "the Tickets not completed now, or it is refused with 409 unfinished_changed"
        ),
    )

    @model_validator(mode="after")
    def _unfinished_seen(self) -> Self:
        if self.accept_unfinished and self.unfinished_ids is None:
            raise ValueError("accept_unfinished needs unfinished_ids: the Tickets the person saw")
        if set(self.completed_tickets) & set(self.unfinished_ids or ()):
            raise ValueError("A Ticket is either done (completed_tickets) or not (unfinished_ids)")
        return self


QaResultStatus = Literal["passed", "failed", "blocked", "not_run", "not_applicable"]

QA_SCENARIO_KINDS = ("happy_path", "failure_path", "regression")


class QaScenario(StrictModel):
    """One scenario shared by the AI-oriented and human-oriented instruction views."""

    id: Annotated[str, Field(min_length=1, max_length=40)]
    title: ShortText
    kind: Literal["happy_path", "failure_path", "regression"]
    prerequisites: list[ShortText] = Field(default_factory=list, max_length=20)
    steps_ai: list[ShortText] = Field(default_factory=list, max_length=30)
    steps_human: list[ShortText] = Field(default_factory=list, max_length=30)
    expected_result: BodyText
    evidence: list[ShortText] = Field(default_factory=list, max_length=20)

    @field_validator("steps_human")
    @classmethod
    def _human_steps_present(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("a human-oriented view needs numbered steps")
        return value


class QaInstructions(StrictModel):
    schema_version: int = Field(default=1, ge=1, le=1)
    summary: ShortText = ""
    known_risks: list[ShortText] = Field(default_factory=list, max_length=30)
    scenarios: list[QaScenario] = Field(min_length=1, max_length=100)

    @field_validator("scenarios")
    @classmethod
    def _unique_ids(cls, value: list[QaScenario]) -> list[QaScenario]:
        seen: set[str] = set()
        for scenario in value:
            if scenario.id in seen:
                raise ValueError(f"duplicate scenario id: {scenario.id}")
            seen.add(scenario.id)
        return value


class QaResultInput(StrictModel):
    scenario_id: Annotated[str, Field(min_length=1, max_length=60)]
    status: QaResultStatus
    reason: ShortText = ""
    evidence: BodyText = ""
    tested_baseline: Annotated[str, Field(max_length=200)] = ""


class QaResultSubmission(StrictModel):
    cycle_id: Id | None = None
    results: list[QaResultInput] = Field(min_length=1, max_length=200)


class QaDecision(StrictModel):
    version: int = Field(ge=1)
    cycle_id: Id
    decision: Literal["accepted", "rejected"]
    not_applicable_approvals: list[str] = Field(default_factory=list, max_length=50)
    note: LongText = ""
    idempotency_key: Annotated[str, Field(max_length=200)] | None = None


class QaResultOut(DeclaredOutModel):
    """One QA result of a cycle: the fields ``QaResultEntry`` gives, no other."""

    id: str
    cycle_id: str
    scenario_id: str
    status: str
    reason: str = ""
    evidence: str = ""
    actor_id: str
    actor_type: str
    actor_name: str
    tested_baseline: str = ""
    instruction_revision: int = 0
    disposition_approved_by_actor_id: str | None = None
    disposition_note: str = ""
    created_at: str


class QaCycleOut(DeclaredOutModel):
    """A QA cycle: the fields ``serialize_cycle`` gives (``QaCycleEntry``), no other."""

    id: str
    loop_id: str
    cycle_number: int
    status: str
    card_id: str | None = None
    instruction_revision: int = 0
    delivery_baseline: str = ""
    generation_run_id: str | None = None
    ai_instructions: dict[str, object] = Field(default_factory=dict)
    human_instructions: dict[str, object] = Field(default_factory=dict)
    results: list[QaResultOut] = Field(default_factory=list[QaResultOut])
    attestation: dict[str, object] = Field(default_factory=dict)
    created_at: str
    updated_at: str
    decided_at: str | None = None
    decided_by_actor_id: str | None = None
    decision_note: str = ""


# --- History ----------------------------------------------------------------------

HistorySourceKind = Literal["native", "imported_legacy"]


class HistoryArtifactOut(DeclaredOutModel):
    """An evidence file of a stored snapshot, without its bytes."""

    id: str
    filename: str
    media_type: str
    content_hash: str
    size_bytes: int
    inclusion: str


class HistorySummary(DeclaredOutModel):
    """A stored snapshot in the history list: the fields ``summary_entry`` gives
    (``HistorySummaryEntry``), no other."""

    id: str
    history_schema_version: int = 1
    source_kind: str
    conformance: str
    board_id: str
    loop_id: str | None = None
    loop_key: str | None = None
    loop_name: str
    qa_status: str
    completed_at: str | None = None
    imported_at: str | None = None
    imported_by_actor_id: str | None = None
    source_project: str | None = None
    source_reference: str | None = None
    source_format: str | None = None
    source_version: str | None = None
    created_at: str
    content_hash: str
    warnings: list[str] = Field(default_factory=list)
    label: str = ""
    without_plan: bool = False


class HistoryDetail(HistorySummary):
    """A stored snapshot with the snapshot itself and its evidence files
    (``HistoryDetailEntry``), no other."""

    envelope: dict[str, object] = Field(default_factory=dict)
    artifacts: list[HistoryArtifactOut] = Field(default_factory=list[HistoryArtifactOut])


class LegacyImportRequest(StrictModel):
    loop_name: Name
    source_project: Annotated[str, Field(max_length=200)] | None = None
    source_reference: Annotated[str, Field(max_length=200)] | None = None
    source_format: Annotated[str, Field(max_length=60)] | None = None
    source_version: Annotated[str, Field(max_length=60)] | None = None
    reported_metadata: dict[str, object] = Field(default_factory=dict)
    documents: dict[str, BodyText] = Field(default_factory=dict)
    reported_qa_status: Annotated[str, Field(max_length=60)] | None = None
    raw_text: BodyText = ""
    idempotency_key: Annotated[str, Field(max_length=200)] | None = None


class NoteWrite(StrictModel):
    content: str = Field(
        min_length=1,
        max_length=20_000,
        description="Markdown: what belongs to the Loop and to no single Ticket",
    )
    human_content: LongText | None = None


class NoteOut(OutModel):
    id: str
    loop_id: str
    author_actor_id: str
    author_actor_type: str
    author_name: str
    content: str
    human_content: str | None = None
    created_at: str
    deduplicated: bool = False


class NotePageOut(OutModel):
    notes: list[NoteOut] = Field(default_factory=list[NoteOut])
    count: int
