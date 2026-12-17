"""A discussion's runs, their rounds and the outcomes they reach, over SQLAlchemy."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db.generated.board import (
    DISCUSSION_OUTCOMES_COLUMNS,
    DISCUSSION_ROUNDS_COLUMNS,
    DISCUSSION_RUNS_COLUMNS,
    DiscussionOutcomesRow,
    DiscussionRoundsRow,
    DiscussionRunsRow,
)

_RUNS = sql.column_list(DISCUSSION_RUNS_COLUMNS)
_ROUNDS = sql.column_list(DISCUSSION_ROUNDS_COLUMNS)
_OUTCOMES = sql.column_list(DISCUSSION_OUTCOMES_COLUMNS)

_RUN = text(f"SELECT {_RUNS} FROM discussion_runs WHERE id = :id")  # noqa: S608 - generated
_RECENT_RUNS = text(
    f"SELECT {_RUNS} FROM discussion_runs"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY created_at DESC LIMIT :limit"
)
_ACTIVE_RUN = text(
    f"SELECT {_RUNS} FROM discussion_runs"  # noqa: S608 - generated
    " WHERE discussion_id = :id AND status IN ('running','paused')"
    " ORDER BY created_at DESC LIMIT 1"
)
_ADD_RUN = text(
    "INSERT INTO discussion_runs (id, discussion_id, status, autonomy, rounds_requested, "
    "rounds_completed, token_budget, tokens_used, time_budget_seconds, elapsed_ms, stop_reason,"
    " error, started_by_actor_id, started_by_type, started_by_name, created_at, started_at, "
    "finished_at) VALUES (:id, :discussion_id, :status, :autonomy, :rounds_requested, "
    ":rounds_completed, :token_budget, :tokens_used, :time_budget_seconds, :elapsed_ms, "
    ":stop_reason, :error, :started_by_actor_id, :started_by_type, :started_by_name, "
    ":created_at, :started_at, :finished_at)"
)
_PAUSE = text(
    "UPDATE discussion_runs SET status = 'paused', stop_reason = :reason"
    " WHERE id = :id AND status = 'running'"
)
_RESUME = text("UPDATE discussion_runs SET status = 'running', stop_reason = NULL WHERE id = :id")
_END = text(
    "UPDATE discussion_runs SET status = :status, stop_reason = :reason, error = :error,"
    " finished_at = :now WHERE id = :id AND status IN ('running','paused')"
)
_STOP = text(
    "UPDATE discussion_runs SET status = 'stopped', stop_reason = 'human_stop',"
    " finished_at = :now WHERE id = :id AND status IN ('running','paused')"
)
_FAIL = text(
    "UPDATE discussion_runs SET status = 'failed', stop_reason = 'error', error = :error,"
    " finished_at = :now WHERE id = :id AND status IN ('running','paused')"
)
_FAIL_INTERRUPTED = text(
    "UPDATE discussion_runs SET status = 'failed', stop_reason = 'process_restart',"
    " error = 'process_restart', finished_at = :now WHERE status IN ('running','paused')"
)
_RUN_ROUND = text(
    "UPDATE discussion_runs SET rounds_completed = :round, elapsed_ms = elapsed_ms + :elapsed"
    " WHERE id = :id"
)
_ADD_TOKENS = text("UPDATE discussion_runs SET tokens_used = tokens_used + :tokens WHERE id = :id")
_ROUNDS_OF = text(
    f"SELECT {_ROUNDS} FROM discussion_rounds"  # noqa: S608 - generated
    " WHERE run_id = :id ORDER BY round_number"
)
_LAST_ROUND = text(
    f"SELECT {_ROUNDS} FROM discussion_rounds"  # noqa: S608 - generated
    " WHERE run_id = :id ORDER BY round_number DESC LIMIT 1"
)
_NEWEST_ROUND = text(
    f"SELECT {_ROUNDS} FROM discussion_rounds"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY created_at DESC, rowid DESC LIMIT 1"
)
_NEWEST_ROUNDS = text(
    f"SELECT {_ROUNDS} FROM discussion_rounds r"  # noqa: S608 - generated
    " WHERE r.discussion_id IN :ids AND r.id = (SELECT n.id FROM discussion_rounds n"
    "   WHERE n.discussion_id = r.discussion_id ORDER BY n.created_at DESC, n.rowid DESC LIMIT 1)"
).bindparams(bindparam("ids", expanding=True))
_ADD_ROUND = text(
    "INSERT INTO discussion_rounds (id, discussion_id, run_id, round_number, status, answers, "
    "failures, repeats, tokens_used, elapsed_ms, created_at, finished_at, synthesis_json) VALUES "
    "(:id, :discussion_id, :run_id, :round_number, :status, :answers, :failures, :repeats, "
    ":tokens_used, :elapsed_ms, :created_at, :finished_at, :synthesis_json)"
)
_NEWEST_OUTCOME = text(
    f"SELECT {_OUTCOMES} FROM discussion_outcomes"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY created_at DESC, rowid DESC LIMIT 1"
)
_ADD_OUTCOME = text(
    "INSERT INTO discussion_outcomes (id, discussion_id, summary, payload_json, created_at)"
    " VALUES (:id, :discussion_id, :summary, :payload_json, :created_at)"
)


class SqlDiscussionRunRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def get(self, run_id: str) -> DiscussionRunsRow | None:
        row = self._connection.execute(_RUN, {"id": run_id}).mappings().first()
        return None if row is None else DiscussionRunsRow.from_mapping(row)

    def recent(self, discussion_id: str, *, limit: int) -> list[DiscussionRunsRow]:
        parameters = {"id": discussion_id, "limit": limit}
        result = self._connection.execute(_RECENT_RUNS, parameters).mappings()
        return [DiscussionRunsRow.from_mapping(row) for row in result]

    def active(self, discussion_id: str) -> DiscussionRunsRow | None:
        row = self._connection.execute(_ACTIVE_RUN, {"id": discussion_id}).mappings().first()
        return None if row is None else DiscussionRunsRow.from_mapping(row)

    def add(self, row: DiscussionRunsRow) -> None:
        self._connection.execute(_ADD_RUN, asdict(row))

    def pause(self, run_id: str, reason: str | None) -> None:
        self._connection.execute(_PAUSE, {"reason": reason, "id": run_id})

    def resume(self, run_id: str) -> None:
        self._connection.execute(_RESUME, {"id": run_id})

    def end(
        self, run_id: str, *, status: str, reason: str | None, now: str, error: str | None = None
    ) -> None:
        parameters = {
            "status": status,
            "reason": reason,
            "error": error,
            "now": now,
            "id": run_id,
        }
        self._connection.execute(_END, parameters)

    def stop(self, run_id: str, *, now: str) -> None:
        self._connection.execute(_STOP, {"now": now, "id": run_id})

    def fail(self, run_id: str, *, error: str, now: str) -> None:
        self._connection.execute(_FAIL, {"error": error, "now": now, "id": run_id})

    def fail_interrupted(self, *, now: str) -> int:
        return int(self._connection.execute(_FAIL_INTERRUPTED, {"now": now}).rowcount or 0)

    def record_round(self, run_id: str, *, round_number: int, elapsed_ms: int) -> None:
        parameters = {"round": round_number, "elapsed": elapsed_ms, "id": run_id}
        self._connection.execute(_RUN_ROUND, parameters)

    def add_tokens(self, run_id: str, tokens: int) -> None:
        self._connection.execute(_ADD_TOKENS, {"tokens": tokens, "id": run_id})


class SqlDiscussionRoundRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def for_run(self, run_id: str) -> list[DiscussionRoundsRow]:
        result = self._connection.execute(_ROUNDS_OF, {"id": run_id}).mappings()
        return [DiscussionRoundsRow.from_mapping(row) for row in result]

    def last_for_run(self, run_id: str) -> DiscussionRoundsRow | None:
        row = self._connection.execute(_LAST_ROUND, {"id": run_id}).mappings().first()
        return None if row is None else DiscussionRoundsRow.from_mapping(row)

    def newest_for_thread(self, discussion_id: str) -> DiscussionRoundsRow | None:
        row = self._connection.execute(_NEWEST_ROUND, {"id": discussion_id}).mappings().first()
        return None if row is None else DiscussionRoundsRow.from_mapping(row)

    def newest_for_threads(self, discussion_ids: Sequence[str]) -> dict[str, DiscussionRoundsRow]:
        if not discussion_ids:
            return {}
        parameters = {"ids": list(discussion_ids)}
        result = self._connection.execute(_NEWEST_ROUNDS, parameters).mappings()
        rows = [DiscussionRoundsRow.from_mapping(row) for row in result]
        return {row.discussion_id: row for row in rows}

    def add(self, row: DiscussionRoundsRow) -> None:
        self._connection.execute(_ADD_ROUND, asdict(row))


class SqlDiscussionOutcomeRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def newest(self, discussion_id: str) -> DiscussionOutcomesRow | None:
        row = self._connection.execute(_NEWEST_OUTCOME, {"id": discussion_id}).mappings().first()
        return None if row is None else DiscussionOutcomesRow.from_mapping(row)

    def add(self, row: DiscussionOutcomesRow) -> None:
        self._connection.execute(_ADD_OUTCOME, asdict(row))
