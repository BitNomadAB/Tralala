"""The migrated schema as plain data, and the structural rules it is held to.

``schema.read_tables`` describes each table of an in-memory database in the types below; every rule
in ``SCHEMA_RULES`` is a pure function from that description to a list of problems, and one problem
stops the build. Nothing here opens a database, so the unit tests hold the rules to fixed
descriptions.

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

**A recorded revision never changes unseen (DA037).** dbgen migrates an empty database, which
always runs a revision's current text, while a database already at that revision never runs it
again: an edited released revision drifts silently. ``tools/dbgen/revisions.json`` records a
SHA-256 of every revision file (line endings aside), and every run, ``--check`` included, compares
the files with it: a changed, a new and a vanished revision each stop the build until the record
says so. ``python -m tools.dbgen --record-revisions`` writes the record from the files as they are;
it is the deliberate step for a new revision and for one changed before it was released, and the
record's diff shows a reviewer which revision changed.
"""

from __future__ import annotations

import hashlib
import keyword
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final


@dataclass(frozen=True, slots=True)
class Column:
    """A column; ``default`` is its default as SQLite reports it (``'0'``, ``('')``), or None."""

    name: str
    declared: str
    python: str
    nullable: bool
    default: str | None = None


@dataclass(frozen=True, slots=True)
class ForeignKey:
    """A foreign key as SQLite reports it; ``on_delete`` is NO ACTION when none is declared."""

    columns: tuple[str, ...]
    parent: str
    parent_columns: tuple[str, ...]
    on_delete: str


@dataclass(frozen=True, slots=True)
class Index:
    """The key columns of an index in order (an expression is ``""``); the rowid counts as one."""

    name: str
    columns: tuple[str, ...]
    partial: bool = False


@dataclass(frozen=True, slots=True)
class Table:
    """A table at the chain's head; ``created_by`` is the revision that created it and ``checks``
    the expression of every CHECK it declares, table and column constraints alike."""

    name: str
    columns: tuple[Column, ...]
    foreign_keys: tuple[ForeignKey, ...] = ()
    indexes: tuple[Index, ...] = ()
    strict: bool = False
    created_by: str = ""
    checks: tuple[str, ...] = ()


type Schema = Mapping[str, Sequence[Table]]
# (chain, table, column) -> why the column has no foreign key.
type ColumnKey = tuple[str, str, str]
type Exceptions = Mapping[ColumnKey, str]

# Names a generated row already uses for itself.
_RESERVED_COLUMNS = frozenset({"from_mapping"})


def class_name(table: str) -> str:
    return "".join(part.capitalize() for part in table.split("_")) + "Row"


# --- rows ---------------------------------------------------------------------------------------


def python_type(declared: str) -> str | None:
    """The Python type for a declared column type, by SQLite's affinity rules (datatype3 3.1).

    BOOLEAN is the one name read as more than its affinity: SQLite stores it as 0/1. A type with
    NUMERIC affinity (DATETIME, DECIMAL, ...) can hand back int, float or str, so it has no single
    Python type and is refused, as is STRICT's ANY, which keeps whatever it is given.
    """
    name = declared.upper()
    if name == "BOOLEAN":
        return "bool"
    if "INT" in name:
        return "int"
    if any(marker in name for marker in ("CHAR", "CLOB", "TEXT")):
        return "str"
    if "BLOB" in name:
        return "bytes"
    if any(marker in name for marker in ("REAL", "FLOA", "DOUB")):
        return "float"
    return None


def rule_every_column_has_a_python_type(schema: Schema) -> list[str]:
    return [
        f"{chain}: {table.name}.{column.name} is declared {column.declared or 'without a type'!r},"
        " which has no single Python type; declare it TEXT, INTEGER, REAL or BLOB"
        for chain, tables in schema.items()
        for table in tables
        for column in table.columns
        if not column.python
    ]


