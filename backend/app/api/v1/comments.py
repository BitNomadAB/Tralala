"""A comment, edited or deleted by its own id; a Ticket's comments are listed and written under the
Ticket (``cards``)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from ...schemas.envelope import Envelope, OpenObject
from ...schemas.subresources import CommentCreate, CommentOut
from ..deps import RequestContext, get_context, ok

router = APIRouter(tags=["comments"])


@router.patch("/boards/{board_id}/comments/{comment_id}", response_model=Envelope[CommentOut])
def update_comment(
    board_id: str,
    comment_id: str,
    payload: CommentCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.comment.update(ctx.actor, board_id, comment_id=comment_id, payload=payload),
    )


@router.delete("/boards/{board_id}/comments/{comment_id}", response_model=Envelope[OpenObject])
def delete_comment(
    board_id: str,
    comment_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.services.comment.delete(ctx.actor, board_id, comment_id=comment_id)
    return ok(request, {"id": comment_id, "deleted": True})


__all__ = ["router"]
