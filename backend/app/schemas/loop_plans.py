"""Schemas for a published plan: its items, Phases and readiness, the Tickets outside it, and a
person's confirmation of their own Tickets.
"""

from __future__ import annotations

from pydantic import Field

from .common import Id, OutModel, StrictModel
from .loops import BodyText, LoopStage, ShortText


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
