"""A Loop's work instruction, and the signed-in person's own saved work instructions."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from ...schemas.envelope import Envelope
from ...schemas.work_instructions import (
    LoopWorkInstructionUpdate,
    SavedWorkInstructionCreate,
    SavedWorkInstructionDeleted,
    SavedWorkInstructionOut,
    SavedWorkInstructionUpdate,
    WorkInstructionOut,
)
from ..deps import RequestContext, get_context, ok

router = APIRouter(tags=["loops"])
mine = APIRouter(tags=["auth"])

LOOP_INSTRUCTION = "/boards/{board_id}/loops/{loop_id}/work-instruction"
SAVED = "/auth/work-instructions"


@router.get(LOOP_INSTRUCTION, response_model=Envelope[WorkInstructionOut])
def read_work_instruction(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """The Loop's work instruction; is_default while no person has chosen one."""
    found = ctx.services.loop_work_instruction.read(ctx.actor, board_id, loop_id=loop_id)
    return ok(request, found)


@router.put(LOOP_INSTRUCTION, response_model=Envelope[WorkInstructionOut])
def write_work_instruction(
    board_id: str,
    loop_id: str,
    payload: LoopWorkInstructionUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """A person's choice (403 human_action_required for a key, 422 work_instruction_invalid)."""
    written = ctx.services.loop_work_instruction.write(
        ctx.actor,
        board_id,
        loop_id=loop_id,
        mode=payload.mode,
        name=payload.name,
        text=payload.text,
    )
    return ok(request, written)


@mine.get(SAVED, response_model=Envelope[list[SavedWorkInstructionOut]])
def list_work_instructions(
    ctx: Annotated[RequestContext, Depends(get_context)], request: Request
) -> dict[str, object]:
    """The signed-in person's own saved work instructions, by name."""
    return ok(request, ctx.services.work_instructions.list(ctx.actor))


@mine.post(SAVED, response_model=Envelope[SavedWorkInstructionOut], status_code=201)
def create_work_instruction(
    payload: SavedWorkInstructionCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """Save one (409 work_instruction_name_taken, 409 work_instruction_limit)."""
    created = ctx.services.work_instructions.create(ctx.actor, payload.name, payload.text)
    return ok(request, created)


@mine.patch(f"{SAVED}/{{instruction_id}}", response_model=Envelope[SavedWorkInstructionOut])
def update_work_instruction(
    instruction_id: str,
    payload: SavedWorkInstructionUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """A new name, text or both; a Loop that took the text keeps its copy."""
    changed = ctx.services.work_instructions.update(
        ctx.actor, instruction_id, name=payload.name, text=payload.text
    )
    return ok(request, changed)


@mine.delete(f"{SAVED}/{{instruction_id}}", response_model=Envelope[SavedWorkInstructionDeleted])
def delete_work_instruction(
    instruction_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """Delete one of the person's own; a Loop that took its text keeps its copy."""
    return ok(request, ctx.services.work_instructions.delete(ctx.actor, instruction_id))


__all__ = ["mine", "router"]
