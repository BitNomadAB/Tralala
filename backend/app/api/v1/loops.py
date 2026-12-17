"""A Loop itself: listing, creating, reading, changing, cancelling and archiving it."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from ...schemas.envelope import Envelope
from ...schemas.loops import LoopCancel, LoopCreate, LoopOut, LoopUpdate
from ..deps import RequestContext, get_context, idempotency_key, ok

router = APIRouter(tags=["loops"])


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
    return ok(request, ctx.services.loop.get(board_id, loop_id=loop_id))


@router.patch("/boards/{board_id}/loops/{loop_id}", response_model=Envelope[LoopOut])
def update_loop(
    board_id: str,
    loop_id: str,
    payload: LoopUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request, ctx.services.loop.update(ctx.actor, board_id, loop_id=loop_id, payload=payload)
    )


@router.post("/boards/{board_id}/loops/{loop_id}/cancel", response_model=Envelope[LoopOut])
def cancel_loop(
    board_id: str,
    loop_id: str,
    payload: LoopCancel,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request, ctx.services.loop.cancel(ctx.actor, board_id, loop_id=loop_id, payload=payload)
    )


@router.post("/boards/{board_id}/loops/{loop_id}/archive", response_model=Envelope[LoopOut])
def archive_loop(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(request, ctx.services.loop.archive(ctx.actor, board_id, loop_id=loop_id))

__all__ = ["router"]
