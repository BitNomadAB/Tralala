"""Soft deletion for discussion threads and human-readable views on conversation surfaces.

Adds nullable ``deleted_at`` to ``discussion_threads`` so mistaken threads can be soft-deleted
without breaking ``fk_discussion_threads_parent`` or audit history, and adds nullable human-view
columns (``human_goal`` on ``discussion_threads``, ``human_content`` on ``discussion_messages``,
``comments`` and ``loop_notes``) so AI-written entries carry both their technical text and a
plain-language summary for people while existing rows and human-authored entries keep NULL.

Revision ID: 0028_conversation_views_and_thread_delete
Revises: 0027_private_threads
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_conversation_views_and_thread_delete"
down_revision: str | None = "0027_private_threads"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("discussion_threads", sa.Column("deleted_at", sa.Text(), nullable=True))
    op.add_column("discussion_threads", sa.Column("human_goal", sa.Text(), nullable=True))
    op.add_column("discussion_messages", sa.Column("human_content", sa.Text(), nullable=True))
    op.add_column("comments", sa.Column("human_content", sa.Text(), nullable=True))
    op.add_column("loop_notes", sa.Column("human_content", sa.Text(), nullable=True))
    op.create_index("ix_discussion_threads_deleted", "discussion_threads", ["deleted_at"])


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
