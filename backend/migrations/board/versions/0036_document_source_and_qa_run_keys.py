"""Foreign keys for an analysis's source Info revision and a QA cycle's generation run.

The two were the last same-database references without a key. An analysis handed in while no Info
was current stored whatever Info revision it named, and QA instructions handed in without a run
stored ``''`` as their run. The services now refuse an Info revision the Loop does not hold and
store NULL for no run, so the keys can hold.

Existing rows are settled first, by what the columns mean; both are optional provenance:

- ``loop_documents.source_info_revision_id`` becomes NULL where it names no Info revision of the
  document's own Loop (``''``, a revision that is gone, another Loop's, or one of another kind).
  The stage comparison already treated such a source as not the current Info, so no Loop moves.
- ``loop_qa_cycles.generation_run_id`` becomes NULL where it is ``''`` or names a run that is gone.

The rebuild of ``loop_documents`` also gives its two flags their CHECK (``IN (0, 1)``): the partial
unique indexes ``WHERE is_current = 1`` and ``WHERE is_approved = 1`` keep one current and one
approved revision per kind only while nothing else is stored. The two rebuilds give the older value
columns they reach theirs as well: ``loop_documents.author_actor_type`` holds the type of the actor
a request ran as (``user``, ``agent``, ``service`` or the services' ``system``) and
``loop_qa_cycles.instruction_revision`` starts at 0 and grows by one. The application only writes
those values, so a row with another one stops the upgrade with its id (the Migration Manager keeps
the pre-migration backup and marks the board ``migration_failed``). Nothing is deleted.

Revision ID: 0036_document_source_and_qa_run_keys
Revises: 0035_discussion_message_edits
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0036_document_source_and_qa_run_keys"
down_revision: str | None = "0035_discussion_message_edits"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

# Optional references: a source the Loop does not hold, or no run, becomes NULL.
_CLEAR = (
    "UPDATE loop_documents SET source_info_revision_id = NULL"
    " WHERE source_info_revision_id IS NOT NULL AND source_info_revision_id NOT IN ("
    "  SELECT info.id FROM loop_documents AS info"
    "  WHERE info.loop_id = loop_documents.loop_id AND info.kind = 'info'"
    " )",
    "UPDATE loop_qa_cycles SET generation_run_id = NULL"
    " WHERE generation_run_id IS NOT NULL"
    " AND generation_run_id NOT IN (SELECT id FROM loop_generation_runs)",
)

# Values a new CHECK refuses: (the column, the rows that break it).
_REFUSED = (
    (
        "loop_documents.is_current",
        "SELECT id FROM loop_documents WHERE is_current NOT IN (0, 1) ORDER BY id",
    ),
    (
        "loop_documents.is_approved",
        "SELECT id FROM loop_documents WHERE is_approved NOT IN (0, 1) ORDER BY id",
    ),
    (
        "loop_documents.author_actor_type",
        "SELECT id FROM loop_documents WHERE NOT (author_actor_type IN"
        " ('user','agent','service','system')) ORDER BY id",
    ),
    (
        "loop_qa_cycles.instruction_revision",
        "SELECT id FROM loop_qa_cycles WHERE NOT (instruction_revision >= 0) ORDER BY id",
    ),
)


def upgrade() -> None:
    # Data first, so the rebuilds below run inside the one transaction the runner rolls back.
    for statement in _CLEAR:
        op.execute(statement)
    connection = op.get_bind()
    for column, query in _REFUSED:
        found = [str(row) for (row,) in connection.exec_driver_sql(query)]
        if found:
            raise RuntimeError(
                f"{column} holds a value its new CHECK refuses in {len(found)} row(s): "
                + ", ".join(found[:20])
                + "; set them to a value the CHECK allows and start again"
            )

    # SET NULL: a revision's sources are provenance, as for its other sources (0012); the
    # revision stays when its Info goes, and every revision of a Loop goes with the Loop.
    with op.batch_alter_table("loop_documents", recreate="always") as batch:
        batch.create_foreign_key(
            "fk_loop_documents_source_info",
            "loop_documents",
            ["source_info_revision_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_check_constraint("ck_loop_documents_is_current", "is_current IN (0, 1)")
        batch.create_check_constraint("ck_loop_documents_is_approved", "is_approved IN (0, 1)")
        batch.create_check_constraint(
            "ck_loop_documents_author_type",
            "author_actor_type IN ('user','agent','service','system')",
        )
    op.create_index(
        "ix_loop_documents_source_info", "loop_documents", ["source_info_revision_id"]
    )

    # SET NULL: the run is provenance, as for a document's run (0011); the cycle and its
    # instructions stay when the run goes.
    with op.batch_alter_table("loop_qa_cycles", recreate="always") as batch:
        batch.create_foreign_key(
            "fk_loop_qa_cycles_run",
            "loop_generation_runs",
            ["generation_run_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_check_constraint(
            "ck_loop_qa_cycles_instruction_revision", "instruction_revision >= 0"
        )
    op.create_index("ix_loop_qa_cycles_run", "loop_qa_cycles", ["generation_run_id"])


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
