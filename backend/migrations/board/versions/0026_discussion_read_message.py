"""A read marker remembers the newest message the reader had, not only the second it was set.

``discussion_reads.last_read_at`` holds the server's clock in whole seconds, and so does every
message's ``created_at``, so a reply written in the same second as the marker was never new for the
reader. ``last_read_message_id`` names the newest message of the thread when the marker was set,
taken in the same transaction that writes the marker; a message is new for the reader when it was
written after that one (its rowid is larger), whatever second it carries. NULL means the thread held
no message when it was read, so every message is new. ``last_read_at`` stays: a failed run is still
compared with it, and the API answers it.

The markers set before this revision get the newest message written by their second, which is what
they counted as read until now. ``discussion_reads`` is rebuilt by reflection to add the foreign
key, as 0022 rebuilt ``discussion_messages``; the rebuild keeps the table STRICT.

Revision ID: 0026_discussion_read_message
Revises: 0025_loop_work_instruction
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_discussion_read_message"
down_revision: str | None = "0025_loop_work_instruction"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # SET NULL: a message goes only with its thread (CASCADE), which takes the marker with it, so
    # the action never runs in practice; RESTRICT would make that delete depend on the order SQLite
    # removes the thread's children in, and CASCADE would drop a marker over one message.
    with op.batch_alter_table("discussion_reads", recreate="always") as batch:
        batch.add_column(sa.Column("last_read_message_id", sa.Text(), nullable=True))
        batch.create_foreign_key(
            "fk_discussion_reads_last_read_message",
            "discussion_messages",
            ["last_read_message_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index(
        "ix_discussion_reads_last_read_message", "discussion_reads", ["last_read_message_id"]
    )
    op.execute(
        "UPDATE discussion_reads SET last_read_message_id = ("
        "SELECT m.id FROM discussion_messages m"
        " WHERE m.discussion_id = discussion_reads.discussion_id"
        " AND m.created_at <= discussion_reads.last_read_at"
        " ORDER BY m.rowid DESC LIMIT 1)"
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
