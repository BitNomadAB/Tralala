"""A Loop's generation: the agents chosen per purpose and the runs that write its documents."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from ...schemas.envelope import Envelope
from ...schemas.loop_generation import (
    GenerationRequest,
    GenerationRunOut,
    LoopAgentPreferencesOut,
    LoopAgentPreferencesUpdate,
)
from ..deps import RequestContext, get_context, idempotency_key, ok

router = APIRouter(tags=["loops"])


def _agent_preferences(loop_id: str, stored: dict[str, str | None]) -> dict[str, object]:
    """Purpose-keyed storage, the wire shape the schema names per purpose."""
    return {
        "loop_id": loop_id,
        "analysis_agent_id": stored.get("analysis"),
        "roadmap_agent_id": stored.get("roadmap"),
        "qa_agent_id": stored.get("qa"),
    }


@router.get(
    "/boards/{board_id}/loops/{loop_id}/agents", response_model=Envelope[LoopAgentPreferencesOut]
)
def get_loop_agents(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    stored = ctx.services.loop_agents.get(board_id, loop_id=loop_id)
    return ok(request, _agent_preferences(loop_id, stored))


@router.put(
    "/boards/{board_id}/loops/{loop_id}/agents", response_model=Envelope[LoopAgentPreferencesOut]
)
def set_loop_agents(
    board_id: str,
    loop_id: str,
    payload: LoopAgentPreferencesUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    assignments: dict[str, str | None] = {}
    if "analysis_agent_id" in payload.model_fields_set:
        assignments["analysis"] = payload.analysis_agent_id
    if "roadmap_agent_id" in payload.model_fields_set:
        assignments["roadmap"] = payload.roadmap_agent_id
    if "qa_agent_id" in payload.model_fields_set:
        assignments["qa"] = payload.qa_agent_id
    stored = ctx.services.loop_agents.set(
        ctx.actor, board_id, loop_id=loop_id, assignments=assignments
    )
    return ok(request, _agent_preferences(loop_id, stored))


@router.post(
    "/boards/{board_id}/loops/{loop_id}/generation-runs",
    response_model=Envelope[GenerationRunOut],
    status_code=202,
)
def start_generation(
    board_id: str,
    loop_id: str,
    payload: GenerationRequest,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    key: Annotated[str | None, Depends(idempotency_key)] = None,
) -> dict[str, object]:
    run, replayed = ctx.services.loop_generation.start(
        ctx.actor, board_id, loop_id=loop_id, request=payload, idempotency_key=key
    )
    if replayed:
        request.state.replayed = True
    return ok(request, run)


@router.get(
    "/boards/{board_id}/loops/{loop_id}/generation-runs",
    response_model=Envelope[list[GenerationRunOut]],
)
def list_generation_runs(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(
        request, ctx.services.loop_generation.list_runs(board_id, loop_id=loop_id, limit=limit)
    )


@router.get(
    "/boards/{board_id}/loops/{loop_id}/generation-runs/{run_id}",
    response_model=Envelope[GenerationRunOut],
)
def get_generation_run(
    board_id: str,
    loop_id: str,
    run_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop_generation.get(board_id, loop_id=loop_id, run_id=run_id))


@router.post(
    "/boards/{board_id}/loops/{loop_id}/generation-runs/{run_id}/cancel",
    response_model=Envelope[GenerationRunOut],
)
def cancel_generation_run(
    board_id: str,
    loop_id: str,
    run_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.loop_generation.cancel(ctx.actor, board_id, loop_id=loop_id, run_id=run_id),
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/generation-runs/{run_id}/retry",
    response_model=Envelope[GenerationRunOut],
    status_code=202,
)
def retry_generation_run(
    board_id: str,
    loop_id: str,
    run_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    run, replayed = ctx.services.loop_generation.retry(
        ctx.actor, board_id, loop_id=loop_id, run_id=run_id
    )
    if replayed:
        request.state.replayed = True
    return ok(request, run)

__all__ = ["router"]
