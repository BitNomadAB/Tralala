"""A Loop's execution policy: gated (Strict default), analysis_gate or autopilot (Fasttrack).

``execution_policy`` records how planning transitions behave for this Loop when its board is in
Fasttrack mode:

- ``gated``: the classic Strict workflow (explicit approval of both analysis and RoadMap).
  Every existing Loop before this revision keeps ``gated``, and Strict boards always enforce
  ``gated`` regardless of any stored value.
- ``analysis_gate``: on a Fasttrack board, approving the analysis is the single planning gate
  and a validated RoadMap publishes automatically.
- ``autopilot``: on a Fasttrack board, the Loop progresses from Info through Analysis and
  validated RoadMap publication without pausing except for the Loop's stop list.

Revision ID: 0029_loop_execution_policy
Revises: 0028_conversation_views_and_thread_delete
Create Date: 2026-12-08
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0029_loop_execution_policy"
down_revision: str | None = "0028_conversation_views_and_thread_delete"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE loops ADD COLUMN execution_policy TEXT NOT NULL DEFAULT 'gated' "
        "CONSTRAINT ck_loops_execution_policy "
        "CHECK (execution_policy IN ('gated', 'analysis_gate', 'autopilot'))"
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
