"""Version scope edits independently of last use and preserve their history."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_credential_changes"
down_revision: str | None = "0025_board_workflow_mode"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "api_credentials",
        sa.Column("scope_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_table(
        "credential_changes",
        sa.Column("credential_id", sa.Text(), nullable=False),
        sa.Column("scope_version", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Text(), nullable=False),
        sa.Column("actor_type", sa.Text(), nullable=False),
        sa.Column("old_scopes", sa.Text(), nullable=False),
        sa.Column("new_scopes", sa.Text(), nullable=False),
        sa.Column("changed_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("credential_id", "scope_version", name="pk_credential_changes"),
        sa.ForeignKeyConstraint(["credential_id"], ["api_credentials.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["actor_id"], ["actors.id"], ondelete="RESTRICT"),
        sqlite_strict=True,
    )
    op.create_index("ix_credential_changes_actor", "credential_changes", ["actor_id"])


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
