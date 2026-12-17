"""Loop planning, review, generation, readiness, QA and completion routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import JsonValue

from ...schemas.briefs import BriefWrite
from ...schemas.envelope import Envelope, OpenObject
from ...schemas.loop_documents import (
    ApprovalOut,
    ApprovalRequest,
    CandidateSubmission,
    DocumentListOut,
    InfoRevisionWrite,
    ScopeResetOut,
    ScopeResetRequest,
)
from ...schemas.loop_generation import (
    GenerationRequest,
    GenerationRunOut,
    LoopAgentPreferencesOut,
    LoopAgentPreferencesUpdate,
)
from ...schemas.loop_overview import LoopOverviewOut
from ...schemas.loop_plans import (
    BulkHumanConfirmation,
    BulkHumanConfirmationOut,
    HumanConfirmation,
    PlanOut,
    ReadinessOut,
)
from ...schemas.loop_qa import (
    ImplementationAcceptance,
    QaCycleOut,
    QaDecision,
    QaInstructions,
    QaResultSubmission,
)
from ...schemas.loops import (
    LoopCancel,
    LoopContextOut,
    LoopCreate,
    LoopOut,
    LoopSummariesOut,
    LoopUpdate,
)
from ...schemas.waiting_loops import WaitingLoopsOut
from ...services.agent_tools_documents import loop_overview
from ...services.agent_tools_loops import loop_summary_answer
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


@router.get("/boards/{board_id}/loops", response_model=Envelope[list[LoopOut]])
def list_loops(
    board_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    include_completed: Annotated[bool, Query()] = False,
    include_archived: Annotated[bool, Query()] = False,
    stage: Annotated[str | None, Query(max_length=40)] = None,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    items = ctx.services.loop.list(
        board_id,
        include_completed=include_completed,
        include_archived=include_archived,
        stage=stage,
    )
    return ok(request, items)


@router.post(
    "/boards/{board_id}/loops", response_model=Envelope[LoopOut], status_code=201
)
def create_loop(
    board_id: str,
    payload: LoopCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    key: Annotated[str | None, Depends(idempotency_key)] = None,
) -> dict[str, object]:
    loop, replayed = ctx.services.loop.create(
        ctx.actor, board_id, payload, idempotency_key=key
    )
    if replayed:
        request.state.replayed = True
    return ok(request, loop)


@router.get("/boards/{board_id}/loops/{loop_id}", response_model=Envelope[LoopOut])
def get_loop(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop.get(board_id, loop_id))


@router.patch("/boards/{board_id}/loops/{loop_id}", response_model=Envelope[LoopOut])
def update_loop(
    board_id: str,
    loop_id: str,
    payload: LoopUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(request, ctx.services.loop.update(ctx.actor, board_id, loop_id, payload))


@router.post("/boards/{board_id}/loops/{loop_id}/cancel", response_model=Envelope[LoopOut])
def cancel_loop(
    board_id: str,
    loop_id: str,
    payload: LoopCancel,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(request, ctx.services.loop.cancel(ctx.actor, board_id, loop_id, payload))


@router.post("/boards/{board_id}/loops/{loop_id}/archive", response_model=Envelope[LoopOut])
def archive_loop(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(request, ctx.services.loop.archive(ctx.actor, board_id, loop_id))


@router.get(
    "/boards/{board_id}/loops/{loop_id}/documents",
    response_model=Envelope[DocumentListOut],
)
def get_documents(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop_document.documents(board_id, loop_id))


@router.get("/boards/{board_id}/loops/{loop_id}/documents/{kind}/revisions", response_model=dict)
def list_document_revisions(
    board_id: str,
    loop_id: str,
    kind: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    items, total = ctx.services.loop_document.revision_history(
        board_id, loop_id, kind, limit=limit, offset=offset
    )
    return ok(
        request,
        items,
        {
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        },
    )


@router.put(
    "/boards/{board_id}/loops/{loop_id}/documents/info",
    response_model=Envelope[DocumentListOut],
)
def save_info(
    board_id: str,
    loop_id: str,
    payload: InfoRevisionWrite,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request, ctx.services.loop_document.save_info(ctx.actor, board_id, loop_id, payload)
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/candidates",
    response_model=Envelope[DocumentListOut],
    status_code=201,
)
def submit_candidate(
    board_id: str,
    loop_id: str,
    payload: CandidateSubmission,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.loop_document.submit_candidate(ctx.actor, board_id, loop_id, payload),
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/briefs",
    response_model=Envelope[DocumentListOut],
    status_code=201,
)
def write_brief(
    board_id: str,
    loop_id: str,
    payload: BriefWrite,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """The brief for people of the current analysis or RoadMap; it approves nothing."""
    return ok(
        request,
        ctx.services.loop_document.write_brief(
            ctx.actor, board_id, loop_id, payload, through="api"
        ),
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/reviews/{scope}",
    response_model=Envelope[ApprovalOut],
    status_code=201,
)
def review_scope(
    board_id: str,
    loop_id: str,
    scope: str,
    payload: ApprovalRequest,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.loop_document.review(ctx.actor, board_id, loop_id, scope, payload),
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/reviews/{scope}/reset",
    response_model=Envelope[ScopeResetOut],
)
def reset_scope(
    board_id: str,
    loop_id: str,
    scope: str,
    payload: ScopeResetRequest,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """Clears a scope's documents and drops any approval behind them. Human only."""
    return ok(
        request,
        ctx.services.loop_document.reset(ctx.actor, board_id, loop_id, scope, payload),
    )


