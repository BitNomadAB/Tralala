"""A checklist and its items, addressed by their own ids; a Ticket's checklists are listed and
created under the Ticket (``cards``)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from ...schemas.envelope import Envelope, OpenObject
from ...schemas.subresources import (
    ChecklistItemCreate,
    ChecklistItemOut,
    ChecklistItemUpdate,
    ChecklistOut,
    ChecklistUpdate,
)
from ..deps import RequestContext, get_context, ok

router = APIRouter(tags=["checklists"])


@router.patch(
    "/boards/{board_id}/checklists/{checklist_id}", response_model=Envelope[ChecklistOut]
)
def update_checklist(
    board_id: str,
    checklist_id: str,
    payload: ChecklistUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.checklist.update(
            ctx.actor, board_id, checklist_id=checklist_id, payload=payload
        ),
    )


@router.delete(
    "/boards/{board_id}/checklists/{checklist_id}", response_model=Envelope[OpenObject]
)
def delete_checklist(
    board_id: str,
    checklist_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.services.checklist.delete(ctx.actor, board_id, checklist_id=checklist_id)
    return ok(request, {"id": checklist_id, "deleted": True})


@router.post(
    "/boards/{board_id}/checklists/{checklist_id}/items",
    response_model=Envelope[ChecklistItemOut],
    status_code=201,
)
def add_checklist_item(
    board_id: str,
    checklist_id: str,
    payload: ChecklistItemCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.checklist.add_item(
            ctx.actor, board_id, checklist_id=checklist_id, payload=payload
        ),
    )


@router.patch(
    "/boards/{board_id}/checklist-items/{item_id}", response_model=Envelope[ChecklistItemOut]
)
def update_checklist_item(
    board_id: str,
    item_id: str,
    payload: ChecklistItemUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request,
        ctx.services.checklist.update_item(ctx.actor, board_id, item_id=item_id, payload=payload),
    )


@router.delete(
    "/boards/{board_id}/checklist-items/{item_id}", response_model=Envelope[OpenObject]
)
def delete_checklist_item(
    board_id: str,
    item_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.services.checklist.delete_item(ctx.actor, board_id, item_id=item_id)
    return ok(request, {"id": item_id, "deleted": True})


__all__ = ["router"]
