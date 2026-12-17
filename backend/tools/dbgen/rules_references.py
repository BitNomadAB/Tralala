"""The rules for a column that names a row: a foreign key or an entry on an exception list, an
index that starts with every key and an explicit ``ON DELETE``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from .rules import EXCEPTION_LISTS
from .rules_tables import ColumnKey, Exceptions, ForeignKey, Schema, Table

REFERENCE_SUFFIXES: Final = ("_id", "_by")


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
