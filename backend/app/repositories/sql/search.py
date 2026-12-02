"""``CardSearchRepository`` over SQLAlchemy."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db import values
from ...db.generated.board import CARDS_COLUMNS, LOOPS_COLUMNS, CardsRow, LoopsRow
from ..search import CardSearch, FoundIn, MentioningCard
from .cards import LABEL_JOIN

_LOOP = "loop__"
# The Tickets that hold a text, in one statement: the CTE gives each card that is not excluded the
# first place that holds the text (title, description, a comment), NULL when none does; its Loop is
# joined under its prefix. ``:pattern`` is ``sql.contains_pattern``'s, escaped with ``\``.
_MENTIONING = text(
    "WITH found AS ("  # noqa: S608 - generated
    f" SELECT {sql.column_list(CARDS_COLUMNS, 'c')}, CASE"
    "  WHEN c.title LIKE :pattern ESCAPE '\\' THEN 'title'"
    "  WHEN c.description LIKE :pattern ESCAPE '\\' THEN 'description'"
    "  WHEN EXISTS (SELECT 1 FROM comments m WHERE m.card_id = c.id"
    "   AND m.content LIKE :pattern ESCAPE '\\') THEN 'comment'"
    " END AS found_in"
    " FROM cards c WHERE c.id NOT IN :exclude)"
    f" SELECT {sql.column_list(CARDS_COLUMNS, 'f')},"
    f" {sql.column_list(LOOPS_COLUMNS, 'l', _LOOP)}, f.found_in"
    " FROM found f JOIN loops l ON l.id = f.loop_id"
    " WHERE f.found_in IS NOT NULL ORDER BY f.updated_at DESC, f.id LIMIT :limit"
).bindparams(bindparam("exclude", expanding=True))
_FOUND_IN: Final[dict[str, FoundIn]] = {
    "title": "title",
    "description": "description",
    "comment": "comment",
}


def _mentioning_card(row: values.ColumnValues) -> MentioningCard:
    found_in = values.text(row, "found_in")
    if found_in not in _FOUND_IN:
        raise ValueError(f"found_in: {found_in!r} is not a place a text is found in")
    return MentioningCard(
        card=CardsRow.from_mapping(row),
        loop=LoopsRow.from_mapping(values.prefixed(row, _LOOP)),
        found_in=_FOUND_IN[found_in],
    )

# What the search formats into its SQL text (see core/sql.py).
_CARD_FTS_JOIN = " JOIN cards_fts f ON f.rowid = c.rowid"
_CARD_SEARCH_FILTERS: sql.Filters = (
    ("loop", "c.loop_id = :loop_id"),
    ("match", "cards_fts MATCH :match"),
    ("q", "(c.title LIKE :q OR c.description LIKE :q)"),
    ("unarchived", "c.archived_at IS NULL"),
    ("priority", "c.priority = :priority"),
    ("label", "(l.id = :label OR l.name = :label)"),
    ("completed", "c.completed_at IS NOT NULL"),
    ("open", "c.completed_at IS NULL"),
    ("overdue", "c.due_at IS NOT NULL AND c.due_at < :now AND c.completed_at IS NULL"),
    ("list", "c.list_id = :list_id"),
)
_CARD_COLUMNS = sql.column_list(CARDS_COLUMNS, "c")


def _filters(search: CardSearch) -> tuple[list[str], dict[str, str]]:
    """The filter names ``search`` selects and the values they bind; ``match`` and ``label`` also
    need their joins (``_CARD_FTS_JOIN``, ``LABEL_JOIN``)."""
    filters = ["loop"]
    parameters = {"loop_id": search.loop_id}
    if search.match is not None:
        filters.append("match")
        parameters["match"] = search.match
    elif search.contains is not None:
        filters.append("q")
        parameters["q"] = f"%{search.contains}%"
    if not search.include_archived:
        filters.append("unarchived")
    if search.priority is not None:
        filters.append("priority")
        parameters["priority"] = search.priority
    if search.label is not None:
        filters.append("label")
        parameters["label"] = search.label
    if search.completed is not None:
        filters.append("completed" if search.completed else "open")
    if search.overdue_at is not None:
        filters.append("overdue")
        parameters["now"] = search.overdue_at
    if search.list_id is not None:
        filters.append("list")
        parameters["list_id"] = search.list_id
    return filters, parameters


class SqlCardSearchRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def count(self, search: CardSearch) -> int:
        filters, parameters = _filters(search)
        joins = ""
        if search.match is not None:
            joins += _CARD_FTS_JOIN
        if search.label is not None:
            joins += LABEL_JOIN
        where = sql.where(_CARD_SEARCH_FILTERS, filters)
        statement = text(
            "SELECT COUNT(DISTINCT c.id) AS total"  # noqa: S608 - from _CARD_FTS_JOIN, LABEL_JOIN, _CARD_SEARCH_FILTERS
            f" FROM cards c{joins}{where}"
        )
        row = self._connection.execute(statement, parameters).mappings().one()
        return values.integer(row, "total")

    def page(self, search: CardSearch, *, limit: int, offset: int) -> list[CardsRow]:
        filters, parameters = _filters(search)
        joins = ""
        if search.match is not None:
            joins += _CARD_FTS_JOIN
        if search.label is not None:
            joins += LABEL_JOIN
        where = sql.where(_CARD_SEARCH_FILTERS, filters)
        statement = text(
            f"SELECT DISTINCT {_CARD_COLUMNS}"  # noqa: S608 - from CARDS_COLUMNS, _CARD_FTS_JOIN, LABEL_JOIN, _CARD_SEARCH_FILTERS
            f" FROM cards c{joins}{where} ORDER BY c.updated_at DESC, c.id"
            " LIMIT :limit OFFSET :offset"
        )
        result = self._connection.execute(
            statement, {**parameters, "limit": limit, "offset": offset}
        )
        return [CardsRow.from_mapping(row) for row in result.mappings()]

    def mentioning(
        self, text: str, *, exclude: Sequence[str], limit: int
    ) -> list[MentioningCard]:
        parameters = {
            "pattern": sql.contains_pattern(text),
            "exclude": list(exclude),
            "limit": limit,
        }
        result = self._connection.execute(_MENTIONING, parameters)
        return [_mentioning_card(row) for row in result.mappings()]
