"""``LogRepository`` over SQLAlchemy."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db import values
from ...db.generated.registry import (
    LOG_ENTRIES_COLUMNS,
    LOG_SETTINGS_COLUMNS,
    LogEntriesRow,
    LogSettingsRow,
)
from ..log_entries import LOG_SETTINGS_ID, LOG_SORTS, LogQuery, NewLogEntry

_APPEND = text(
    "INSERT INTO log_entries"
    " (ts, level, outcome, source, event, logger, request_id, method, path, status,"
    "  duration_ms, actor_id, tool, error_code, error_message, error_type, trace_json,"
    "  extra_json)"
    " VALUES (:ts, :level, :outcome, :source, :event, :logger, :request_id, :method, :path,"
    "         :status, :duration_ms, :actor_id, :tool, :error_code, :error_message,"
    "         :error_type, :trace_json, :extra_json)"
)
_COUNT = text("SELECT count(*) AS n FROM log_entries")
_OLDEST = text("SELECT min(ts) AS ts FROM log_entries")
_DELETE_OLDER = text(
    "DELETE FROM log_entries WHERE id IN"
    " (SELECT id FROM log_entries WHERE ts < :before ORDER BY ts, id LIMIT :limit)"
)
_DELETE_OLDEST = text(
    "DELETE FROM log_entries WHERE id IN"
    " (SELECT id FROM log_entries ORDER BY ts, id LIMIT :limit)"
)
# What a page of the log formats into its SQL text (see core/sql.py). The free text is a pattern
# from ``sql.like_contains``, whose wildcards are escaped with ``sql.LIKE_ESCAPE``.
_LOG_FILTERS: sql.Filters = (
    ("since", "ts >= :since"),
    ("until", "ts <= :until"),
    ("outcome", "outcome = :outcome"),
    ("status", "status = :status"),
    (
        "contains",
        "(event LIKE :contains ESCAPE '\\' OR path LIKE :contains ESCAPE '\\'"
        " OR level LIKE :contains ESCAPE '\\' OR error_code LIKE :contains ESCAPE '\\'"
        " OR error_message LIKE :contains ESCAPE '\\'"
        " OR error_type LIKE :contains ESCAPE '\\' OR tool LIKE :contains ESCAPE '\\'"
        " OR request_id LIKE :contains ESCAPE '\\')",
    ),
)
_SELECT_ENTRIES = (
    f"SELECT {sql.column_list(LOG_ENTRIES_COLUMNS)}"  # noqa: S608 - from LOG_ENTRIES_COLUMNS
    " FROM log_entries"
)
_SETTINGS = text(
    f"SELECT {sql.column_list(LOG_SETTINGS_COLUMNS)}"  # noqa: S608 - from LOG_SETTINGS_COLUMNS
    " FROM log_settings WHERE id = :id"
)
_SAVE_SETTINGS = text(
    "INSERT INTO log_settings (id, keep_days, updated_at, updated_by)"
    " VALUES (:id, :keep_days, :updated_at, :updated_by)"
    " ON CONFLICT(id) DO UPDATE SET"
    "  keep_days = excluded.keep_days,"
    "  updated_at = excluded.updated_at,"
    "  updated_by = excluded.updated_by"
)


def _parameters(entry: NewLogEntry) -> dict[str, object]:
    return {
        "ts": entry.ts,
        "level": entry.level,
        "outcome": entry.outcome,
        "source": entry.source,
        "event": entry.event,
        "logger": entry.logger,
        "request_id": entry.request_id,
        "method": entry.method,
        "path": entry.path,
        "status": entry.status,
        "duration_ms": entry.duration_ms,
        "actor_id": entry.actor_id,
        "tool": entry.tool,
        "error_code": entry.error_code,
        "error_message": entry.error_message,
        "error_type": entry.error_type,
        "trace_json": entry.trace_json,
        "extra_json": entry.extra_json,
    }


def _query_parameters(query: LogQuery) -> dict[str, str | int]:
    """The bind parameters of the conditions ``query`` sets, named as in ``_LOG_FILTERS``."""
    parameters: dict[str, str | int] = {}
    if query.since is not None:
        parameters["since"] = query.since
    if query.until is not None:
        parameters["until"] = query.until
    if query.outcome is not None:
        parameters["outcome"] = query.outcome
    if query.status is not None:
        parameters["status"] = query.status
    if query.contains is not None:
        parameters["contains"] = sql.like_contains(query.contains)
    return parameters


class SqlLogRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def append(self, entries: Sequence[NewLogEntry]) -> None:
        if entries:
            self._connection.execute(_APPEND, [_parameters(entry) for entry in entries])

    def count(self) -> int:
        return int(self._connection.execute(_COUNT).scalar_one())

    def oldest_ts(self) -> str | None:
        found = self._connection.execute(_OLDEST).scalar_one()
        return None if found is None else str(found)

    def delete_older_than(self, before: str, *, limit: int) -> int:
        if limit <= 0:
            return 0
        result = self._connection.execute(_DELETE_OLDER, {"before": before, "limit": limit})
        return int(result.rowcount or 0)

    def delete_oldest_over(self, ceiling: int, *, limit: int) -> int:
        excess = min(limit, self.count() - max(0, ceiling))
        if excess <= 0:
            return 0
        result = self._connection.execute(_DELETE_OLDEST, {"limit": excess})
        return int(result.rowcount or 0)

    def count_matching(self, query: LogQuery) -> int:
        parameters = _query_parameters(query)
        where = sql.where(_LOG_FILTERS, parameters)
        statement = text(
            f"SELECT count(*) AS total FROM log_entries{where}"  # noqa: S608 - from _LOG_FILTERS
        )
        row = self._connection.execute(statement, parameters).mappings().one()
        return values.integer(row, "total")

    def page(
        self, query: LogQuery, *, sort: str, descending: bool, limit: int, offset: int
    ) -> list[LogEntriesRow]:
        parameters = _query_parameters(query)
        where = sql.where(_LOG_FILTERS, parameters)
        column = sql.identifier(sort, LOG_SORTS)
        direction = "DESC" if descending else "ASC"
        then_ts = "" if column == "ts" else f", ts {direction}"
        # The filters come from _LOG_FILTERS and the column from LOG_SORTS (core/sql.py).
        statement = text(
            f"{_SELECT_ENTRIES}{where}"
            f" ORDER BY {column} {direction}{then_ts}, id {direction}"
            " LIMIT :limit OFFSET :offset"
        )
        result = self._connection.execute(
            statement, {**parameters, "limit": limit, "offset": offset}
        ).mappings()
        return [LogEntriesRow.from_mapping(row) for row in result]

    def settings(self) -> LogSettingsRow | None:
        found = self._connection.execute(_SETTINGS, {"id": LOG_SETTINGS_ID}).mappings().first()
        return None if found is None else LogSettingsRow.from_mapping(found)

    def save_settings(self, row: LogSettingsRow) -> None:
        self._connection.execute(
            _SAVE_SETTINGS,
            {
                "id": row.id,
                "keep_days": row.keep_days,
                "updated_at": row.updated_at,
                "updated_by": row.updated_by,
            },
        )
