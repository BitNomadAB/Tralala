"""``LogRepository`` over SQLAlchemy."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db.generated.registry import LOG_SETTINGS_COLUMNS, LogSettingsRow
from ..log_entries import LOG_SETTINGS_ID, NewLogEntry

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
