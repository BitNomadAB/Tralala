"""A Loop's planning documents: their revisions, Info, candidates, briefs and the reviews of a
scope."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from ...schemas.briefs import BriefWrite
from ...schemas.envelope import Envelope
from ...schemas.loop_documents import (
    ApprovalOut,
    ApprovalRequest,
    CandidateSubmission,
    DocumentListOut,
    InfoRevisionWrite,
    ScopeResetOut,
    ScopeResetRequest,
)
from ..deps import RequestContext, get_context, ok

router = APIRouter(tags=["loops"])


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
    return ok(request, ctx.services.loop_document.documents(board_id, loop_id=loop_id))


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
        board_id, loop_id=loop_id, kind=kind, limit=limit, offset=offset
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
        request,
        ctx.services.loop_document.save_info(ctx.actor, board_id, loop_id=loop_id, payload=payload),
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
        ctx.services.loop_document.submit_candidate(
            ctx.actor, board_id, loop_id=loop_id, payload=payload
        ),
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
            ctx.actor, board_id, loop_id=loop_id, write=payload, through="api"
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
        ctx.services.loop_document.review(
            ctx.actor, board_id, loop_id=loop_id, scope=scope, payload=payload
        ),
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
        ctx.services.loop_document.reset(
            ctx.actor, board_id, loop_id=loop_id, scope=scope, payload=payload
        ),
    )

__all__ = ["router"]
