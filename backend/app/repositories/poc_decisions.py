"""POC decisions and what is missing from a person, as ``PocDecisionService`` and the Loop
summaries use them."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Protocol

from ..db.generated.board import POC_DECISIONS_COLUMNS, PocDecisionsRow


@dataclass(frozen=True, slots=True, kw_only=True)
class PocDecisionMark:
    """What a Loop summary counts of one record: its Loop and Ticket, its kind and status, and
    whether other work builds on it (``builds_on`` is not empty)."""

    loop_id: str
    card_id: str | None
    kind: str
    status: str
    built_on: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class PocDecisionAnswer:
    """A person's answer as it is stored: the new status, the feedback (empty for OK), the Ticket
    the feedback became (``None`` for OK) and who answered when; for an answer that came through a
    key, how the key carried it (``editor_form`` or ``fasttrack_key``) and the key's name, both
    ``None`` for an answer a signed-in person gave in Tralala."""

    status: str
    feedback: str
    feedback_card_id: str | None
    answered_by_actor_id: str
    answered_by_name: str
    answered_at: str
    answered_through_channel: str | None = None
    answered_through_key_name: str | None = None


class PocDecisionRepository(Protocol):
    def get(self, decision_id: str) -> PocDecisionsRow | None: ...

    def by_key_any_case(self, key: str) -> PocDecisionsRow | None:
        """The record that carries this key (unique on the board), with ASCII letter case ignored
        (``COLLATE NOCASE``), answered ones included."""
        ...

    def for_loop(self, loop_id: str) -> list[PocDecisionsRow]:
        """The Loop's records by sequence, answered ones included."""
        ...

    def marks(self, loop_ids: Collection[str]) -> list[PocDecisionMark]:
        """The records of those Loops, by Loop and sequence, as a Loop summary counts them: one
        read for every Loop shown, and none of a Loop that is not."""
        ...

    def add(self, row: PocDecisionsRow) -> None: ...

    def answer(self, decision_id: str, answer: PocDecisionAnswer) -> None: ...


__all__ = [
    "POC_DECISIONS_COLUMNS",
    "PocDecisionAnswer",
    "PocDecisionMark",
    "PocDecisionRepository",
]
