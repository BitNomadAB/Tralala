"""The installation's own log, kept in the registry, and how many days it keeps it.

``log_entries`` holds one row per line the backend logs (from the first start after this revision
on): when, how serious, the outcome (``error``, ``refused`` or ``ok``), where it came from
(``server`` or ``web``), the event and the logger, and for a request its id, method, path, status,
time taken and actor, the error's code, message and type, the call's tool, a trace and the
remaining fields of the line as JSON. Nothing in it ever leaves the installation. Rows older than
the number of days, and the oldest rows over a ceiling of rows, are removed by the log's writer.

``request_id`` and ``actor_id`` are not row references: a request is no row at all, and a row of
the log outlives the account that made the request (or names a system actor such as
``system:backup``), so neither has a foreign key (``NOT_REFERENCES`` in ``tools/dbgen/rules.py``).

``log_settings`` holds at most one row (``id`` 1): the number of days a person set, when, and by
whom. Without the row the installation's setting ``TRALALA_LOG_KEEP_DAYS`` applies.
``updated_by`` is SET NULL when the account is deleted: the number of days stays in force after the
person who set it is gone.

Revision ID: 0023_private_log
Revises: 0022_board_work
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_private_log"
down_revision: str | None = "0022_board_work"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "log_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ts", sa.Text(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False, server_default="server"),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("logger", sa.Text(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("path", sa.Text(), nullable=True),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.REAL(), nullable=True),
        sa.Column("actor_id", sa.Text(), nullable=True),
        sa.Column("tool", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_type", sa.Text(), nullable=True),
        sa.Column("trace_json", sa.Text(), nullable=True),
        sa.Column("extra_json", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_log_entries"),
        sa.CheckConstraint(
            "outcome IN ('error', 'refused', 'ok')", name="ck_log_entries_outcome"
        ),
        sa.CheckConstraint("source IN ('server', 'web')", name="ck_log_entries_source"),
        sqlite_strict=True,
    )
    # The page reads newest first, by outcome or by status within a time, and a request's lines
    # together; the purge removes the oldest by time.
    op.create_index("ix_log_entries_ts", "log_entries", ["ts"])
    op.create_index("ix_log_entries_outcome", "log_entries", ["outcome", "ts"])
    op.create_index("ix_log_entries_status", "log_entries", ["status", "ts"])
    op.create_index("ix_log_entries_request", "log_entries", ["request_id"])

    op.create_table(
        "log_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("keep_days", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("updated_by", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_log_settings"),
        sa.CheckConstraint("id = 1", name="ck_log_settings_one_row"),
        sa.CheckConstraint("keep_days >= 1", name="ck_log_settings_keep_days"),
        # SET NULL: the number of days stays in force after the account that set it is deleted.
        sa.ForeignKeyConstraint(
            ["updated_by"], ["actors.id"], name="fk_log_settings_actor", ondelete="SET NULL"
        ),
        sqlite_strict=True,
    )
    op.create_index("ix_log_settings_updated_by", "log_settings", ["updated_by"])


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
