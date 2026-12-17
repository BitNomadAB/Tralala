"""The rules that keep every table expressible as a generated row."""

from __future__ import annotations

import keyword

from .rules_tables import Column, Schema, class_name

# Names a generated row already uses for itself.
_RESERVED_COLUMNS = frozenset({"from_mapping"})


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