def rule_names_fit_a_row(schema: Schema) -> list[str]:
    problems: list[str] = []
    for chain, tables in schema.items():
        seen: dict[str, str] = {}
        for table in tables:
            other = seen.setdefault(class_name(table.name), table.name)
            if other != table.name:
                problems.append(f"{chain}: {table.name} and {other} both become {other}Row")
            problems.extend(
                f"{chain}: {table.name}.{column.name} cannot be a dataclass field"
                for column in table.columns
                if not column.name.isidentifier()
                or keyword.iskeyword(column.name)
                or column.name in _RESERVED_COLUMNS
            )
    return problems


def rule_shared_tables_match(schema: Schema) -> list[str]:
    """A table both chains have must be the same table.

    SQL is checked against both databases and passes when either accepts it (see sqlcheck), which
    is exact only while a table name means one shape.
    """
    shapes: dict[str, tuple[str, tuple[Column, ...]]] = {}
    problems: list[str] = []
    for chain, tables in schema.items():
        for table in tables:
            other = shapes.setdefault(table.name, (chain, table.columns))
            if other[0] != chain and other[1] != table.columns:
                problems.append(
                    f"{table.name} differs between the {other[0]} and {chain} chains;"
                    " rename one of them"
                )
    return problems


# --- references ---------------------------------------------------------------------------------

REFERENCE_SUFFIXES: Final = ("_id", "_by")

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

# What ON DELETE may say. SQLite reports NO ACTION when a key declares nothing, so an explicit NO
# ACTION is refused as well: RESTRICT is the rule that says "not while children exist".
ON_DELETE_RULES: Final = frozenset({"RESTRICT", "CASCADE", "SET NULL"})


def is_reference(column: str) -> bool:
    return column.endswith(REFERENCE_SUFFIXES)


def _where(chain: str, table: str, columns: Sequence[str]) -> str:
    names = ", ".join(columns)
    return f"{chain}: {table}.{names}" if len(columns) == 1 else f"{chain}: {table}.({names})"


def rule_reference_columns_have_a_foreign_key(
    schema: Schema, lists: Mapping[str, Exceptions] = EXCEPTION_LISTS
) -> list[str]:
    """Every ``*_id``/``*_by`` column has a foreign key or exactly one entry with its reason."""
    problems: list[str] = []
    listed: dict[ColumnKey, list[str]] = {}
    for name, entries in lists.items():
        for key in entries:
            listed.setdefault(key, []).append(name)
    problems.extend(
        f"{key[0]}: {key[1]}.{key[2]} is on {' and '.join(names)}; keep it on one list"
        for key, names in listed.items()
        if len(names) > 1
    )
    present: set[ColumnKey] = set()
    for chain, tables in schema.items():
        for table in tables:
            constrained = {name for foreign in table.foreign_keys for name in foreign.columns}
            for column in table.columns:
                key = (chain, table.name, column.name)
                present.add(key)
                if key in listed:
                    if column.name in constrained:
                        stale = "has a foreign key now"
                    elif not is_reference(column.name):
                        stale = "is not named like a reference"
                    else:
                        continue
                    problems.append(
                        f"{chain}: {table.name}.{column.name} {stale}; remove it from"
                        f" {listed[key][0]} in tools/dbgen/rules.py"
                    )
                elif is_reference(column.name) and column.name not in constrained:
                    problems.append(
                        f"{chain}: {table.name}.{column.name} names a row but has no foreign key;"
                        " add one in a new revision, or list the column in tools/dbgen/rules.py"
                        " with the reason it cannot have one"
                    )
    problems.extend(
        f"{key[0]}: {key[1]}.{key[2]} is on {names[0]} but the schema has no such column;"
        " remove the entry"
        for key, names in listed.items()
        if key[0] in schema and key not in present
    )
    return problems


def _indexed(key: ForeignKey, table: Table) -> bool:
    """Some full index starts with the key's columns, in any order (the lookup is an equality)."""
    width = len(key.columns)
    wanted = set(key.columns)
    return any(
        not index.partial and len(index.columns) >= width and set(index.columns[:width]) == wanted
        for index in table.indexes
    )


