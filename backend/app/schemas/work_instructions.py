"""A Loop's work instruction and a person's saved work instructions at the REST boundary.

The request models only bound what a request may carry; which fields a mode takes and the limits
of a name and a text are the service's (``services/loop_work_instruction.py``), so a breach names
each field and rule (``422 work_instruction_invalid``) instead of failing as a generic validation
error.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self, get_args

from pydantic import StringConstraints, model_validator

from .common import OutModel, StrictModel

WorkInstructionMode = Literal["default", "custom", "temporary"]
WORK_INSTRUCTION_MODES: tuple[str, ...] = get_args(WorkInstructionMode)

WORK_INSTRUCTION_INPUT_MAX_CHARS = 4000
"""The most a name or a text may carry in a request; the service holds both to far less."""

WorkInstructionInput = Annotated[
    str, StringConstraints(max_length=WORK_INSTRUCTION_INPUT_MAX_CHARS)
]


class LoopWorkInstructionUpdate(StrictModel):
    """``{"mode": "default"}``, ``{"mode": "custom", "name", "text"}`` or
    ``{"mode": "temporary", "text"}``; a field the mode does not take is refused by the service."""

    mode: WorkInstructionMode
    name: WorkInstructionInput | None = None
    text: WorkInstructionInput | None = None


class WorkInstructionOut(OutModel):
    """A Loop's work instruction; ``default_text`` is the default's text whatever the Loop holds."""

    mode: WorkInstructionMode
    name: str | None
    text: str
    is_default: bool
    default_text: str


class SavedWorkInstructionCreate(StrictModel):
    """A saved instruction: a name of 1 to 60 characters on one line, a text of 1 to 1000."""

    name: WorkInstructionInput
    text: WorkInstructionInput


class SavedWorkInstructionUpdate(StrictModel):
    """A new name, a new text or both."""

    name: WorkInstructionInput | None = None
    text: WorkInstructionInput | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.name is None and self.text is None:
            raise ValueError("give a name, a text or both")
        return self


class SavedWorkInstructionOut(OutModel):
    id: str
    name: str
    text: str
    created_at: str
    updated_at: str


class SavedWorkInstructionDeleted(OutModel):
    id: str
    deleted: bool


__all__ = [
    "WORK_INSTRUCTION_INPUT_MAX_CHARS",
    "WORK_INSTRUCTION_MODES",
    "LoopWorkInstructionUpdate",
    "SavedWorkInstructionCreate",
    "SavedWorkInstructionDeleted",
    "SavedWorkInstructionOut",
    "SavedWorkInstructionUpdate",
    "WorkInstructionMode",
    "WorkInstructionOut",
]
