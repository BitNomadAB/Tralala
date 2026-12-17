"""Where Loops stand: a Loop's plan, readiness, overview and context, the board's Loop summaries
and the Loops that wait for a person."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import JsonValue

from ...schemas.envelope import Envelope
from ...schemas.loop_overview import LoopOverviewOut
from ...schemas.loop_plans import PlanOut, ReadinessOut
from ...schemas.loops import LoopContextOut, LoopSummariesOut
from ...schemas.waiting_loops import WaitingLoopsOut
from ...services.agent_tools_documents import loop_overview
from ...services.agent_tools_loops import loop_summary_answer
from ..deps import RequestContext, get_context, ok

router = APIRouter(tags=["loops"])


@router.get("/boards/{board_id}/loops/{loop_id}/plan", response_model=Envelope[PlanOut])
def get_plan(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop.plan(board_id, loop_id=loop_id))


@router.get(
    "/boards/{board_id}/loops/{loop_id}/readiness", response_model=Envelope[ReadinessOut]
)
def get_readiness(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop.readiness(board_id, loop_id=loop_id))


@router.get(
    "/boards/{board_id}/loops/{loop_id}/overview", response_model=Envelope[LoopOverviewOut]
)
def get_loop_overview(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """One Loop as ``read_loop`` gives it a worker, so a person's session reads the same shape."""
    return ok(request, loop_overview(ctx.services, ctx.actor, board_id, loop_id=loop_id))


@router.get("/boards/{board_id}/loop-summaries", response_model=Envelope[LoopSummariesOut])
def get_loop_summaries(
    board_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    include_completed: Annotated[bool, Query()] = False,
) -> dict[str, object]:
    """Where each Loop of the board stands and who it waits for: ``loop_summaries``' rows, so the
    dashboard and the board page read what a worker reads, in one request a board."""
    arguments: dict[str, JsonValue] = {"board_id": board_id, "include_completed": include_completed}
    return ok(request, loop_summary_answer(ctx.services, ctx.actor, arguments))


@router.get("/loops/waiting", response_model=Envelope[WaitingLoopsOut])
def get_waiting_loops(
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """The Loops that wait for a person across the boards in use, each with the action the
    person takes, and every board's count of open Loops: the dashboard's one request for "Waits
    for you", whatever the number of boards."""
    return ok(request, ctx.services.waiting_loops.waiting(ctx.actor))


@router.get(
    "/boards/{board_id}/loops/{loop_id}/context", response_model=Envelope[LoopContextOut]
)
def get_context_resource(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop_document.context(board_id, loop_id=loop_id))

__all__ = ["router"]
