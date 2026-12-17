"""Accepting a Loop's work: the implementation, its QA cycle and the human-only Tickets a person
confirms."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request

from ...schemas.envelope import Envelope, OpenObject
from ...schemas.loop_plans import (
    BulkHumanConfirmation,
    BulkHumanConfirmationOut,
    HumanConfirmation,
)
from ...schemas.loop_qa import (
    ImplementationAcceptance,
    QaCycleOut,
    QaDecision,
    QaInstructions,
    QaResultSubmission,
)
from ..deps import RequestContext, get_context, idempotency_key, ok

router = APIRouter(tags=["loops"])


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
        ctx.services.loop_qa.accept_implementation(
            ctx.actor, board_id, loop_id=loop_id, payload=payload
        ),
    )


@router.get("/boards/{board_id}/loops/{loop_id}/qa", response_model=Envelope[QaCycleOut])
def get_qa_cycle(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("loops:read")
    return ok(request, ctx.services.loop_qa.cycle(board_id, loop_id=loop_id))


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
        ctx.services.loop_qa.submit_instructions(
            ctx.actor, board_id, loop_id=loop_id, payload=payload
        ),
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
        request,
        ctx.services.loop_qa.submit_results(ctx.actor, board_id, loop_id=loop_id, payload=payload),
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
            ctx.actor, board_id, loop_id=loop_id, payload=payload, idempotency_key=key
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
        ctx.services.loop.confirm_all_ready_human_tickets(
            ctx.actor, board_id, loop_id=loop_id, payload=payload
        ),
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
            ctx.actor, board_id, loop_id=loop_id, card_id=card_id, payload=payload
        ),
    )

__all__ = ["router"]
