"""A board's labels."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from ...schemas.envelope import Envelope, OpenObject
from ...schemas.subresources import LabelCreate, LabelOut, LabelUpdate
from ..deps import RequestContext, get_context, ok

router = APIRouter(tags=["labels"])


@router.get("/boards/{board_id}/labels", response_model=Envelope[list[LabelOut]])
def list_labels(
    board_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("cards:read")
    return ok(request, ctx.services.label.list(board_id))


@router.post("/boards/{board_id}/labels", response_model=Envelope[LabelOut], status_code=201)
def create_label(
    board_id: str,
    payload: LabelCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(request, ctx.services.label.create(ctx.actor, board_id, payload))


@router.patch("/boards/{board_id}/labels/{label_id}", response_model=Envelope[LabelOut])
def update_label(
    board_id: str,
    label_id: str,
    payload: LabelUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request, ctx.services.label.update(ctx.actor, board_id, label_id=label_id, payload=payload)
    )


@router.delete("/boards/{board_id}/labels/{label_id}", response_model=Envelope[OpenObject])
def delete_label(
    board_id: str,
    label_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.services.label.delete(ctx.actor, board_id, label_id=label_id)
    return ok(request, {"id": label_id, "deleted": True})


__all__ = ["router"]
