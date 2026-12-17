"""The shapes of a Loop's overview: what ``read_loop`` answers a worker and the Loop's overview
route answers a person's session (``agent_tools_documents.loop_overview`` builds it), field by
field, so ``schemas.loop_overview`` declares the same fields."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from pydantic import JsonValue

from .poc_decision_rules import PocCounts

if TYPE_CHECKING:
    from .loop_work_instruction import WorkInstruction
    from .plan_views import BlockedReason, UnplannedTicket


class OverviewBoard(TypedDict):
    """The board's governance, as the overview names it."""

    id: str
    workflow_mode: str
    default_execution_policy: str


class OverviewLoop(TypedDict):
    """What the Loop is and where it stands; ``version`` is what a decision about the Loop
    itself binds to."""

    id: str
    key: str
    name: str
    goal: str
    stage: str
    execution_policy: str
    version: int


class DocumentSummary(TypedDict):
    """A document as the overview shows it (``document_summary``): its state and size."""

    state: str
    revision_id: str | None
    revision_number: int | None
    approved_revision_number: int | None
    characters: int
    lines: int
    provenance: dict[str, JsonValue]
    stale_reasons: list[str]


class OverviewPhase(TypedDict):
    """A Phase of the plan with how many of its Tickets there are and how many are completed."""

    id: str
    number: int
    name: str
    state: str
    tickets: int
    completed: int


class OverviewColumn(TypedDict):
    """A column of the Loop's Kanban with how many Tickets it holds."""

    id: str
    name: str
    tickets: int


class OverviewNote(TypedDict):
    """One of the newest notes, its content cut to ``agent_tools_documents.NOTE_PREVIEW_CHARS``."""

    id: str
    loop_id: str
    author_actor_id: str
    author_actor_type: str
    author_name: str
    content: str
    human_content: str | None
    created_at: str
    truncated: bool


class OverviewStops(TypedDict):
    """The Loop's stop list; ``is_default`` while no person has written one."""

    lines: list[str]
    is_default: bool


class LoopOverview(TypedDict):
    """``read_loop``'s answer, which ``GET /boards/{id}/loops/{loop_id}/overview`` answers too:
    the fields ``LoopOverviewOut`` declares."""

    board: OverviewBoard
    loop: OverviewLoop
    execution_allowed: bool
    blocked_reason: BlockedReason | None
    decision_link: str | None
    documents: dict[str, DocumentSummary]
    phases: list[OverviewPhase]
    columns: list[OverviewColumn]
    ticket_count: int
    unplanned_tickets: list[UnplannedTicket]
    notes: list[OverviewNote]
    note_count: int
    stops: OverviewStops
    work_instruction: WorkInstruction
    poc_decisions: PocCounts
    next_step: str


__all__ = [
    "DocumentSummary",
    "LoopOverview",
    "OverviewBoard",
    "OverviewColumn",
    "OverviewLoop",
    "OverviewNote",
    "OverviewPhase",
    "OverviewStops",
]
