"""The card search index is written again only when a Ticket's title or description changes.

``cards_fts_au`` kept the FTS5 index of ``cards`` in step by deleting and inserting a card's index
row on every update of the card: a move, an assignment, a wait, a summary and every version bump
rewrote the indexed text, whose cost grows with the description. ``app/storage/schema/fts.py`` now
creates it as ``AFTER UPDATE OF title, description``, the two columns the index holds.

``ensure_fts`` creates the triggers with ``IF NOT EXISTS``, so a board that has the older trigger
would keep it. This revision drops it; ``ensure_fts`` creates the new one once the upgrade is
committed and, because a trigger was missing, rebuilds the index, which also takes in any change
made between the two. A board without FTS5 has no such trigger, and the drop does nothing.

The search index is not part of the schema contract (see ``fts.py``); dropping one of its triggers
is the only DDL this revision runs.

Revision ID: 0038_card_search_trigger_on_text
Revises: 0037_card_value_checks
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0038_card_search_trigger_on_text"
down_revision: str | None = "0037_card_value_checks"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS cards_fts_au")


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
