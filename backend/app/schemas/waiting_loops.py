"""The answer of ``GET /loops/waiting``: what waits for a person across the boards in use.

Every model declares exactly the fields of the service's ``TypedDict``
(``services/waiting_loops.py``), and a Loop's row is the summary's own model
(``loops.LoopSummaryOut``), so nothing the service adds later reaches a reader by accident."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import DeclaredOutModel
from .loops import LoopSummaryOut, PersonActionOut


class WaitingLoopOut(DeclaredOutModel):
    board_id: str
    board_name: str
    workflow_mode: str
    kind: Literal["next", "poc"] = Field(
        description="next: the Loop's next step is a person's decision; poc: its POC decisions "
        "wait for a review or something is missing from a person"
    )
    action: PersonActionOut | Literal["review_decisions"]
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
    "WaitingLoopOut",
    "WaitingLoopsOut",
]
