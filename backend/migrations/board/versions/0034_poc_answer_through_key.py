"""A POC decision answered through a key says so on its row.

``poc_decisions.answered_through_channel`` (TEXT, NULL, CHECK ``editor_form`` or
``fasttrack_key``) and ``poc_decisions.answered_through_key_name`` (TEXT, NULL) are, for an answer
a person gave through a key (the editor form, or a Fasttrack key in chat), how the key carried it
and the key's name at the time; both are NULL for an answer a signed-in person gave in Tralala, for
an open record and for every answer stored before this revision. The CHECK on the name holds the
two set or NULL together. ``answered_by_name`` stays the key's owner, whose decision it is
(``services/poc_decisions.py``).

The key is named by its name only, as the activity entry's ``taken_through`` names it for people:
the columns are plain text, not a key to the registry's credentials.

``ADD COLUMN`` with a column CHECK, not a rebuild: SQLite appends nullable columns in place, and
the table stays STRICT. The CHECKs are written out because Alembic's ``add_column`` drops a
column's CHECK on SQLite.

Revision ID: 0034_poc_answer_through_key
Revises: 0033_reference_proposal_base
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0034_poc_answer_through_key"
down_revision: str | None = "0033_reference_proposal_base"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE poc_decisions ADD COLUMN answered_through_channel TEXT"
        " CONSTRAINT ck_poc_decisions_answered_through_channel CHECK"
        " (answered_through_channel IS NULL"
        " OR answered_through_channel IN ('editor_form', 'fasttrack_key'))"
    )
    op.execute(
        "ALTER TABLE poc_decisions ADD COLUMN answered_through_key_name TEXT"
        " CONSTRAINT ck_poc_decisions_answered_through_key_name CHECK"
        " ((answered_through_key_name IS NULL) = (answered_through_channel IS NULL))"
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
