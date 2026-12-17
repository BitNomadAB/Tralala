"""The exception lists of the build's schema rules, each entry with the reason it is there.

``schema.read_tables`` describes each table of an in-memory database in the types of
``rules_tables``; every rule is a pure function from that description to a list of problems, in the
module of its topic (``rules_rows``, ``rules_references``, ``rules_strict``,
``rules_closed_values``, ``rules_revisions``), ``rules_sets`` holds the rules the build applies, and
one problem stops the build. A rule reads its list here as the default of a parameter. Nothing here
opens a database, so the unit tests hold the rules to fixed descriptions and lists.

**References (GCS-T18).** A column named ``*_id`` or ``*_by`` names a row, so it has a foreign key
unless one of three frozen lists says why not: ``CROSS_DATABASE`` (the row lives in another SQLite
file, which no constraint can reach), ``NOT_REFERENCES`` (the name ends like a reference but the
value is not a row of a fixed table) and ``UNENFORCED`` (a same-database reference that has no
foreign key yet, with what blocks it). An entry that no longer matches the schema is a problem too,
so the lists stay exact. Every foreign key starts an index (SQLite looks up the children of every
deleted or re-keyed parent row) and declares its ``ON DELETE`` rule: RESTRICT by default, CASCADE or
SET NULL with a comment in the migration that says why.

A revision adds a key by rebuilding the table (``batch_alter_table``). The migration runner
applies revisions as SQLite's table-rebuild procedure says (the ALTER TABLE documentation, "Making
Other Kinds Of Table Schema Changes"): foreign keys off for the transaction, so dropping the old
copy of a referenced table fires no ``ON DELETE`` action, and ``PRAGMA foreign_key_check`` before
the COMMIT. So any table may be rebuilt, and what is left on ``UNENFORCED`` waits for the
application, not for the schema.

**STRICT tables (GCS-T22).** A table is ``STRICT`` (``op.create_table(..., sqlite_strict=True)``)
unless the revision that created it is on ``NON_STRICT_REVISIONS``, which holds, each with its
reason, the revisions from before STRICT became the rule. SQLite then refuses a value that does not
fit the declared type instead of storing it, so a generated row's checked converter cannot meet a
stray value. ``schema.migrate`` derives the creating revision: the one after which the table's name
first appears. A rebuild by ``batch_alter_table`` keeps the name and the table's mode (Alembic
copies the reflected ``sqlite_strict``), so it is not a creation and never converts an older table:
STRICT accepts only the type names INT, INTEGER, REAL, TEXT, BLOB and ANY, while most older columns
are VARCHAR, and the copy into a STRICT table fails on every stored value that does not fit, so
converting a table is a revision of its own.

**Closed value sets (DA037).** A column has a CHECK that names it when the code reads it as a closed
set of values (``CLOSED_VALUE_COLUMNS``, each with why), when it is named like one (``status``,
``role``, ``scope``, ``*_type``) or when it is an INTEGER with default 0 or 1 (a flag takes
``IN (0, 1)``, a count a bound such as ``>= 0``). ``UNCHECKED`` lists, each with why, the older
columns without one, which get theirs when their table is next rebuilt for another reason, and the
few whose value is open; it only shrinks, and an entry that has a CHECK now, needs none or names no
column is a problem too. ``schema.read_tables`` takes every CHECK expression from the table's
``CREATE TABLE`` text, the column constraints an ``ADD COLUMN`` appended included.

**A revision keeps every CHECK (DA037).** A rebuild by ``batch_alter_table`` copies what SQLAlchemy
reflects, and Alembic leaves out a reflected CHECK that has no name (with a ``UserWarning``), so a
rebuild can drop a rule without anyone writing that it should. ``schema.migrate`` records the CHECKs
of every table after each revision (``TableChecks``), and ``REVISION_RULES`` compare each revision
with the one before it: a table that is still there keeps at least as many CHECKs, and every column
a CHECK read before is still read by one, unless ``CHECKS_DROPPED_BY_DESIGN`` names the revision
with its reason. A column or a table the revision drops takes its CHECKs with it. Comparing columns,
not only the count, catches a rebuild that loses one rule while it adds another. A rebuild also
drops the table's triggers, so a trigger a revision created (``loop_history`` refuses every UPDATE
and DELETE since board revision ``0039``, ``loop_history_artifacts`` since ``0042``) is still there
after every later revision that keeps the table, unless ``TRIGGERS_DROPPED_BY_DESIGN`` names it.
The FTS triggers are created after the chain (``ensure_fts``), so the comparison never sees them.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from .rules_tables import Exceptions

REGISTRY: Final = "references the registry"


def _board(columns: Mapping[tuple[str, str], str]) -> Exceptions:
    return MappingProxyType(
        {("board", table, column): why for (table, column), why in columns.items()}
    )


# Board rows that name an actor, agent, role template or board: those live in registry.sqlite. An
# actor id may also be a system actor's name ("system", "system:backup"), which is no row at all.
CROSS_DATABASE: Final = _board(
    {
        ("activity_log", "actor_id"): REGISTRY,
        ("attachments", "uploaded_by_actor_id"): REGISTRY,
        ("board_reference_revisions", "author_actor_id"): REGISTRY,
        ("board_reference_revisions", "decided_by_actor_id"): REGISTRY,
        ("card_events", "actor_id"): REGISTRY,
        ("card_notes", "author_actor_id"): REGISTRY,
        ("cards", "assigned_by_actor_id"): REGISTRY,
        ("cards", "assignee_actor_id"): REGISTRY,
        ("cards", "human_confirmed_by_actor_id"): REGISTRY,
        ("cards", "waiting_set_by"): REGISTRY,
        ("comment_mention_jobs", "agent_id"): REGISTRY,
        ("comment_mention_jobs", "requested_by_actor_id"): REGISTRY,
        ("comments", "actor_id"): REGISTRY,
        ("discussion_events", "actor_id"): REGISTRY,
        ("discussion_messages", "author_actor_id"): REGISTRY,
        ("loop_notes", "author_actor_id"): REGISTRY,
        ("discussion_participants", "participant_id"): REGISTRY,
        ("discussion_participants", "role_template_id"): REGISTRY,
        ("discussion_reads", "actor_id"): REGISTRY,
        ("discussion_runs", "started_by_actor_id"): REGISTRY,
        ("discussion_threads", "closed_by_actor_id"): REGISTRY,
        ("discussion_threads", "created_by_actor_id"): REGISTRY,
        ("discussion_votes", "participant_id"): REGISTRY,
        ("idempotency_records", "actor_id"): REGISTRY,
        ("loop_agent_preferences", "agent_id"): REGISTRY,
        ("loop_approvals", "reviewer_actor_id"): REGISTRY,
        ("loop_documents", "author_actor_id"): REGISTRY,
        ("loop_generation_runs", "agent_id"): REGISTRY,
        ("loop_generation_runs", "created_by_actor_id"): REGISTRY,
        ("loop_history", "board_id"): REGISTRY,
        ("loop_history", "imported_by_actor_id"): REGISTRY,
        ("loop_qa_cycles", "decided_by_actor_id"): REGISTRY,
        ("loop_qa_results", "actor_id"): REGISTRY,
        ("loop_qa_results", "disposition_approved_by_actor_id"): REGISTRY,
        ("loops", "created_by_actor_id"): REGISTRY,
        ("poc_decisions", "answered_by_actor_id"): REGISTRY,
        ("poc_decisions", "created_by_actor_id"): REGISTRY,
        ("ticket_returns", "actor_id"): REGISTRY,
    }
)


def _registry(columns: Mapping[tuple[str, str], str]) -> Exceptions:
    return MappingProxyType(
        {("registry", table, column): why for (table, column), why in columns.items()}
    )


NOT_REFERENCES: Final = MappingProxyType(
    {
        **_board(
            {
                ("activity_log", "entity_id"): (
                    "names a row of whichever table entity_type says, and the audit entry"
                    " outlives it"
                ),
                ("activity_log", "request_id"): "the request's correlation id, not a row",
                ("loop_dependencies", "source_id"): "a phase or a Ticket, as source_type says",
                ("loop_dependencies", "target_id"): "a phase or a Ticket, as target_type says",
                ("loop_qa_results", "scenario_id"): (
                    "a scenario inside the QA cycle's instructions JSON"
                ),
            }
        ),
        **_registry(
            {
                ("log_entries", "request_id"): "the request's correlation id, not a row",
                ("log_entries", "actor_id"): (
                    "a log line outlives the account it names, and a system actor"
                    " (system:backup) is no row"
                ),
            }
        ),
    }
)


# Same-database references without a foreign key yet. This list only shrinks: each entry says what
# the application has to change before the key can be added. Empty since board revision 0036.
UNENFORCED: Final = _board({})


EXCEPTION_LISTS: Final[Mapping[str, Exceptions]] = MappingProxyType(
    {"CROSS_DATABASE": CROSS_DATABASE, "NOT_REFERENCES": NOT_REFERENCES, "UNENFORCED": UNENFORCED}
)


BEFORE_STRICT: Final = "created before STRICT became the rule for new tables"


# (chain, revision) -> why the tables that revision created may stay without STRICT. Released
# revisions never change, so an entry goes stale only when its last table without STRICT is dropped
# or converted, and is then removed. A later revision lands here only with a reason of its own (a
# rename counts as a creation, so renaming an older table without converting it needs one).
NON_STRICT_REVISIONS: Final = MappingProxyType(
    {
        ("registry", "0001_registry_initial"): BEFORE_STRICT,
        ("registry", "0003_board_templates"): BEFORE_STRICT,
        ("registry", "0004_agent_foundation"): BEFORE_STRICT,
        ("registry", "0005_accounts_and_sessions"): BEFORE_STRICT,
        ("registry", "0007_board_repositories"): BEFORE_STRICT,
        ("registry", "0009_board_repository_links"): BEFORE_STRICT,
        ("registry", "0010_board_agents"): BEFORE_STRICT,
        ("registry", "0012_user_invites"): BEFORE_STRICT,
        ("registry", "0014_board_stats"): BEFORE_STRICT,
        ("board", "0001_board_initial"): BEFORE_STRICT,
        ("board", "0003_card_assignment_attachments"): BEFORE_STRICT,
        ("board", "0004_discussions"): BEFORE_STRICT,
        ("board", "0005_discussion_run_control"): BEFORE_STRICT,
        ("board", "0006_discussion_events"): BEFORE_STRICT,
        ("board", "0007_comment_mentions"): BEFORE_STRICT,
        ("board", "0008_loops"): BEFORE_STRICT,
        ("board", "0009_loop_agent_preferences"): BEFORE_STRICT,
    }
)


# (chain, table, column) -> why the code reads the column as a closed set of values. Such a column
# carries a CHECK that names it, so a value outside the set can never be stored and read in two
# ways by two code paths.
CLOSED_VALUE_COLUMNS: Final = MappingProxyType(
    {
        **_board(
            {
                ("cards", "kind"): (
                    "progress counts take a Ticket by its kind (manual, ticket or qa); another"
                    " kind drops out of them"
                ),
                ("cards", "required_actor"): (
                    "a Ticket is a person's own work only while it says exactly 'human' (rule"
                    " 11a); any other value lets a key complete it"
                ),
                ("cards", "execution_mode"): (
                    "the plan's order reads 'pre_phase_gate' against 'normal', the plan items'"
                    " own set"
                ),
                ("discussion_threads", "run_state"): "a thread's run state",
                ("discussion_threads", "route_source"): "who set a global thread's route",
                ("discussion_votes", "position"): "an agent's position in a vote",
                ("loop_history", "conformance"): "how the history was recorded",
                ("loop_history", "qa_status"): "the QA outcome the history records",
            }
        ),
        **_registry(
            {
                ("user_credentials", "theme_mode"): "the appearance a person chose",
                ("user_credentials", "theme_kit"): "the theme kit a person chose",
            }
        ),
    }
)


BEFORE_CHECK_RULE: Final = (
    "older than the rule; it gets its CHECK when its table is next rebuilt for another reason"
)
COUNT_BEFORE_CHECK_RULE: Final = (
    "a count older than the rule; it gets a bound (>= 0) when its table is next rebuilt for"
    " another reason"
)
OPEN_VALUE: Final = "named like a closed set, but its value is open"


# (chain, table, column) -> why a column the rule judges has no CHECK: today's older columns, which
# get theirs when their table is rebuilt for another reason, and the few whose value is open. A
# column on CLOSED_VALUE_COLUMNS may wait here too. This list only shrinks.
UNCHECKED: Final = MappingProxyType(
    {
        **_board(
            {
                ("activity_log", "actor_type"): BEFORE_CHECK_RULE,
                ("activity_log", "entity_type"): BEFORE_CHECK_RULE,
                ("attachments", "content_type"): OPEN_VALUE + " (a MIME type)",
                ("board_reference_revisions", "author_type"): BEFORE_CHECK_RULE,
                ("card_events", "actor_type"): BEFORE_CHECK_RULE,
                ("checklist_items", "completed"): BEFORE_CHECK_RULE,
                ("comment_mention_jobs", "attempts"): COUNT_BEFORE_CHECK_RULE,
                ("comment_mention_jobs", "requested_by_type"): BEFORE_CHECK_RULE,
                ("comment_mention_jobs", "status"): BEFORE_CHECK_RULE,
                ("comment_mention_jobs", "tokens_used"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_events", "actor_type"): BEFORE_CHECK_RULE,
                ("discussion_messages", "author_type"): BEFORE_CHECK_RULE,
                ("discussion_messages", "round_number"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_messages", "status"): BEFORE_CHECK_RULE,
                ("discussion_rounds", "answers"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_rounds", "elapsed_ms"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_rounds", "failures"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_rounds", "repeats"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_rounds", "tokens_used"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_runs", "autonomy"): BEFORE_CHECK_RULE,
                ("discussion_runs", "elapsed_ms"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_runs", "rounds_completed"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_runs", "rounds_requested"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_runs", "started_by_type"): BEFORE_CHECK_RULE,
                ("discussion_runs", "tokens_used"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_threads", "created_by_type"): BEFORE_CHECK_RULE,
                ("discussion_threads", "elapsed_ms"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_threads", "escalation_depth"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_threads", "round_count"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_threads", "route_source"): BEFORE_CHECK_RULE,
                ("discussion_threads", "run_state"): BEFORE_CHECK_RULE,
                ("discussion_threads", "tokens_used"): COUNT_BEFORE_CHECK_RULE,
                ("discussion_votes", "position"): BEFORE_CHECK_RULE,
                ("discussion_votes", "round_number"): COUNT_BEFORE_CHECK_RULE,
                ("loop_generation_runs", "attempts"): COUNT_BEFORE_CHECK_RULE,
                ("loop_generation_runs", "created_by_actor_type"): BEFORE_CHECK_RULE,
                ("loop_history", "conformance"): BEFORE_CHECK_RULE,
                ("loop_history", "qa_status"): BEFORE_CHECK_RULE,
                ("loop_history_artifacts", "media_type"): OPEN_VALUE + " (a MIME type)",
                ("loop_notes", "author_actor_type"): BEFORE_CHECK_RULE,
                ("loop_phases", "is_qa_phase"): BEFORE_CHECK_RULE,
                ("loop_qa_results", "actor_type"): BEFORE_CHECK_RULE,
                ("loop_qa_results", "instruction_revision"): COUNT_BEFORE_CHECK_RULE,
                ("loops", "created_by_actor_type"): BEFORE_CHECK_RULE,
                ("loops", "version"): COUNT_BEFORE_CHECK_RULE,
                ("poc_decisions", "created_by_type"): BEFORE_CHECK_RULE,
            }
        ),
        **_registry(
            {
                ("agents", "enabled"): BEFORE_CHECK_RULE,
                ("api_credentials", "scope_version"): COUNT_BEFORE_CHECK_RULE,
                ("board_stats", "card_count"): COUNT_BEFORE_CHECK_RULE,
                ("board_stats", "list_count"): COUNT_BEFORE_CHECK_RULE,
                ("board_stats", "loop_count"): COUNT_BEFORE_CHECK_RULE,
                ("credential_changes", "actor_type"): BEFORE_CHECK_RULE,
                ("log_entries", "error_type"): OPEN_VALUE + " (an exception's class name)",
                ("log_entries", "status"): OPEN_VALUE + " (an HTTP status code)",
                ("repositories", "enabled"): BEFORE_CHECK_RULE,
                ("role_templates", "built_in"): BEFORE_CHECK_RULE,
                ("role_templates", "scope"): BEFORE_CHECK_RULE,
                ("user_credentials", "role"): BEFORE_CHECK_RULE,
                ("user_credentials", "theme_kit"): BEFORE_CHECK_RULE,
                ("user_credentials", "theme_mode"): BEFORE_CHECK_RULE,
            }
        ),
    }
)


# (chain, revision) -> why that revision may leave a table with fewer CHECKs, or a column without
# the CHECK it had: a rule a person decided to drop or move, never one a rebuild lost. Empty: no
# revision so far drops one.
CHECKS_DROPPED_BY_DESIGN: Final[Mapping[tuple[str, str], str]] = MappingProxyType({})


# (chain, revision) -> why that revision may leave a table it keeps without a trigger it had.
# Empty: no revision so far drops one.
TRIGGERS_DROPPED_BY_DESIGN: Final[Mapping[tuple[str, str], str]] = MappingProxyType({})