@router.get("/boards/{board_id}/loops/{loop_id}/plan", response_model=Envelope[PlanOut])
def get_plan(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop.plan(board_id, loop_id))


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
    return ok(request, ctx.services.loop.readiness(board_id, loop_id))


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
    return ok(request, loop_overview(ctx.services, ctx.actor, board_id, loop_id))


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
    return ok(request, ctx.services.loop_document.context(board_id, loop_id))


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
    stored = ctx.services.loop_agents.get(board_id, loop_id)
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
    stored = ctx.services.loop_agents.set(ctx.actor, board_id, loop_id, assignments)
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
        ctx.actor, board_id, loop_id, payload, idempotency_key=key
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
        request, ctx.services.loop_generation.list_runs(board_id, loop_id, limit=limit)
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
    return ok(request, ctx.services.loop_generation.get(board_id, loop_id, run_id))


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
        request, ctx.services.loop_generation.cancel(ctx.actor, board_id, loop_id, run_id)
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
    run, replayed = ctx.services.loop_generation.retry(ctx.actor, board_id, loop_id, run_id)
    if replayed:
        request.state.replayed = True
    return ok(request, run)


@router.post(
    "/boards/{board_id}/loops/{loop_id}/completion",
    response_model=Envelope[OpenObject],
)
def accept_implementation(
    board_id: str,
    loop_id: str,
    payload: ImplementationAcceptance,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.loop_qa.accept_implementation(ctx.actor, board_id, loop_id, payload),
    )


@router.get("/boards/{board_id}/loops/{loop_id}/qa", response_model=Envelope[QaCycleOut])
def get_qa_cycle(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop_qa.cycle(board_id, loop_id))


@router.put(
    "/boards/{board_id}/loops/{loop_id}/qa/instructions",
    response_model=Envelope[QaCycleOut],
)
def submit_qa_instructions(
    board_id: str,
    loop_id: str,
    payload: QaInstructions,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.loop_qa.submit_instructions(ctx.actor, board_id, loop_id, payload),
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/qa/results",
    response_model=Envelope[QaCycleOut],
    status_code=201,
)
def submit_qa_results(
    board_id: str,
    loop_id: str,
    payload: QaResultSubmission,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request, ctx.services.loop_qa.submit_results(ctx.actor, board_id, loop_id, payload)
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/qa/decision", response_model=Envelope[OpenObject]
)
def decide_qa(
    board_id: str,
    loop_id: str,
    payload: QaDecision,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    key: Annotated[str | None, Depends(idempotency_key)] = None,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.loop_qa.decide(
            ctx.actor, board_id, loop_id, payload, idempotency_key=key
        ),
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/confirm-all",
    response_model=Envelope[BulkHumanConfirmationOut],
)
def confirm_all_human_tickets(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    payload: Annotated[BulkHumanConfirmation | None, Body()] = None,
) -> dict[str, object]:
    """Atomically confirm every ready, unblocked human-only Ticket in the Loop."""
    return ok(
        request,
        ctx.services.loop.confirm_all_ready_human_tickets(ctx.actor, board_id, loop_id, payload),
    )


@router.post(
    "/boards/{board_id}/loops/{loop_id}/cards/{card_id}/confirm",
    response_model=Envelope[OpenObject],
)
def confirm_human_ticket(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: HumanConfirmation,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """A human confirms a human-only Ticket; agents are rejected by the service."""
    return ok(
        request,
        ctx.services.loop.confirm_human_ticket(
            ctx.actor, board_id, loop_id, card_id, payload
        ),
    )


__all__ = ["router"]
