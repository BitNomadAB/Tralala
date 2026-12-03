"""A person's saved work instructions: registry rows a Loop's work instruction is copied from."""

from __future__ import annotations

from typing import Protocol

from ..db.generated.registry import WorkInstructionsRow


class WorkInstructionRepository(Protocol):
    def of_actor(self, actor_id: str) -> list[WorkInstructionsRow]:
        """The actor's own, by name (case-insensitive, as the column compares)."""
        ...

    def get(self, actor_id: str, instruction_id: str) -> WorkInstructionsRow | None:
        """The row only when it is the actor's own; another person's id finds nothing."""
        ...

    def count(self, actor_id: str) -> int: ...

    def add(self, row: WorkInstructionsRow) -> None:
        """Raises ``ConstraintViolationError`` when the actor already has the name."""
        ...

    def update(self, row: WorkInstructionsRow) -> None:
        """Rewrite the row's name, text and ``updated_at`` from ``row``, only when it is
        ``row.actor_id``'s; ``ConstraintViolationError`` when the actor already has the name."""
        ...

    def delete(self, actor_id: str, instruction_id: str) -> None:
        """Remove the row only when it is the actor's own."""
        ...
