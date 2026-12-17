"""A Loop's overview at the REST boundary: what ``read_loop`` answers a worker, declared field by
field (``services.loop_overview.LoopOverview``), so a person's session reads the same shape and a
field the service adds reaches nobody until it is declared here."""

from __future__ import annotations

from typing import ClassVar

from pydantic import JsonValue

from .common import DeclaredOutModel, DeclaredSparseOutModel
from .poc_decisions import PocCountsOut
from .work_instructions import WorkInstructionMode


class OverviewBoardOut(DeclaredOutModel):
    """The board's governance (``services.loop_overview.OverviewBoard``)."""

    id: str
    workflow_mode: str
    default_execution_policy: str


class OverviewLoopOut(DeclaredOutModel):
    """What the Loop is and where it stands (``services.loop_overview.OverviewLoop``)."""

    id: str
    key: str
    name: str
    goal: str
    stage: str
    execution_policy: str
    version: int


class OverviewBlockedReasonOut(DeclaredSparseOutModel):
    """Why delivery may not run in the Loop's stage (``plan_views.BlockedReason``); ``stage`` is
    answered only when the reason names one."""

    given_only: ClassVar[frozenset[str]] = frozenset({"stage"})

    code: str
    message: str
    stage: str | None = None


class OverviewDocumentOut(DeclaredOutModel):
    """A document's state and size, never its text (``services.loop_overview.DocumentSummary``)."""

    state: str
    revision_id: str | None
    revision_number: int | None
    approved_revision_number: int | None
    characters: int
    lines: int
    provenance: dict[str, JsonValue]
    stale_reasons: list[str]


class OverviewPhaseOut(DeclaredOutModel):
    """A Phase with its Ticket counts (``services.loop_overview.OverviewPhase``)."""

    id: str
    number: int
    name: str
    state: str
    tickets: int
    completed: int


class OverviewColumnOut(DeclaredOutModel):
    """A column with its Ticket count (``services.loop_overview.OverviewColumn``)."""

    id: str
    name: str
    tickets: int


class OverviewUnplannedTicketOut(DeclaredOutModel):
    """A Ticket outside the plan, or of a Loop without one (``plan_views.UnplannedTicket``)."""

    id: str
    key: str | None
    title: str
    completed_at: str | None
    archived_at: str | None
    workplace: str
    waiting_for: str
    state: str | None


class OverviewNoteOut(DeclaredOutModel):
    """One of the newest notes, cut short (``services.loop_overview.OverviewNote``)."""

    id: str
    loop_id: str
    author_actor_id: str
    author_actor_type: str
    author_name: str
    content: str
    human_content: str | None
    created_at: str
    truncated: bool


class OverviewStopsOut(DeclaredOutModel):
    """The Loop's stop list (``services.loop_overview.OverviewStops``)."""

    lines: list[str]
    is_default: bool


class OverviewWorkInstructionOut(DeclaredOutModel):
    """How far work goes in the repository (``loop_work_instruction.WorkInstruction``)."""

    mode: WorkInstructionMode
    name: str | None
    text: str
    is_default: bool


class LoopOverviewOut(DeclaredOutModel):
    """One Loop as an overview (``services.loop_overview.LoopOverview``), as ``read_loop`` gives
    it."""

    board: OverviewBoardOut
    loop: OverviewLoopOut
    execution_allowed: bool
    blocked_reason: OverviewBlockedReasonOut | None
    decision_link: str | None
    documents: dict[str, OverviewDocumentOut]
    phases: list[OverviewPhaseOut]
    columns: list[OverviewColumnOut]
    ticket_count: int
    unplanned_tickets: list[OverviewUnplannedTicketOut]
    notes: list[OverviewNoteOut]
    note_count: int
    stops: OverviewStopsOut
    work_instruction: OverviewWorkInstructionOut
    poc_decisions: PocCountsOut
    next_step: str


__all__ = [
    "LoopOverviewOut",
    "OverviewBlockedReasonOut",
    "OverviewBoardOut",
    "OverviewColumnOut",
    "OverviewDocumentOut",
    "OverviewLoopOut",
    "OverviewNoteOut",
    "OverviewPhaseOut",
    "OverviewStopsOut",
    "OverviewUnplannedTicketOut",
    "OverviewWorkInstructionOut",
]
