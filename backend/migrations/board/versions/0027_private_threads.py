"""A thread can be private: a follow-up out of a question, between named participants.

``discussion_threads.visibility`` is ``open`` (every thread before this revision, and every thread
opened the usual way) or ``private``. A private thread is opened out of a question on the same board
(``parent_discussion_id``); among the keys only its participants read it, while every signed-in
person reads every thread (``services/discussion_privacy.py``). ``closed_by_type`` says what kind of
actor closed a thread (``person``, ``key`` or ``agent``, the participant kinds); it stays NULL for a
thread nobody closed and for a private thread that counts as closed after its days of silence,
which is computed when it is read and never written by a job. The threads closed before this
revision were closed by their opener, the only one who could, so their kind is the opener's: a
person when the opener was a user, a key otherwise.

``discussion_participants.participant_type`` names the kind of each participant: ``agent`` (a local
role agent, by its agent id, the only kind before this revision), ``key`` (a worker key, by the
actor id its calls carry) or ``person`` (a user's actor id). Its ids name registry rows, so no key
can reach them (``tools/dbgen/rules.py`` lists ``participant_id``); a key or a person has no role,
so their rows carry no role prompt.

``discussion_threads`` is rebuilt the way 0022 rebuilt it: SQLite cannot add a foreign key or a
CHECK constraint in place, and the shape is given explicitly (``copy_from``) so the rebuild does
not depend on SQLite reflecting CHECK constraints. Its keys keep their names and actions (the
card's CASCADE, the origin comment's SET NULL), its three indexes are dropped before and created
after the rebuild, and its rows keep every value. The new columns come last. The parent key is
RESTRICT: a question is never deleted while a private thread points at it, and a thread goes only
with its Ticket, while a private thread and its question are on no Ticket.
``discussion_participants`` holds no collated column and no CHECK yet, so it is rebuilt by
reflection to take its CHECK. After the rebuild it gets ``ix_discussion_participants_participant``
on ``(participant_id, discussion_id)``: who reads a private thread and what waits for an actor in
the notices are asked by the participant (the private threads an actor takes part in, and whether
it takes part in one thread), which the index on ``discussion_id`` alone cannot answer without
scanning the table.

Revision ID: 0027_private_threads
Revises: 0026_discussion_read_message
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_private_threads"
down_revision: str | None = "0026_discussion_read_message"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

STATUSES = (
    "open",
    "discussing",
    "consensus_proposed",
    "human_review",
    "approved",
    "vetoed",
    "rework_requested",
    "unresolved",
    "cancelled",
    "closed",
)


# The table as revisions 0004, 0005, 0012, 0022 and 0024 left it.
threads_before = sa.Table(
    "discussion_threads",
    sa.MetaData(),
    sa.Column("id", sa.String(), primary_key=True),
    sa.Column("card_id", sa.String(), sa.ForeignKey("cards.id", ondelete="CASCADE")),
    sa.Column("title", sa.String(), nullable=False),
    sa.Column("goal", sa.String(), nullable=False),
    sa.Column("mode", sa.String(), nullable=False, server_default="manual"),
    sa.Column("status", sa.String(), nullable=False, server_default="open"),
    sa.Column("created_by_actor_id", sa.String(), nullable=False),
    sa.Column("created_by_type", sa.String(), nullable=False),
    sa.Column("created_by_name", sa.String(), nullable=False),
    sa.Column("max_rounds", sa.Integer(), nullable=False, server_default="3"),
    sa.Column("origin_comment_id", sa.String(), nullable=True),
    sa.Column("escalation_depth", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("created_at", sa.String(), nullable=False),
    sa.Column("updated_at", sa.String(), nullable=False),
    sa.Column("last_activity_at", sa.String(), nullable=False),
    sa.Column("round_count", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("run_state", sa.String(), nullable=False, server_default="idle"),
    sa.Column("tokens_used", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("elapsed_ms", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("closed_at", sa.Text(), nullable=True),
    sa.Column("closed_by_actor_id", sa.Text(), nullable=True),
    sa.Column("route_json", sa.Text(), nullable=False, server_default="{}"),
    sa.Column("route_source", sa.Text(), nullable=True),
    sa.Column("route_changed_at", sa.Text(), nullable=True),
    sa.CheckConstraint("mode IN ('manual','roundtable','autonomous')", name="ck_discussion_mode"),
    sa.CheckConstraint(
        "status IN ({})".format(",".join(f"'{value}'" for value in STATUSES)),
        name="ck_discussion_status",
    ),
    sa.ForeignKeyConstraint(
        ["origin_comment_id"],
        ["comments.id"],
        name="fk_discussion_threads_origin_comment",
        ondelete="SET NULL",
    ),
)

_THREAD_INDEXES = (
    ("ix_discussion_threads_card", ["card_id"]),
    ("ix_discussion_threads_status", ["status"]),
    ("ix_discussion_threads_origin_comment", ["origin_comment_id"]),
)


def upgrade() -> None:
    for name, _columns in _THREAD_INDEXES:
        op.drop_index(name, table_name="discussion_threads")
    with op.batch_alter_table(
        "discussion_threads", copy_from=threads_before, recreate="always"
    ) as batch:
        batch.add_column(
            sa.Column("visibility", sa.Text(), nullable=False, server_default="open")
        )
        batch.add_column(sa.Column("parent_discussion_id", sa.Text(), nullable=True))
        batch.add_column(sa.Column("closed_by_type", sa.Text(), nullable=True))
        batch.create_check_constraint(
            "ck_discussion_visibility", "visibility IN ('open','private')"
        )
        batch.create_check_constraint(
            "ck_discussion_closed_by_type",
            "closed_by_type IS NULL OR closed_by_type IN ('person','key','agent')",
        )
        batch.create_foreign_key(
            "fk_discussion_threads_parent",
            "discussion_threads",
            ["parent_discussion_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    for name, columns in _THREAD_INDEXES:
        op.create_index(name, "discussion_threads", columns)
    op.create_index("ix_discussion_threads_parent", "discussion_threads", ["parent_discussion_id"])
    op.execute(
        "UPDATE discussion_threads SET closed_by_type ="
        " CASE WHEN created_by_type = 'user' THEN 'person' ELSE 'key' END"
        " WHERE status = 'closed' AND closed_by_actor_id IS NOT NULL"
    )

    with op.batch_alter_table("discussion_participants", recreate="always") as batch:
        batch.create_check_constraint(
            "ck_discussion_participants_type", "participant_type IN ('agent','key','person')"
        )
    op.create_index(
        "ix_discussion_participants_participant",
        "discussion_participants",
        ["participant_id", "discussion_id"],
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