def rule_foreign_keys_are_indexed(schema: Schema) -> list[str]:
    return [
        f"{_where(chain, table.name, key.columns)} references {key.parent} but no index starts"
        f" with {'it' if len(key.columns) == 1 else 'them'}, so SQLite scans {table.name} for"
        f" every row deleted from {key.parent}; add the index in a new revision"
        for chain, tables in schema.items()
        for table in tables
        for key in table.foreign_keys
        if not _indexed(key, table)
    ]


def rule_foreign_keys_declare_on_delete(schema: Schema) -> list[str]:
    problems: list[str] = []
    for chain, tables in schema.items():
        for table in tables:
            nullable = {column.name for column in table.columns if column.nullable}
            for key in table.foreign_keys:
                where = f"{_where(chain, table.name, key.columns)} -> {key.parent}"
                if key.on_delete not in ON_DELETE_RULES:
                    said = (
                        "declares no ON DELETE rule"
                        if key.on_delete == "NO ACTION"
                        else f"says ON DELETE {key.on_delete}"
                    )
                    problems.append(
                        f"{where} {said}; declare RESTRICT (the default), or CASCADE or SET NULL"
                        " with a comment in the migration that says why"
                    )
                elif key.on_delete == "SET NULL" and not set(key.columns) <= nullable:
                    problems.append(
                        f"{where} says ON DELETE SET NULL on a NOT NULL column, so every delete"
                        " of a referenced row would fail; use RESTRICT or CASCADE"
                    )
    return problems


# --- STRICT tables -------------------------------------------------------------------------------

# STRICT tables and pragma_table_list, which reports them, arrived in SQLite 3.37.0.
MINIMUM_SQLITE: Final = (3, 37, 0)

STRICT_TYPES: Final = ("INT", "INTEGER", "REAL", "TEXT", "BLOB", "ANY")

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


def sqlite_problem(version: tuple[int, int, int]) -> str | None:
    """Why this SQLite cannot build the schema, or None."""
    if version >= MINIMUM_SQLITE:
        return None
    found = ".".join(str(part) for part in version)
    needed = ".".join(str(part) for part in MINIMUM_SQLITE)
    return (
        f"SQLite {found} cannot create or describe STRICT tables, which need {needed} or newer;"
        " build with a Python whose SQLite is newer"
    )


def migration_hint(error: str) -> str:
    """Advice to append to SQLite's message when a revision does not apply, or ``""``."""
    if "unknown datatype" in error:
        return (
            f"; a STRICT table takes only the types {', '.join(STRICT_TYPES)}: use sa.Text(),"
            " sa.Integer(), sa.REAL() or sa.LargeBinary() (a flag is an INTEGER 0/1 and a"
            " timestamp ISO 8601 TEXT, see docs/database.md)"
        )
    if "cannot store" in error:
        return "; a STRICT table refuses a value that does not fit the column's type"
    return ""


def rule_new_tables_are_strict(
    schema: Schema, exempt: Mapping[tuple[str, str], str] = NON_STRICT_REVISIONS
) -> list[str]:
    """Every table is STRICT unless the revision that created it is exempt, and every exemption
    still covers a table that is not STRICT."""
    problems: list[str] = []
    needed: set[tuple[str, str]] = set()
    for chain, tables in schema.items():
        for table in tables:
            if table.strict:
                continue
            if (chain, table.created_by) in exempt:
                needed.add((chain, table.created_by))
                continue
            created = (
                f"revision {table.created_by} created it after STRICT became the rule"
                if table.created_by
                else "no revision is known to have created it"
            )
            problems.append(
                f"{chain}: {table.name} is not STRICT, but {created}; create it with"
                " op.create_table(..., sqlite_strict=True)"
            )
    problems.extend(
        f"{chain}: revision {revision} is on NON_STRICT_REVISIONS, but no table it created is"
        " left without STRICT; remove the entry from tools/dbgen/rules.py"
        for chain, revision in exempt
        if chain in schema and (chain, revision) not in needed
    )
    return problems


# --- closed value sets ----------------------------------------------------------------------------

_CHECK = re.compile(r"\bCHECK\s*\(", re.IGNORECASE)
_WORD = re.compile(r'"([^"]*)"|`([^`]*)`|\[([^\]]*)\]|([A-Za-z_][A-Za-z0-9_]*)')


