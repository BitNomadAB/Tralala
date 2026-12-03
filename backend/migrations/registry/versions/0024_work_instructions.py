"""A person's saved work instructions: texts that tell an agent how far its work goes.

``work_instructions`` holds one row per instruction a person saved: a name (unique per person,
case-insensitive as SQLite's NOCASE compares) and the text an agent reads. A Loop takes a copy of
the text into its own board database, so editing or deleting a row here changes no Loop.

``actor_id`` CASCADEs: the list is the person's own and goes with the account. The unique key
starts with ``actor_id`` and serves both that foreign key and the read of one person's list.

Revision ID: 0024_work_instructions
Revises: 0023_private_log
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_work_instructions"
down_revision: str | None = "0023_private_log"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "work_instructions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(collation="NOCASE"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_work_instructions"),
        sa.UniqueConstraint("actor_id", "name", name="uq_work_instructions_actor_name"),
        # CASCADE: a person's list of work instructions is their own and goes with the account.
        sa.ForeignKeyConstraint(
            ["actor_id"], ["actors.id"], name="fk_work_instructions_actor", ondelete="CASCADE"
        ),
        sqlite_strict=True,
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
