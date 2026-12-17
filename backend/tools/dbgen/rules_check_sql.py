"""Reading CHECK constraints from SQL: the expressions in a ``CREATE TABLE`` and the names each
expression reads."""

from __future__ import annotations

import re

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
