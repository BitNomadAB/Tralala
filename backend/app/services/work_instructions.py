"""A person's saved work instructions: their own texts a Loop's work instruction is copied from.

Every signed-in person keeps a list of their own, whatever their role, and only their own: another
person's instruction is not found (``404 work_instruction_not_found``), and a key, whatever rights
it holds, is refused (``403 human_action_required``). A name holds 1 to 60 characters on one line
and a text 1 to 1000 characters, both once trimmed (``loop_work_instruction``), a breach is ``422
work_instruction_invalid``; a name is the person's once, case-insensitive (``409
work_instruction_name_taken``), and a person keeps at most ``SAVED_WORK_INSTRUCTIONS_MAX`` (``409
work_instruction_limit`` for one more).

A Loop that took one of these holds a copy of its text (``LoopWorkInstructionService``), so editing
or deleting a saved instruction changes no Loop. The service reaches the registry only through the
registry unit of work; the clock and the id source are passed in.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Final, TypedDict
from uuid import uuid4

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import Conflict, NotFound
from ..db.generated.registry import WorkInstructionsRow
from ..repositories.errors import ConstraintViolationError
from ..repositories.registry import RegistryUnitOfWork
from .loop_work_instruction import WorkInstructionRefusal, name_problems, text_problems

SAVED_WORK_INSTRUCTIONS_MAX: Final = 20
WORK_INSTRUCTION_NAME_TAKEN: Final = "work_instruction_name_taken"
WORK_INSTRUCTION_LIMIT: Final = "work_instruction_limit"
WORK_INSTRUCTION_NOT_FOUND: Final = "work_instruction_not_found"
_ACTION: Final = "Keeping your own work instructions"


class SavedWorkInstruction(TypedDict):
    id: str
    name: str
    text: str
    created_at: str
    updated_at: str


class SavedWorkInstructionDeleted(TypedDict):
    id: str
    deleted: bool


def saved_entry(row: WorkInstructionsRow) -> SavedWorkInstruction:
    return {
        "id": row.id,
        "name": row.name,
        "text": row.text,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def checked_saved(name: str, text: str) -> tuple[str, str]:
    """The trimmed name and text, or ``422 work_instruction_invalid`` with every problem."""
    problems = [*name_problems(name), *text_problems(text)]
    if problems:
        raise WorkInstructionRefusal(problems)
    return name.strip(), text.strip()


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid4())


def _name_taken(name: str) -> Conflict:
    return Conflict(
        "You already have a work instruction with this name",
        code=WORK_INSTRUCTION_NAME_TAKEN,
        details={"name": name},
    )


class WorkInstructionService:
    def __init__(
        self,
        store: RegistryUnitOfWork,
        *,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
    ) -> None:
        self.store = store
        self._clock = clock
        self._new_id = new_id

    def list(self, actor: ActorContext) -> list[SavedWorkInstruction]:
        """The person's own, by name."""
        actor.require_human(_ACTION)
        with self.store.reader() as repos:
            return [saved_entry(row) for row in repos.work_instructions.of_actor(actor.actor_id)]

    def create(self, actor: ActorContext, name: str, text: str) -> SavedWorkInstruction:
        actor.require_human(_ACTION)
        name, text = checked_saved(name, text)
        now = iso_utc(self._clock())
        row = WorkInstructionsRow(
            id=self._new_id(),
            actor_id=actor.actor_id,
            name=name,
            text=text,
            created_at=now,
            updated_at=now,
        )
        try:
            with self.store.writer() as repos:
                held = repos.work_instructions.count(actor.actor_id)
                if held >= SAVED_WORK_INSTRUCTIONS_MAX:
                    raise Conflict(
                        f"You already have {held} work instructions; delete one before saving "
                        "another",
                        code=WORK_INSTRUCTION_LIMIT,
                        details={"limit": SAVED_WORK_INSTRUCTIONS_MAX, "count": held},
                    )
                repos.work_instructions.add(row)
        except ConstraintViolationError as exc:
            raise _name_taken(name) from exc
        return saved_entry(row)

    def update(
        self,
        actor: ActorContext,
        instruction_id: str,
        *,
        name: str | None = None,
        text: str | None = None,
    ) -> SavedWorkInstruction:
        """A new name, a new text or both; what is not given stays."""
        actor.require_human(_ACTION)
        try:
            with self.store.writer() as repos:
                current = self._require(repos.work_instructions.get(actor.actor_id, instruction_id))
                new_name, new_text = checked_saved(
                    current.name if name is None else name,
                    current.text if text is None else text,
                )
                if (new_name, new_text) == (current.name, current.text):
                    return saved_entry(current)
                changed = current.__replace__(
                    name=new_name, text=new_text, updated_at=iso_utc(self._clock())
                )
                repos.work_instructions.update(changed)
        except ConstraintViolationError as exc:
            raise _name_taken(name or "") from exc
        return saved_entry(changed)

    def delete(self, actor: ActorContext, instruction_id: str) -> SavedWorkInstructionDeleted:
        """Remove one of the person's own; a Loop that took its text keeps its copy."""
        actor.require_human(_ACTION)
        with self.store.writer() as repos:
            self._require(repos.work_instructions.get(actor.actor_id, instruction_id))
            repos.work_instructions.delete(actor.actor_id, instruction_id)
        return {"id": instruction_id, "deleted": True}

    @staticmethod
    def _require(row: WorkInstructionsRow | None) -> WorkInstructionsRow:
        if row is None:
            raise NotFound("Work instruction not found", code=WORK_INSTRUCTION_NOT_FOUND)
        return row


__all__ = [
    "SAVED_WORK_INSTRUCTIONS_MAX",
    "WORK_INSTRUCTION_LIMIT",
    "WORK_INSTRUCTION_NAME_TAKEN",
    "WORK_INSTRUCTION_NOT_FOUND",
    "SavedWorkInstruction",
    "SavedWorkInstructionDeleted",
    "WorkInstructionService",
    "checked_saved",
    "saved_entry",
]
