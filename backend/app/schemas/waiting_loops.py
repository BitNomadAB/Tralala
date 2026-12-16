"""The answer of ``GET /loops/waiting``: what waits for a person across the boards in use.

Every model declares exactly the fields of the service's ``TypedDict``
(``services/waiting_loops.py``, ``services/agent_tools_loops.py``), so nothing the service adds
later reaches a reader by accident."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import DeclaredOutModel


class LoopSummaryTicketsOut(DeclaredOutModel):
    ready: int
    needs_input: int
    blocked: int
    not_done: int
    completed: int
    total: int
    needs_person: int
    awaiting_confirmation: int
    by_column: dict[str, int]


class LoopSummaryPocOut(DeclaredOutModel):
    open: int
    built_on_open: int
    missing_open: int
    due: int
    answered: int


class LoopSummaryOut(DeclaredOutModel):
    """One Loop as ``GET /boards/{board_id}/loop-summaries`` gives it."""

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
    execution_allowed: bool
    tickets: LoopSummaryTicketsOut
    documents: dict[str, str]
    poc_decisions: LoopSummaryPocOut


class WaitingLoopOut(DeclaredOutModel):
    board_id: str
    board_name: str
    workflow_mode: str
    kind: Literal["next", "poc"] = Field(
        description="next: the Loop's next step is a person's decision; poc: its POC decisions "
        "wait for a review or something is missing from a person"
    )
    action: Literal[
        "approve_analysis",
        "approve_roadmap",
        "clear_wait",
        "confirm_ticket",
        "accept_work",
        "close_loop",
        "review_qa",
        "review_decisions",
    ]
    loop: LoopSummaryOut


class BoardLoopsOut(DeclaredOutModel):
    board_id: str
    open: int = Field(description="The board's open Loops")
    waiting: int = Field(description="How many of them wait for a person's decision")


class WaitingLoopsOut(DeclaredOutModel):
    """Every row that waits for a person on the boards in use, most recently changed board first;
    ``total`` counts them all."""

    items: list[WaitingLoopOut]
    total: int
    boards: list[BoardLoopsOut] = Field(description="Every board in use that could be read")
    unreadable: list[str] = Field(
        description="The boards in use whose database cannot be read now; they count nothing"
    )


__all__ = [
    "BoardLoopsOut",
    "LoopSummaryOut",
    "LoopSummaryPocOut",
    "LoopSummaryTicketsOut",
    "WaitingLoopOut",
    "WaitingLoopsOut",
]
