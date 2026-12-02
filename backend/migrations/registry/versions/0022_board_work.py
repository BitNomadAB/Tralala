"""Which key has worked with which board, and when it last did.

``board_work`` holds one row per key's actor and board: ``worked_at`` is the last time a tool call
of that key named the board. The worker surface writes it (at most once a minute per pair, never
for the global board), and the organisation's roles read it to say who works where. A key counts as
working with a board for a window of days after its last call there (the setting
``board_work_window_days``); older rows stay and simply fall out of the window.

Both keys CASCADE: the row says something about an actor and a board and nothing without either.
An actor is disabled rather than deleted, so its rows normally stay until its board goes; deleting
a board removes its rows, as it removes its counters (``board_stats``).

The primary key starts with ``actor_id``, which serves that foreign key; ``ix_board_work_board``
starts with ``board_id`` and serves both its foreign key and the read of one board's keys within
the window.

Revision ID: 0022_board_work
Revises: 0021_global_board
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_board_work"
down_revision: str | None = "0021_global_board"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "board_work",
        sa.Column("actor_id", sa.Text(), nullable=False),
        sa.Column("board_id", sa.Text(), nullable=False),
        sa.Column("worked_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("actor_id", "board_id", name="pk_board_work"),
        # CASCADE: the row is about the actor's work and means nothing once the actor is gone.
        sa.ForeignKeyConstraint(
            ["actor_id"], ["actors.id"], name="fk_board_work_actor", ondelete="CASCADE"
        ),
        # CASCADE: deleting a board removes who worked with it, as it removes its counters.
        sa.ForeignKeyConstraint(
            ["board_id"], ["boards.id"], name="fk_board_work_board", ondelete="CASCADE"
        ),
        sqlite_strict=True,
    )
    op.create_index("ix_board_work_board", "board_work", ["board_id", "worked_at"])


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
