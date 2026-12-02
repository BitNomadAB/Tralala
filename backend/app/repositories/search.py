"""Ticket search inside one Loop: SQLite's FTS5 index when the board has it, ``LIKE`` otherwise.

FTS5 is an accelerator, not part of the schema: a runtime without it creates no index, and the
search falls back to ``LIKE``. Whether a board has the index is a property of its database file, so
it is asked of ``FullTextIndex`` (``BoardDatabaseManager``), not of a reader.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from ..db.generated.board import CardsRow, LoopsRow


class FullTextIndex(Protocol):
    def fts_available(self, board_id: str) -> bool:
        """Whether the board's database has the FTS5 card index; the first question creates the
        index when SQLite supports FTS5."""
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class CardSearch:
    """The cards of one Loop a search asks for; every field that is set narrows the result."""

    loop_id: str
    match: str | None = None
    """An FTS5 ``MATCH`` expression over the title and the description; needs the index."""
    contains: str | None = None
    """Text in the title or the description (SQL ``LIKE``, so ``%`` and ``_`` are wildcards)."""
    include_archived: bool = False
    priority: str | None = None
    label: str | None = None
    """A label's id or name."""
    completed: bool | None = None
    overdue_at: str | None = None
    """Open cards due before this moment."""
    list_id: str | None = None


# Where a Ticket holds a text, the first that does in this order.
type FoundIn = Literal["title", "description", "comment"]


@dataclass(frozen=True, slots=True, kw_only=True)
class MentioningCard:
    """A Ticket that holds a text, with its Loop and where the text was found."""

    card: CardsRow
    loop: LoopsRow
    found_in: FoundIn


class CardSearchRepository(Protocol):
    def count(self, search: CardSearch) -> int: ...

    def page(self, search: CardSearch, *, limit: int, offset: int) -> list[CardsRow]:
        """``limit`` cards from ``offset``, the most recently updated first, then by id."""
        ...

    def mentioning(
        self, text: str, *, exclude: Sequence[str], limit: int
    ) -> list[MentioningCard]:
        """The board's Tickets, other than those in ``exclude``, whose title, description or a
        comment holds ``text`` as it is written (ASCII letters ignore case), in every Loop and
        archived ones included, read in one statement with each one's Loop: one row per Ticket with
        the first of title, description, comment that holds it (``FoundIn``), the most recently
        updated first, then by id, at most ``limit``. No index holds the text, so the cards and
        their comments are scanned; a deleted comment is gone and never counts."""
        ...