def _blank_literals(sql: str) -> str:
    """``sql`` with the inside of every string literal blanked, so its positions stay the same."""
    out: list[str] = []
    quoted = False
    for char in sql:
        if char == "'":
            quoted = not quoted  # '' inside a literal closes and reopens it: still inside
            out.append(char)
        else:
            out.append(" " if quoted else char)
    return "".join(out)


def check_expressions(sql: str) -> tuple[str, ...]:
    """The expression of every CHECK in a ``CREATE TABLE`` statement as SQLite keeps it, in order:
    the table constraints and the column constraints an ``ALTER TABLE ... ADD COLUMN`` appended."""
    blank = _blank_literals(sql)
    found: list[str] = []
    for match in _CHECK.finditer(blank):
        depth, start = 1, match.end()
        for position in range(start, len(blank)):
            if blank[position] == "(":
                depth += 1
            elif blank[position] == ")":
                depth -= 1
                if depth == 0:
                    found.append(sql[start:position].strip())
                    break
    return tuple(found)


def check_columns(expression: str) -> frozenset[str]:
    """The names a CHECK expression reads (columns, and the functions and keywords it calls)."""
    return frozenset(
        next(part for part in match.groups() if part is not None).lower()
        for match in _WORD.finditer(_blank_literals(expression))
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


# The names a closed set of values goes by: such a column has a CHECK unless UNCHECKED says why.
CLOSED_NAMES: Final = frozenset({"status", "role", "scope"})
CLOSED_SUFFIX: Final = "_type"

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


def _unquoted(default: str) -> str:
    """A column default as SQLite reports it (``0``, ``'0'``, ``('0')``), without its wrapping."""
    value = default.strip()
    while len(value) >= 2 and (value[0], value[-1]) in {("(", ")"), ("'", "'"), ('"', '"')}:
        value = value[1:-1].strip()
    return value


def _needs_check(column: Column) -> str | None:
    """Why the column must carry a CHECK by its name or its type and default, or None."""
    if column.name in CLOSED_NAMES or column.name.endswith(CLOSED_SUFFIX):
        return "named"
    flag_type = column.python in {"int", "bool"}
    if flag_type and column.default is not None and _unquoted(column.default) in {"0", "1"}:
        return "flag"
    return None


def _missing_check(chain: str, table: str, column: str, why: str) -> str:
    where = f"{chain}: {table}.{column}"
    unless = (
        " or list the column on UNCHECKED in tools/dbgen/rules.py with the reason it cannot have"
        " one"
    )
    if why == "named":
        return (
            f"{where} is named like a closed set of values (status, *_type, role, scope) but no"
            f" CHECK names it; add CHECK ({column} IN (...)) in a new revision,{unless}"
        )
    if why == "flag":
        return (
            f"{where} is an INTEGER with default 0 or 1 but no CHECK names it; add CHECK ({column}"
            f" IN (0, 1)) for a flag, or a bound such as CHECK ({column} >= 0) for a count, in a"
            f" new revision,{unless}"
        )
    return (
        f"{where} holds a closed set of values but no CHECK names it; add CHECK ({column} IN"
        f" (...)) in a new revision ({why})"
    )


def rule_closed_value_columns_have_a_check(
    schema: Schema,
    closed: Exceptions = CLOSED_VALUE_COLUMNS,
    unchecked: Exceptions = UNCHECKED,
) -> list[str]:
    """A column on ``closed``, named like a closed set or an INTEGER flag with default 0 or 1 has a
    CHECK that names it unless ``unchecked`` lists it; both lists stay exact."""
    problems: list[str] = []
    present: set[ColumnKey] = set()
    for chain, tables in schema.items():
        for table in tables:
            named = frozenset[str]().union(*(check_columns(check) for check in table.checks))
            for column in table.columns:
                key = (chain, table.name, column.name)
                present.add(key)
                why = closed[key] if key in closed else _needs_check(column)
                has_check = column.name.lower() in named
                if key in unchecked:
                    stale = "has a CHECK now" if has_check else None
                    stale = stale or ("needs no CHECK" if why is None else None)
                    if stale:
                        problems.append(
                            f"{chain}: {table.name}.{column.name} {stale}; remove it from"
                            " UNCHECKED in tools/dbgen/rules.py"
                        )
                elif why is not None and not has_check:
                    problems.append(_missing_check(chain, table.name, column.name, why))
    for name, entries in (("CLOSED_VALUE_COLUMNS", closed), ("UNCHECKED", unchecked)):
        problems.extend(
            f"{key[0]}: {key[1]}.{key[2]} is on {name} but the schema has no such column;"
            " remove the entry"
            for key in entries
            if key[0] in schema and key not in present
        )
    return problems


# --- a revision keeps every CHECK -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TableChecks:
    """A table's column names, the expressions of its CHECKs and the names of its triggers, as
    they stand after a revision."""

    columns: tuple[str, ...]
    checks: tuple[str, ...]
    triggers: tuple[str, ...] = ()


# Per chain, in the order the revisions apply: (revision, table -> its CHECKs after it).
type RevisionCheck = tuple[str, Mapping[str, TableChecks]]
type RevisionChecks = Sequence[RevisionCheck]
type CheckHistory = Mapping[str, RevisionChecks]

# (chain, revision) -> why that revision may leave a table with fewer CHECKs, or a column without
# the CHECK it had: a rule a person decided to drop or move, never one a rebuild lost. Empty: no
# revision so far drops one.
CHECKS_DROPPED_BY_DESIGN: Final[Mapping[tuple[str, str], str]] = MappingProxyType({})


def _read_columns(table: TableChecks) -> frozenset[str]:
    """The table's columns that some CHECK reads (lower case, as ``check_columns`` gives them)."""
    names = frozenset[str]().union(*(check_columns(check) for check in table.checks))
    return names & {column.lower() for column in table.columns}


def _lost_checks(before: TableChecks, after: TableChecks) -> str | None:
    """How ``after`` holds less than ``before`` did, or None."""
    still_there = {column.lower() for column in after.columns}
    lost = sorted((_read_columns(before) & still_there) - _read_columns(after))
    if lost:
        return f"without a CHECK on {', '.join(lost)}, which one held before it"
    # A CHECK that read a column the revision dropped goes with the column.
    gone = {column.lower() for column in before.columns} - still_there
    kept = [check for check in before.checks if not check_columns(check) & gone]
    if len(after.checks) < len(kept):
        return f"with {len(after.checks)} CHECK(s) where it had {len(kept)}"
    return None


def rule_revisions_keep_their_checks(
    history: CheckHistory,
    exempt: Mapping[tuple[str, str], str] = CHECKS_DROPPED_BY_DESIGN,
) -> list[str]:
    """No revision leaves a table it keeps with fewer CHECKs, or a column it keeps without the
    CHECK it had, unless ``exempt`` names it; every entry still names a revision that does."""
    problems: list[str] = []
    needed: set[tuple[str, str]] = set()
    for chain, revisions in history.items():
        previous: Mapping[str, TableChecks] = {}
        for revision, tables in revisions:
            for name, before in previous.items():
                now = tables.get(name)
                lost = None if now is None else _lost_checks(before, now)
                if lost is None:
                    continue
                if (chain, revision) in exempt:
                    needed.add((chain, revision))
                    continue
                problems.append(
                    f"{chain}: revision {revision} leaves {name} {lost}; a rebuild by"
                    " batch_alter_table drops an unnamed CHECK, so declare it again (by name, in"
                    " table_args), or list the revision on CHECKS_DROPPED_BY_DESIGN in"
                    " tools/dbgen/rules.py with the reason"
                )
            previous = tables
    problems.extend(
        f"{chain}: revision {revision} is on CHECKS_DROPPED_BY_DESIGN, but it drops no CHECK;"
        " remove the entry from tools/dbgen/rules.py"
        for chain, revision in exempt
        if chain in history and (chain, revision) not in needed
    )
    return problems


# (chain, revision) -> why that revision may leave a table it keeps without a trigger it had.
# Empty: no revision so far drops one.
TRIGGERS_DROPPED_BY_DESIGN: Final[Mapping[tuple[str, str], str]] = MappingProxyType({})


def rule_revisions_keep_their_triggers(
    history: CheckHistory,
    exempt: Mapping[tuple[str, str], str] = TRIGGERS_DROPPED_BY_DESIGN,
) -> list[str]:
    """No revision leaves a table it keeps without a trigger it had, unless ``exempt`` names it;
    every entry still names a revision that does."""
    problems: list[str] = []
    needed: set[tuple[str, str]] = set()
    for chain, revisions in history.items():
        previous: Mapping[str, TableChecks] = {}
        for revision, tables in revisions:
            for name, before in previous.items():
                now = tables.get(name)
                lost = [] if now is None else sorted(set(before.triggers) - set(now.triggers))
                if not lost:
                    continue
                if (chain, revision) in exempt:
                    needed.add((chain, revision))
                    continue
                problems.append(
                    f"{chain}: revision {revision} leaves {name} without its trigger(s)"
                    f" {', '.join(lost)}; a rebuild by batch_alter_table drops a table's triggers,"
                    " so create them again in the same revision, or list the revision on"
                    " TRIGGERS_DROPPED_BY_DESIGN in tools/dbgen/rules.py with the reason"
                )
            previous = tables
    problems.extend(
        f"{chain}: revision {revision} is on TRIGGERS_DROPPED_BY_DESIGN, but it drops no trigger;"
        " remove the entry from tools/dbgen/rules.py"
        for chain, revision in exempt
        if chain in history and (chain, revision) not in needed
    )
    return problems


REVISION_RULES: tuple[Callable[[CheckHistory], list[str]], ...] = (
    rule_revisions_keep_their_checks,
    rule_revisions_keep_their_triggers,
)


def revision_problems(history: CheckHistory) -> list[str]:
    return [problem for rule in REVISION_RULES for problem in rule(history)]


# --- a recorded revision never changes unseen ---------------------------------------------------

REVISIONS_RECORD: Final = "tools/dbgen/revisions.json"
RECORD_REVISIONS: Final = "python -m tools.dbgen --record-revisions"
_RECORD_HOW: Final = (
    " If it is a new revision, or one not yet released (its branch is not merged) that was changed"
    f" on purpose, record it: run {RECORD_REVISIONS} in backend/ and commit {REVISIONS_RECORD}"
    " with it. A released revision is never edited (AGENTS.md rule 9): undo the change and put it"
    " in a new revision."
)


def revision_digest(content: bytes) -> str:
    """The SHA-256 of a revision file; a CRLF checkout hashes like an LF one."""
    return hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()


def rule_revisions_as_recorded(
    recorded: Mapping[str, str], current: Mapping[str, str]
) -> list[str]:
    """Every revision file (path under ``migrations/`` -> digest) is recorded with its digest,
    and every recorded one still exists."""
    problems: list[str] = []
    for path, digest in sorted(current.items()):
        if path not in recorded:
            problems.append(f"{path} is not recorded in {REVISIONS_RECORD}.{_RECORD_HOW}")
        elif recorded[path] != digest:
            problems.append(
                f"{path} changed after it was recorded in {REVISIONS_RECORD}, and a database"
                f" already at that revision never runs its new text.{_RECORD_HOW}"
            )
    problems.extend(
        f"{path} is recorded in {REVISIONS_RECORD} but no longer exists; a released revision is"
        " never removed or renamed. If it was never released, record the revisions again: run"
        f" {RECORD_REVISIONS} in backend/."
        for path in sorted(recorded)
        if path not in current
    )
    return problems


SCHEMA_RULES: tuple[Callable[[Schema], list[str]], ...] = (
    rule_every_column_has_a_python_type,
    rule_names_fit_a_row,
    rule_shared_tables_match,
    rule_reference_columns_have_a_foreign_key,
    rule_foreign_keys_are_indexed,
    rule_foreign_keys_declare_on_delete,
    rule_new_tables_are_strict,
    rule_closed_value_columns_have_a_check,
)


def schema_problems(schema: Schema) -> list[str]:
    return [problem for rule in SCHEMA_RULES for problem in rule(schema)]
