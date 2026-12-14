"""A Loop's review column, and every return of a Ticket's work.

``lists.is_review`` (INTEGER 0/1, NOT NULL, default 0, named CHECK) marks the column where a Loop's
finished work is reviewed; a person sends a Ticket back only from there. The partial unique index
``ux_lists_review`` holds at most one marked active column per Loop; an archived column may keep its
mark, and restoring it next to another marked column drops its own (``ListService.restore``). The
revision marks, in every Loop, the one active column whose name is ``Review`` (trimmed, any case),
and none in a Loop with no such column or with several; a new Loop marks its column the same way
when it is created (``services/loops.py``).

``ticket_returns`` (STRICT) records each time a person sent a Ticket back: the Ticket, its Loop, the
column it was sent back from, the reason, who and when. ``resolved_at`` is NULL while the return is
open and is set when the Ticket is completed again (or sent back again); the partial unique index
``ux_ticket_returns_open`` holds at most one open return per Ticket. ``actor_id`` names an actor in
the registry, which no constraint can reach (``tools/dbgen/rules.py``); ``actor_name`` is the name
at the time.

Revision ID: 0032_review_column_and_returns
Revises: 0031_board_reference_material
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032_review_column_and_returns"
down_revision: str | None = "0031_board_reference_material"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

# The name test ``services/ticket_completion.is_review_name`` makes: the name without the
# whitespace around it, compared without case (``lower`` folds the ASCII letters "review" has).
_MARK_REVIEW = (
    "UPDATE lists SET is_review = 1"
    " WHERE archived_at IS NULL AND lower(trim(name, ' ' || char(9, 10, 13))) = 'review'"
    " AND loop_id IN (SELECT loop_id FROM lists"
    " WHERE archived_at IS NULL AND lower(trim(name, ' ' || char(9, 10, 13))) = 'review'"
    " GROUP BY loop_id HAVING COUNT(*) = 1)"
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE lists ADD COLUMN is_review INTEGER NOT NULL DEFAULT 0 "
        "CONSTRAINT ck_lists_is_review CHECK (is_review IN (0, 1))"
    )
    op.create_index(
        "ux_lists_review",
        "lists",
        ["loop_id"],
        unique=True,
        sqlite_where=sa.text("is_review = 1 AND archived_at IS NULL"),
    )
    op.execute(_MARK_REVIEW)

    op.create_table(
        "ticket_returns",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("card_id", sa.Text(), nullable=False),
        sa.Column("loop_id", sa.Text(), nullable=False),
        sa.Column("from_list_id", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Text(), nullable=False),
        sa.Column("actor_name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("resolved_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "length(trim(reason)) >= 1 AND length(reason) <= 2000",
            name="ck_ticket_returns_reason",
        ),
        # CASCADE: a return is part of its Ticket's history and goes with the Ticket, as its
        # comments do.
        sa.ForeignKeyConstraint(
            ["card_id"], ["cards.id"], name="fk_ticket_returns_card", ondelete="CASCADE"
        ),
        # CASCADE: a Loop deletes its Tickets and their returns together, and RESTRICT would make
        # that depend on the order SQLite visits the tables (docs/database.md).
        sa.ForeignKeyConstraint(
            ["loop_id"], ["loops.id"], name="fk_ticket_returns_loop", ondelete="CASCADE"
        ),
        # SET NULL: the column the Ticket was sent back from is only where it stood; deleting the
        # column keeps the return and its reason.
        sa.ForeignKeyConstraint(
            ["from_list_id"], ["lists.id"], name="fk_ticket_returns_from_list", ondelete="SET NULL"
        ),
        sqlite_strict=True,
    )
    op.create_index("ix_ticket_returns_card", "ticket_returns", ["card_id", "created_at"])
    op.create_index(
        "ux_ticket_returns_open",
        "ticket_returns",
        ["card_id"],
        unique=True,
        sqlite_where=sa.text("resolved_at IS NULL"),
    )
    op.create_index("ix_ticket_returns_loop", "ticket_returns", ["loop_id"])
    op.create_index("ix_ticket_returns_from_list", "ticket_returns", ["from_list_id"])
    op.create_index("ix_ticket_returns_actor", "ticket_returns", ["actor_id"])


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
