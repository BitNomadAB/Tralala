"""Schemas for a Loop's implementation acceptance and QA: the scenarios, their results and the
QA decision.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from .common import DeclaredOutModel, Id, LongText, StrictModel
from .loops import BodyText, ShortText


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
