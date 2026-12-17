"""A board's reference material: read it, write it, and a person's decision on a proposal."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from ...schemas.board_reference import (
    ReferenceMaterialOut,
    ReferenceMaterialWrite,
    ReferenceWrittenOut,
    WaitingProposalsOut,
)
from ...schemas.envelope import Envelope
from ..deps import RequestContext, get_context, ok

router = APIRouter(tags=["boards"])

MATERIAL = "/boards/{board_id}/reference-material"


@router.get("/reference-material/proposals", response_model=Envelope[WaitingProposalsOut])
def waiting_reference_proposals(
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """The boards in use whose reference material has a proposal waiting for a person's decision,
    one row a board; a key decides none, so it gets no rows."""
    return ok(request, ctx.services.reference_proposals.waiting(ctx.actor))


@router.get(MATERIAL, response_model=Envelope[ReferenceMaterialOut])
def read_reference_material(
    board_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """The current revision and the proposal waiting for a person, each null when there is
    none."""
    return ok(request, ctx.services.board_reference.read(ctx.actor, board_id))


@router.put(MATERIAL, response_model=Envelope[ReferenceWrittenOut])
def write_reference_material(
    board_id: str,
    payload: ReferenceMaterialWrite,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """A signed-in person's text becomes current at once; a key's becomes a proposal (409
    document_stale over another revision, 422 reference_too_long)."""
    written = ctx.services.board_reference.write(
        ctx.actor, board_id, payload.content, payload.expected_revision_id
    )
    return ok(request, written)


@router.post(f"{MATERIAL}/{{revision_id}}/approve", response_model=Envelope[ReferenceMaterialOut])
def approve_reference_material(
    board_id: str,
    revision_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """A person makes the open proposal current (403 human_action_required for a key, 409
    reference_proposal_closed once it was replaced or decided, 409 reference_changed once the
    text it was written over is no longer current)."""
    approved = ctx.services.board_reference.approve(ctx.actor, board_id, revision_id=revision_id)
    return ok(request, approved)


@router.post(f"{MATERIAL}/{{revision_id}}/reject", response_model=Envelope[ReferenceMaterialOut])
def reject_reference_material(
    board_id: str,
    revision_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """A person turns the open proposal down (403 human_action_required for a key, 409
    reference_proposal_closed once it was replaced or decided)."""
    rejected = ctx.services.board_reference.reject(ctx.actor, board_id, revision_id=revision_id)
    return ok(request, rejected)
