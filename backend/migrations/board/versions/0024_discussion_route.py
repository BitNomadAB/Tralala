"""A global thread's route: where the organisation's roles, its opener or a person point it.

A question asked in the global threads belongs to no project, but its answer often says where it
does belong: a project board, a code repository, a registered agent. ``route_json`` holds that
route as the names were checked against the installation's overview, a JSON object of three lists
(``boards``, ``repositories``, ``agents``) of ``{"id", "name"}``; ``{}`` (every thread before this
revision, and every thread nobody routed) is no route, so the thread stays global. The ids name
rows of the registry, which no constraint of a board database can reach, so they live inside the
JSON and no column of their own needs a key. ``route_source`` says who set the route (``role``,
``opener`` or ``person``; NULL while there is none) and ``route_changed_at`` when.

Revision ID: 0024_discussion_route
Revises: 0023_poc_decisions
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_discussion_route"
down_revision: str | None = "0023_poc_decisions"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "discussion_threads",
        sa.Column("route_json", sa.Text(), nullable=False, server_default="{}"),
    )
    op.add_column("discussion_threads", sa.Column("route_source", sa.Text(), nullable=True))
    op.add_column("discussion_threads", sa.Column("route_changed_at", sa.Text(), nullable=True))


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
