"""What a Loop's plan holds a Ticket write to: a planned Loop takes new work only while it executes,
and an approved Ticket's title and instructions change only through a plan amendment."""

from __future__ import annotations

from ..core.errors import Conflict
from ..db.generated.board import CardsRow, LoopsRow
from ..repositories.board import BoardRepositories
from ..schemas.cards import CardUpdate
from .cards_writes import require_writable
from .loops import EXECUTION_STAGES, require_loop

PLAN_CHANGE_CODE = "plan_change_required"


def loop_taking_new_work(repos: BoardRepositories, loop_id: str) -> LoopsRow:
    loop = require_loop(repos, loop_id)
    require_writable(loop)
    # A Loop with a plan takes work outside it only while it executes; that work is keyed
    # <LoopKey>-UNP-<nnn> and never blocks readiness or completion.
    if loop.current_plan_id and loop.stage not in EXECUTION_STAGES:
        raise Conflict(
            "This Loop's plan is not executing; amend the plan or wait for it to run",
            code=PLAN_CHANGE_CODE,
            details={"loop_id": loop_id, "stage": loop.stage},
        )
    return loop


def guard_plan_scope(existing: CardsRow, payload: CardUpdate) -> None:
    """The approved work definition is not editable through a card endpoint."""
    if not existing.plan_item_id:
        return
    if payload.title is not None and payload.title != existing.title:
        raise Conflict(
            "Changing an approved Ticket title needs a reviewed plan amendment",
            code=PLAN_CHANGE_CODE,
            details={"field": "title", "ticket_key": existing.ticket_key},
        )
    if payload.description is not None and payload.description != existing.description:
        raise Conflict(
            "Changing approved instructions needs a reviewed plan amendment",
            code=PLAN_CHANGE_CODE,
            details={"field": "description", "ticket_key": existing.ticket_key},
        )
