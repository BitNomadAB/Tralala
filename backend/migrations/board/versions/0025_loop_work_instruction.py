"""A Loop's work instruction: how far an agent's work on the Loop goes in the repository.

``work_instruction_json`` holds what a person chose for the Loop: NULL is the default instruction
(every Loop before this revision, and every Loop nobody chose for), otherwise a JSON object,
``{"mode": "custom", "name", "text"}`` for one of the person's saved instructions or
``{"mode": "temporary", "text"}`` for a text written for this Loop alone. The text is a copy: a
saved instruction lives in the registry, which no constraint of a board database can reach, and a
later edit of it changes nothing a Loop already holds.

Revision ID: 0025_loop_work_instruction
Revises: 0024_discussion_route
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_loop_work_instruction"
down_revision: str | None = "0024_discussion_route"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("loops", sa.Column("work_instruction_json", sa.Text(), nullable=True))


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
