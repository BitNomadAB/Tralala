"""A Loop that got its Tickets before Loops without a plan existed reads its true stage.

The stage is stored and recomputed when a Ticket is created, completed, archived or restored. A Loop
without a plan whose manual Tickets were all added before a Loop without a plan counted as under
way kept the stage it had then, ``draft``, until the next such write. This revision gives it the
stage ``compute_stage`` (``app/services/loops_stage.py``) gives it now: ``in_progress`` when one of
its manual Tickets that is not archived is completed, otherwise ``ready``.

Only a ``draft`` Loop is touched, and only when the rule applies: not completed or cancelled, no
implementation approval, no plan (neither a current plan nor an active one), no current revision
of an analysis or a RoadMap (Info alone does not count) and at least one manual Ticket that is not
archived. ``updated_at`` is left as it was: the Loop's content did not change.

Revision ID: 0030_planless_loop_stage
Revises: 0029_loop_execution_policy
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0030_planless_loop_stage"
down_revision: str | None = "0029_loop_execution_policy"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

_BACKFILL = (
    "UPDATE loops SET stage = CASE WHEN EXISTS ("
    "SELECT 1 FROM cards WHERE cards.loop_id = loops.id AND cards.kind = 'manual'"
    " AND cards.archived_at IS NULL AND cards.completed_at IS NOT NULL"
    ") THEN 'in_progress' ELSE 'ready' END"
    " WHERE stage = 'draft'"
    " AND completed_at IS NULL AND cancelled_at IS NULL"
    " AND implementation_approval_id IS NULL AND current_plan_id IS NULL"
    " AND NOT EXISTS (SELECT 1 FROM loop_plans"
    " WHERE loop_plans.loop_id = loops.id AND loop_plans.status = 'active')"
    " AND NOT EXISTS (SELECT 1 FROM loop_documents"
    " WHERE loop_documents.loop_id = loops.id AND loop_documents.is_current = 1"
    " AND loop_documents.kind IN ('analysis_ai', 'analysis', 'roadmap_ai', 'roadmap'))"
    " AND EXISTS (SELECT 1 FROM cards WHERE cards.loop_id = loops.id"
    " AND cards.kind = 'manual' AND cards.archived_at IS NULL)"
)


def upgrade() -> None:
    op.execute(_BACKFILL)


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
