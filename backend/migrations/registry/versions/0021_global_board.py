"""One board per installation is the global one: the home of threads that belong to no project.

A global thread is an ordinary board-level discussion on that board, so everything that exists for
discussions (rounds, notices, inbox, events, backups) serves it unchanged; the services keep the
board out of every list of projects and refuse what would make it one (archive, delete, export,
duplicate, a template from it, a Loop). The application creates it at start when it is missing.

``is_global`` is a flag as the convention stores one: an INTEGER 0/1 with a named CHECK. Every
board already registered is a project board and takes 0. The partial unique index holds at most
one row at 1, so the schema itself refuses a second global board; the rows at 0 are not in the
index at all.

The table is rebuilt through ``batch_alter_table`` from its current shape written out (the shape
``0002_board_migration_state`` left), so the rebuild does not depend on SQLite constraint
reflection and keeps ``ck_boards_status`` exactly.

Revision ID: 0021_global_board
Revises: 0020_agent_supports_tools
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_global_board"
down_revision: str | None = "0020_agent_supports_tools"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

# The table as 0002 left it, so batch mode copies it without reflecting its constraints.
boards_before = sa.Table(
    "boards",
    sa.MetaData(),
    sa.Column("id", sa.String(), primary_key=True),
    sa.Column("name", sa.String(), nullable=False),
    sa.Column("description", sa.String(), nullable=False, server_default=""),
    sa.Column("status", sa.String(), nullable=False),
    sa.Column("created_at", sa.String(), nullable=False),
    sa.Column("updated_at", sa.String(), nullable=False),
    sa.Column("archived_at", sa.String(), nullable=True),
    sa.Column("schema_version", sa.Integer(), nullable=False),
    sa.Column("schema_revision", sa.String(), nullable=True),
    sa.CheckConstraint(
        "status IN ('active','archived','maintenance','error','migration_failed')",
        name="ck_boards_status",
    ),
)


def upgrade() -> None:
    with op.batch_alter_table("boards", copy_from=boards_before, recreate="always") as batch:
        batch.add_column(
            sa.Column("is_global", sa.Integer(), nullable=False, server_default="0")
        )
        batch.create_check_constraint("ck_boards_is_global", "is_global IN (0, 1)")
    op.create_index(
        "ux_boards_global",
        "boards",
        ["is_global"],
        unique=True,
        sqlite_where=sa.text("is_global = 1"),
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
