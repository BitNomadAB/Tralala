"""A mention job records the model that answered it.

Adds nullable ``model`` to ``comment_mention_jobs``: the model the provider named in its answer
(else the one the call asked for), set when the job completes. NULL for a job that has not
completed, and for every job completed before this revision, whose model nobody recorded.

Revision ID: 0041_mention_job_model
Revises: 0035_discussion_message_edits
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041_mention_job_model"
down_revision: str | None = "0035_discussion_message_edits"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("comment_mention_jobs", sa.Column("model", sa.Text(), nullable=True))


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
