"""A board's reference material: the board's own guidance to its agents, kept as revisions.

``board_reference_revisions`` holds every text that was ever written for the board's reference
material, one row a revision, numbered on the board (``revision_number``, unique). A revision's
text never changes; only its ``status`` moves: ``current`` (the text the agents get; at most one),
``proposed`` (a key's text waiting for a person; at most one), ``rejected`` (a person turned it
down) or ``superseded`` (a later revision took its place). The two partial unique indexes hold the
"at most one" in the schema. ``content`` holds at most 20 000 characters, as the service refuses a
longer text before it is stored.

``discussion_reference`` remembers which revision was current when a thread was opened, so every
round of that thread hands its agents the same text however often the material changes later. A
thread opened while the board had no material has no row. The text itself stays in the revision,
which is never edited.

``author_actor_id`` and ``decided_by_actor_id`` name actors in the registry, which no constraint
can reach (``tools/dbgen/rules.py`` lists them, as it lists ``poc_decisions.created_by_actor_id``);
the names beside them are the names at the time.

Revision ID: 0031_board_reference_material
Revises: 0030_planless_loop_stage
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_board_reference_material"
down_revision: str | None = "0030_planless_loop_stage"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "board_reference_revisions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("author_actor_id", sa.Text(), nullable=False),
        sa.Column("author_type", sa.Text(), nullable=False),
        sa.Column("author_name", sa.Text(), nullable=False),
        sa.Column("decided_by_actor_id", sa.Text(), nullable=True),
        sa.Column("decided_by_name", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('current', 'proposed', 'rejected', 'superseded')",
            name="ck_board_reference_revisions_status",
        ),
        sa.CheckConstraint(
            "revision_number >= 1", name="ck_board_reference_revisions_revision_number"
        ),
        sa.CheckConstraint(
            "length(content) <= 20000", name="ck_board_reference_revisions_content_length"
        ),
        # A proposal waits for a person, so it carries no decision; a rejection always does.
        sa.CheckConstraint(
            "status <> 'proposed' OR decided_at IS NULL",
            name="ck_board_reference_revisions_open_proposal",
        ),
        sa.CheckConstraint(
            "status <> 'rejected' OR decided_at IS NOT NULL",
            name="ck_board_reference_revisions_rejection_decided",
        ),
        sqlite_strict=True,
    )
    op.create_index(
        "ux_board_reference_revisions_number",
        "board_reference_revisions",
        ["revision_number"],
        unique=True,
    )
    op.create_index(
        "ux_board_reference_revisions_current",
        "board_reference_revisions",
        ["status"],
        unique=True,
        sqlite_where=sa.text("status = 'current'"),
    )
    op.create_index(
        "ux_board_reference_revisions_proposed",
        "board_reference_revisions",
        ["status"],
        unique=True,
        sqlite_where=sa.text("status = 'proposed'"),
    )
    op.create_index(
        "ix_board_reference_revisions_author", "board_reference_revisions", ["author_actor_id"]
    )
    op.create_index(
        "ix_board_reference_revisions_decided_by",
        "board_reference_revisions",
        ["decided_by_actor_id"],
    )

    op.create_table(
        "discussion_reference",
        sa.Column("discussion_id", sa.Text(), primary_key=True),
        sa.Column("reference_revision_id", sa.Text(), nullable=False),
        sa.Column("captured_at", sa.Text(), nullable=False),
        # CASCADE: the row is part of its thread and goes with it, as the thread's participants
        # and messages do.
        sa.ForeignKeyConstraint(
            ["discussion_id"],
            ["discussion_threads.id"],
            name="fk_discussion_reference_discussion",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reference_revision_id"],
            ["board_reference_revisions.id"],
            name="fk_discussion_reference_revision",
            ondelete="RESTRICT",
        ),
        sqlite_strict=True,
    )
    op.create_index(
        "ix_discussion_reference_revision", "discussion_reference", ["reference_revision_id"]
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
