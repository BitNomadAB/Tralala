"""SQL text whose variable parts come from literals only.

Values always travel as bind parameters, and a list of values as an expanding bind parameter
(``IN :ids``). The only parts of a statement that may be formatted into its text are identifiers
and fragments taken from a module-level tuple of string literals. These helpers do the taking: they
return text from the tuple they are given and refuse any name that is not in it, so request input
can never become SQL. A statement formatted from their result carries ``# noqa: S608`` with a reason
that names the tuple.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable

type Filters = tuple[tuple[str, str], ...]
"""Named WHERE fragments as ``(name, fragment)`` pairs, in the order the statement lists them."""


def identifier(name: str, allowed: tuple[str, ...]) -> str:
    """``name`` when it is one of ``allowed``; anything else is a programming error."""
    if name not in allowed:
        raise ValueError(f"{name!r} is not an allowed SQL identifier")
    return name


def _chosen(names: Iterable[str], allowed: tuple[str, ...]) -> list[str]:
    wanted = set(names)
    unknown = wanted.difference(allowed)
    if unknown:
        raise ValueError(f"not allowed SQL identifiers: {sorted(unknown)}")
    return [column for column in allowed if column in wanted]


def assignments(names: Iterable[str], allowed: tuple[str, ...]) -> str:
    """``a = :a, b = :b`` for the named columns, in the order of ``allowed``."""
    return ", ".join(f"{column} = :{column}" for column in _chosen(names, allowed))


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def column_list(columns: tuple[str, ...], table: str = "", prefix: str = "") -> str:
    """``a, b, c``: a select list, such as a generated row's column tuple.

    In a join, ``table`` qualifies each column with the table's alias (``t.a``), and ``prefix``
    also names each one ``<prefix>a`` in the result (``t.a AS pa``), so the columns of a joined
    row cannot collide with another table's; ``values.prefixed`` reads them back by their own
    names. Both are literals at the call site, and anything but a plain name is refused.
    """
    for name in (table, prefix):
        if name and not _NAME.fullmatch(name):
            raise ValueError(f"{name!r} is not a table alias or a column prefix")
    qualifier = f"{table}." if table else ""
    if prefix:
        return ", ".join(f"{qualifier}{column} AS {prefix}{column}" for column in columns)
    return ", ".join(f"{qualifier}{column}" for column in columns)


def insert_columns(names: Iterable[str], allowed: tuple[str, ...]) -> tuple[str, str]:
    """An INSERT's column list and its ``:column`` placeholders, in the order of ``allowed``."""
    columns = _chosen(names, allowed)
    return ", ".join(columns), ", ".join(f":{column}" for column in columns)


LIKE_ESCAPE = "\\"
"""The escape character of a pattern from :func:`like_contains`; its statement says
``LIKE :q ESCAPE '\\'``."""


def like_contains(text: str) -> str:
    """A ``LIKE`` pattern that matches ``text`` anywhere in a value, with ``%``, ``_`` and the
    escape character itself taken literally, so a person's free text is never a wildcard. The
    statement names :data:`LIKE_ESCAPE` with ``ESCAPE``; ASCII letters still ignore case."""
    escaped = (
        text.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
        .replace("%", f"{LIKE_ESCAPE}%")
        .replace("_", f"{LIKE_ESCAPE}_")
    )
    return f"%{escaped}%"


def where(filters: Filters, selected: Collection[str]) -> str:
    """`` WHERE a AND b`` for the selected filter names, in the order of ``filters``.

    Empty when nothing is selected. A selected name that is not a filter is refused rather than
    skipped, because a filter dropped by a typo would widen the result without a sound.
    """
    known = {name for name, _ in filters}
    unknown = set(selected).difference(known)
    if unknown:
        raise ValueError(f"unknown SQL filters: {sorted(unknown)}")
    chosen = [fragment for name, fragment in filters if name in selected]
    return f" WHERE {' AND '.join(chosen)}" if chosen else ""
