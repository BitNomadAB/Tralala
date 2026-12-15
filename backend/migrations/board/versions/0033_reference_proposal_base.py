"""A proposal for the reference material names the current text it was written over.

``board_reference_revisions.base_revision_id`` (TEXT, NULL) is, on a key's proposal, the revision
that was current when the key wrote it, and NULL when the board had no material then. A person
approves a proposal only while that revision is still the current one (``409 reference_changed``
otherwise), so a person's later edit of the material is never replaced by a text written before it
(``services/board_reference.py``). A person's own revision is current at once and names none.

The rows written before this revision keep NULL: nothing recorded which text they were written
over. The service tells them apart from a proposal written over no material by the revision
numbers alone, which are given in the order the revisions were written.

``ADD COLUMN``, not a rebuild: SQLite appends a nullable column with its foreign key in place, and
the table stays STRICT. The key points at the same table and is RESTRICT, the default: a revision
is never deleted, and a proposal's base must stay readable while the proposal is.

Revision ID: 0033_reference_proposal_base
Revises: 0032_review_column_and_returns
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0033_reference_proposal_base"
down_revision: str | None = "0032_review_column_and_returns"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE board_reference_revisions ADD COLUMN base_revision_id TEXT"
        " CONSTRAINT fk_board_reference_revisions_base"
        " REFERENCES board_reference_revisions (id) ON DELETE RESTRICT"
    )
    op.create_index(
        "ix_board_reference_revisions_base", "board_reference_revisions", ["base_revision_id"]
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
