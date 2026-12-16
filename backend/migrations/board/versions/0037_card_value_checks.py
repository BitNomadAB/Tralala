"""A Ticket's kind, required actor and execution mode hold only the values the code knows.

``cards.required_actor`` decides whether a Ticket is a person's own work: the code tests it for
exactly ``'human'``, so any other spelling let a key complete the Ticket (AGENTS.md rule 11a).
``cards.kind`` (``manual``, ``ticket``, ``qa``) decides what the progress counts take, and
``cards.execution_mode`` (``normal``, ``pre_phase_gate``) the plan's order; ``loop_plan_items``
has held the same two sets as CHECKs since ``0008``. This revision rebuilds ``cards`` with a named
CHECK for each of the three, and for the two older columns the rebuild reaches: ``assignee_type``
(a registry actor's type, ``user``, ``agent`` or ``service``, or NULL) and ``version`` (written as
1, one more on every change).

The application has only ever written these values, so a Ticket with another one has no meaning
the revision could restore: the upgrade stops and names the Tickets by id (the Migration Manager
keeps the pre-migration backup and marks the board ``migration_failed``). Nothing is deleted.

The rebuild copies what SQLAlchemy reflects, and Alembic leaves out a reflected CHECK that has no
name: the column CHECKs that ``0017_ticket_work`` appended with ``ADD COLUMN`` (``workplace``,
``waiting_for`` and the length of ``waiting_reason``). The rebuild passes them again through
``batch_alter_table(table_args=...)``, Alembic's documented way to restate an unnamed CHECK,
with the same expressions and now named, so the table keeps every rule it had and Alembic has
nothing to warn about.

Rebuilding ``cards`` drops its FTS triggers and renumbers the rows the index points at;
``ensure_fts`` puts the triggers back and rebuilds the index once the upgrade is committed.

Revision ID: 0037_card_value_checks
Revises: 0036_document_source_and_qa_run_keys
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037_card_value_checks"
down_revision: str | None = "0036_document_source_and_qa_run_keys"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

# (constraint, expression); app/schemas holds the same sets (tests/unit/test_card_value_sets.py).
_CHECKS = (
    ("ck_cards_kind", "kind IN ('manual','ticket','qa')"),
    ("ck_cards_required_actor", "required_actor IN ('any','human')"),
    ("ck_cards_execution_mode", "execution_mode IN ('normal','pre_phase_gate')"),
    # An assignee is an enabled registry actor (actors.type) or a registered agent; NULL when none.
    ("ck_cards_assignee_type", "assignee_type IN ('user','agent','service')"),
    # A Ticket is written at version 1 and every change adds one.
    ("ck_cards_version", "version >= 1"),
)

# The column CHECKs of 0017_ticket_work, word for word, which the rebuild would otherwise lose.
_KEPT = (
    ("ck_cards_workplace", "workplace IN ('codebase','outside','unknown')"),
    (
        "ck_cards_waiting_for",
        "waiting_for IN ('nothing','decision','information','access','third_party')",
    ),
    ("ck_cards_waiting_reason", "length(waiting_reason) <= 500"),
)


def upgrade() -> None:
    connection = op.get_bind()
    problems: list[str] = []
    for name, expression in _CHECKS:
        query = f"SELECT id FROM cards WHERE NOT ({expression}) ORDER BY id"  # noqa: S608 - from _CHECKS
        found = [str(row) for (row,) in connection.exec_driver_sql(query)]
        if found:
            problems.append(f"{name} in {len(found)} Ticket(s): " + ", ".join(found[:20]))
    if problems:
        raise RuntimeError(
            "Tickets hold a value the new CHECKs refuse: "
            + "; ".join(problems)
            + "; set them to a value the CHECK allows and start again"
        )

    kept = tuple(sa.CheckConstraint(expression, name=name) for name, expression in _KEPT)
    with op.batch_alter_table("cards", recreate="always", table_args=kept) as batch:
        for name, expression in _CHECKS:
            batch.create_check_constraint(name, expression)


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
