"""Schemas for a Loop's documents: Info, the analysis and the plan a RoadMap carries, and a
person's review or reset of a scope.

The analysis and the plan are strict, machine-oriented payloads: unknown fields are rejected and the
structured plan is the authoritative representation; the server renders the Markdown people read.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from .briefs import HumanBrief, RoadmapBrief
from .cards import WaitingFor, WaitingReason, Workplace, wait_needs_reason
from .common import FaceList, FaceText, Id, LongText, Name, OutModel, Priority, StrictModel, Summary
from .loops import BodyText, Criterion, ExecutionMode, RequiredActor, ShortText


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
