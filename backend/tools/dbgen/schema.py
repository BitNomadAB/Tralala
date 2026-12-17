"""Migrate both chains into memory and describe their tables for the rules and the rows."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field

from sqlalchemy import Connection, create_engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import StaticPool

from app.storage.schema import ensure_fts, runner

from . import BuildError
from .rules_check_sql import check_expressions
from .rules_revisions import RevisionCheck, RevisionChecks, TableChecks
from .rules_strict import migration_hint, sqlite_problem
from .rules_tables import Column, ForeignKey, Index, Table, python_type

CHAINS = ("registry", "board")

# Tables that are not rows of the application: Alembic's bookkeeping and the FTS5 index (a search
# accelerator outside the schema contract, see app/storage/schema/fts.py) with its shadow tables.
EXCLUDED_TABLES = frozenset(
    {
        "alembic_version",
        "cards_fts",
        "cards_fts_config",
        "cards_fts_data",
        "cards_fts_docsize",
        "cards_fts_idx",
        "loop_history_fts",
        "loop_history_fts_config",
        "loop_history_fts_data",
        "loop_history_fts_docsize",
        "loop_history_fts_idx",
    }
)


# --- migrations ---------------------------------------------------------------------------------


def chain_problems(chain: str) -> list[str]:
    """A chain is linear: one base (the baseline), one head, no merge and no branch point."""
    script = runner.script_directory(chain)
    problems: list[str] = []
    heads = script.get_heads()
    if len(heads) != 1:
        problems.append(
            f"{chain}: {len(heads)} heads ({', '.join(sorted(heads))}); rebase the newer revision"
            " onto the other so the chain stays linear"
        )
    revisions = list(script.walk_revisions())
    for revision in revisions:
        if not (revision.down_revision is None or isinstance(revision.down_revision, str)):
            problems.append(f"{chain}: {revision.revision} merges several revisions")
        if revision.is_branch_point:
            problems.append(f"{chain}: {revision.revision} has more than one next revision")
    bases = [revision.revision for revision in revisions if revision.down_revision is None]
    if bases != [runner.CHAIN_BASELINES[chain]]:
        problems.append(
            f"{chain}: base revision(s) {bases}, expected [{runner.CHAIN_BASELINES[chain]!r}]"
        )
    return problems


@dataclass(frozen=True, slots=True)
class Migrated:
    """A chain migrated to its head, the revision that created each table it holds there and the
    CHECKs of every table after each revision, in the order they applied."""

    database: sqlite3.Connection
    created_by: Mapping[str, str]
    checks: RevisionChecks = field(default_factory=tuple[RevisionCheck, ...])


def migrate(chain: str) -> Migrated:
    """A new in-memory database at the chain's head, migrated the way the application does it.

    The revisions run in one transaction, as the Migration Manager runs them, but one upgrade call
    each, so the tables present after every revision are known: a table was created by the revision
    after which its name appears (and appears again, after a revision dropped it). A rebuild by
    ``batch_alter_table`` keeps the name and is not a creation. The CHECKs of every table are read
    after each revision too, so a rule can compare a revision with the one before it.
    """
    problem = sqlite_problem(sqlite3.sqlite_version_info)
    if problem:
        raise BuildError(problem)
    database = sqlite3.connect(":memory:", check_same_thread=False)
    try:
        created_by, checks = _upgrade(chain, database)
    except BaseException:
        database.close()
        raise
    return Migrated(database=database, created_by=created_by, checks=checks)


def _checks_now(connection: Connection) -> dict[str, TableChecks]:
    """Every table outside the exclusion list with its columns, the expressions of its CHECKs and
    the names of its triggers."""
    statements: list[tuple[str, str | None]] = [
        (str(name), None if sql is None else str(sql))
        for name, sql in connection.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    triggers: dict[str, list[str]] = {}
    for trigger, table in connection.exec_driver_sql(
        "SELECT name, tbl_name FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
    ):
        triggers.setdefault(str(table), []).append(str(trigger))
    found: dict[str, TableChecks] = {}
    for name, sql in statements:
        if name in EXCLUDED_TABLES:
            continue
        columns = tuple(
            str(column)
            for (column,) in connection.exec_driver_sql(
                "SELECT name FROM pragma_table_info(?)", (name,)
            )
        )
        found[name] = TableChecks(
            columns=columns,
            checks=check_expressions(sql or ""),
            triggers=tuple(triggers.get(name, ())),
        )
    return found


def _upgrade(
    chain: str, database: sqlite3.Connection
) -> tuple[dict[str, str], RevisionChecks]:
    """Apply the chain revision by revision; each table at the head with its creating revision,
    and the CHECKs of every table after each revision."""
    revisions = [revision.revision for revision in runner.script_directory(chain).walk_revisions()]
    engine = create_engine("sqlite://", creator=lambda: database, poolclass=StaticPool)
    created_by: dict[str, str] = {}
    checks: list[RevisionCheck] = []
    try:
        with engine.begin() as connection:
            for revision in reversed(revisions):
                try:
                    runner.upgrade(chain, connection, revision)
                except DBAPIError as exc:
                    error = str(exc.orig)
                    raise BuildError(
                        f"{chain}: revision {revision} does not apply: {error}"
                        f"{migration_hint(error)}"
                    ) from exc
                created_by = {
                    name: created_by.get(name, revision) for name in runner.table_names(connection)
                }
                checks.append((revision, _checks_now(connection)))
        if chain == "board" and not ensure_fts(engine).available:
            raise BuildError(
                "this Python's SQLite cannot create FTS5 tables, so the board's search statements"
                " cannot be checked; build with a Python whose SQLite has FTS5"
            )
    finally:
        engine.dispose(close=False)
    return created_by, tuple(checks)


# --- tables -------------------------------------------------------------------------------------


def _primary_key(database: sqlite3.Connection, table: str) -> tuple[str, ...]:
    rows: list[tuple[str, int]] = database.execute(
        "SELECT name, pk FROM pragma_table_info(?) WHERE pk > 0", (table,)
    ).fetchall()
    return tuple(name for name, _position in sorted(rows, key=lambda row: row[1]))


def _foreign_keys(database: sqlite3.Connection, table: str) -> tuple[ForeignKey, ...]:
    """Each key with its columns in order; naming no parent column means the parent's PK."""
    rows: list[tuple[int, str, str, str | None, str]] = database.execute(
        'SELECT id, "table", "from", "to", on_delete FROM pragma_foreign_key_list(?)'
        " ORDER BY id, seq",
        (table,),
    ).fetchall()
    grouped: dict[int, list[tuple[str, str, str | None, str]]] = {}
    for key, parent, column, parent_column, on_delete in rows:
        grouped.setdefault(key, []).append((parent, column, parent_column, on_delete))
    keys: list[ForeignKey] = []
    for parts in grouped.values():
        parent, on_delete = parts[0][0], parts[0][3]
        named = tuple(part[2] for part in parts if part[2] is not None)
        keys.append(
            ForeignKey(
                columns=tuple(part[1] for part in parts),
                parent=parent,
                parent_columns=(
                    named if len(named) == len(parts) else _primary_key(database, parent)
                ),
                on_delete=on_delete.upper(),
            )
        )
    return tuple(keys)


