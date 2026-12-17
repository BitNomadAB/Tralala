"""The rule that a column holding a closed set of values, a flag or a count has a CHECK that names
it."""

from __future__ import annotations

from typing import Final

from .rules import CLOSED_VALUE_COLUMNS, UNCHECKED
from .rules_check_sql import check_columns
from .rules_tables import Column, ColumnKey, Exceptions, Schema

# The names a closed set of values goes by: such a column has a CHECK unless UNCHECKED says why.
CLOSED_NAMES: Final = frozenset({"status", "role", "scope"})
CLOSED_SUFFIX: Final = "_type"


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
