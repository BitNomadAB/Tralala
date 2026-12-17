"""A completed Loop's stored files cannot be updated or deleted, by the database either.

AGENTS.md rule 11b promises an immutable, hashed snapshot of every completed Loop, and revision
``0039`` makes SQLite refuse a change of the ``loop_history`` row. The files stored beside it in
``loop_history_artifacts`` (each with its hash, its inclusion and, when included, its bytes) were
only named in the snapshot's manifest, so a changed or removed file was detectable but not refused.
These two triggers make SQLite refuse the change itself, the same way.

Nothing in the application changes a stored file once it is written: finalization inserts the
rows right after the history row, and the import of an older Loop stores none. No code deletes a
history row, and its own trigger refuses a DELETE before the ``ON DELETE CASCADE`` of
``loop_history_artifacts.history_id`` could reach a file; the migration runner rebuilds a table
with foreign keys off, so dropping the old copy of ``loop_history`` cascades nothing either. A
board is removed, and a backup restored, as a whole file. A revision that rebuilds
``loop_history_artifacts`` drops these triggers with the old table; ``python -m tools.dbgen`` stops
a revision that leaves the table without them, so such a revision creates them again.

The refusal names ``loop_history_artifacts_sealed`` so a log line says what was refused. The
triggers change no row and the table exists since ``0008`` and was never rebuilt, so the revision
cannot fail on an existing board.

Revision ID: 0042_sealed_loop_history_artifacts
Revises: 0041_mention_job_model
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0042_sealed_loop_history_artifacts"
down_revision: str | None = "0041_mention_job_model"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

_NEVER_UPDATED = """
CREATE TRIGGER loop_history_artifacts_never_updated BEFORE UPDATE ON loop_history_artifacts BEGIN
    SELECT RAISE(ABORT, 'loop_history_artifacts_sealed: a completed Loop''s files never change');
END
"""

_NEVER_DELETED = """
CREATE TRIGGER loop_history_artifacts_never_deleted BEFORE DELETE ON loop_history_artifacts BEGIN
    SELECT RAISE(ABORT, 'loop_history_artifacts_sealed: a completed Loop''s files never change');
END
"""


def upgrade() -> None:
    op.execute(_NEVER_UPDATED)
    op.execute(_NEVER_DELETED)


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
