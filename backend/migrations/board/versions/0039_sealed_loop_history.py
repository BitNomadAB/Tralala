"""A completed Loop's history snapshot cannot be updated or deleted, by the database either.

AGENTS.md rule 11b promises an immutable, hashed snapshot of every completed Loop. The hash in
``content_hash`` lets a reader detect a changed snapshot; these two triggers make SQLite refuse the
change itself, so a later code path, a hand-run statement or a tool that rewrites ``envelope_json``
without its hash is stopped instead of only detected.

Nothing in the application changes a history row once it is written: finalization writes the row
with its final envelope and hash in one INSERT and its evidence rows after it, and the import of an
older Loop is one INSERT too. No code deletes a history row or a Loop (``loops.history_id`` and
``loop_history.loop_id`` RESTRICT each other); a board is removed as a whole file, and a backup is
restored as a whole file, so neither runs a statement against a row. A revision that rebuilds
``loop_history`` drops these triggers with the old table (the rebuild inserts into a new table and
drops the old one, and dropping a table fires no trigger); ``python -m tools.dbgen`` stops a
revision that leaves the table without them, so such a revision creates them again.

The refusal names ``loop_history_sealed`` so a log line says what was refused. There is no data to
change, so the revision cannot fail on an existing board.

Revision ID: 0039_sealed_loop_history
Revises: 0038_card_search_trigger_on_text
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0039_sealed_loop_history"
down_revision: str | None = "0038_card_search_trigger_on_text"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

_NEVER_UPDATED = """
CREATE TRIGGER loop_history_never_updated BEFORE UPDATE ON loop_history BEGIN
    SELECT RAISE(ABORT, 'loop_history_sealed: a completed Loop''s history never changes');
END
"""

_NEVER_DELETED = """
CREATE TRIGGER loop_history_never_deleted BEFORE DELETE ON loop_history BEGIN
    SELECT RAISE(ABORT, 'loop_history_sealed: a completed Loop''s history never changes');
END
"""


def upgrade() -> None:
    op.execute(_NEVER_UPDATED)
    op.execute(_NEVER_DELETED)


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
