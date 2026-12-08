"""Board workflow mode (Strict vs Fasttrack) and default Loop execution policy.

Every project board starts in ``strict`` (the existing enterprise/team governance flow). A signed-in
person may opt a board into ``fasttrack`` and choose whether new Loops on that board default to
``analysis_gate`` (approve the analysis, then auto-publish the validated RoadMap) or ``autopilot``.
The global threads board always stays ``strict``.

Both columns are appended with ``ALTER TABLE ... ADD COLUMN`` and named ``CHECK`` constraints so
existing boards keep their data and migrate cleanly to ``strict`` / ``analysis_gate`` without
rebuilding ``boards`` or touching ``ux_boards_global``.

Revision ID: 0025_board_workflow_mode
Revises: 0024_work_instructions
Create Date: 2026-12-08
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0025_board_workflow_mode"
down_revision: str | None = "0024_work_instructions"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE boards ADD COLUMN workflow_mode TEXT NOT NULL DEFAULT 'strict'"
        " CONSTRAINT ck_boards_workflow_mode CHECK (workflow_mode IN ('strict', 'fasttrack'))"
    )
    op.execute(
        "ALTER TABLE boards ADD COLUMN default_execution_policy TEXT NOT NULL"
        " DEFAULT 'analysis_gate'"
        " CONSTRAINT ck_boards_default_execution_policy"
        " CHECK (default_execution_policy IN ('analysis_gate', 'autopilot'))"
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
