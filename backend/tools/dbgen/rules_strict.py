"""The STRICT rule for new tables, and what the build tells about SQLite: the version it needs and
advice when a revision does not apply.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from .rules import NON_STRICT_REVISIONS
from .rules_tables import Schema

# STRICT tables and pragma_table_list, which reports them, arrived in SQLite 3.37.0.
MINIMUM_SQLITE: Final = (3, 37, 0)


STRICT_TYPES: Final = ("INT", "INTEGER", "REAL", "TEXT", "BLOB", "ANY")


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
