"""The migrated schema as plain data: tables, their columns, keys, indexes and CHECKs, and the names
and types a generated row takes from them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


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


def class_name(table: str) -> str:
    return "".join(part.capitalize() for part in table.split("_")) + "Row"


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