def _indexes(database: sqlite3.Connection, table: str) -> list[Index]:
    """Every index SQLite keeps for the table, including those behind PRIMARY KEY and UNIQUE."""
    found: list[Index] = []
    listed: list[tuple[str, int]] = database.execute(
        "SELECT name, partial FROM pragma_index_list(?) ORDER BY name", (table,)
    ).fetchall()
    for index, partial in listed:
        keys: list[tuple[str | None]] = database.execute(
            "SELECT name FROM pragma_index_info(?) ORDER BY seqno", (index,)
        ).fetchall()
        found.append(
            Index(
                name=index,
                columns=tuple(column or "" for (column,) in keys),
                partial=bool(partial),
            )
        )
    return found


def _strict(database: sqlite3.Connection, table: str) -> bool:
    """Whether the table was created STRICT (``pragma_table_list``, SQLite 3.37 and later)."""
    row: tuple[int] | None = database.execute(
        "SELECT strict FROM pragma_table_list WHERE schema = 'main' AND name = ?", (table,)
    ).fetchone()
    return row is not None and bool(row[0])


def read_tables(migrated: Migrated) -> list[Table]:
    """Every table outside the exclusion list: columns in declaration order, keys, indexes, whether
    it is STRICT, the revision that created it and the expressions of its CHECKs."""
    database = migrated.database
    names = [
        str(name)
        for (name,) in database.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            " ORDER BY name"
        )
    ]
    created: list[tuple[str, str | None]] = database.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    statements = {name: sql or "" for name, sql in created}
    tables: list[Table] = []
    for name in names:
        if name in EXCLUDED_TABLES:
            continue
        rows: list[tuple[int, str, str, int, str | None, int, int]] = database.execute(
            "SELECT cid, name, type, \"notnull\", dflt_value, pk, hidden"
            " FROM pragma_table_xinfo(?)",
            (name,),
        ).fetchall()
        key_columns = sum(1 for row in rows if row[5])
        columns: list[Column] = []
        indexes = _indexes(database, name)
        for _cid, column, declared, not_null, default, primary, hidden in rows:
            if hidden:
                raise BuildError(
                    f"{name}.{column} is a hidden column; a virtual table belongs on"
                    " EXCLUDED_TABLES in tools/dbgen/schema.py"
                )
            # An INTEGER PRIMARY KEY is the rowid and is never NULL, NOT NULL or not; it is the
            # table's own b-tree key, so it is indexed without an entry in pragma_index_list.
            rowid = bool(primary) and key_columns == 1 and declared.upper() == "INTEGER"
            if rowid:
                indexes.append(Index(name="rowid", columns=(column,)))
            columns.append(
                Column(
                    name=column,
                    declared=declared,
                    python=python_type(declared) or "",
                    nullable=not not_null and not rowid,
                    default=default,
                )
            )
        tables.append(
            Table(
                name=name,
                columns=tuple(columns),
                foreign_keys=_foreign_keys(database, name),
                indexes=tuple(indexes),
                strict=_strict(database, name),
                created_by=migrated.created_by.get(name, ""),
                checks=check_expressions(statements.get(name, "")),
            )
        )
    return tables
