"""A discussion run as the API answers it, where it stands after a command, and the lookup every
run command starts from."""

from __future__ import annotations

from dataclasses import asdict
from typing import TypedDict

from ..core.errors import NotFound
from ..db.generated.board import DiscussionRoundsRow, DiscussionRunsRow
from ..repositories.board import BoardRepositories
from .discussion_synthesis import read_synthesis
from .global_roles import failure_error
from .orchestrator_round import Failure


class RunEntry(TypedDict):
    """A run as the API answers it: its columns, ``autonomy`` as a boolean, its error as a reader
    is answered it (``global_roles.failure_error``) and its rounds."""

    id: str
    discussion_id: str
    status: str
    autonomy: bool
    rounds_requested: int
    rounds_completed: int
    token_budget: int | None
    tokens_used: int
    time_budget_seconds: int | None
    elapsed_ms: int
    stop_reason: str | None
    error: str | None
    started_by_actor_id: str
    started_by_type: str
    started_by_name: str
    created_at: str
    started_at: str
    finished_at: str | None
    rounds: list[dict[str, object]]


class RunSummary(TypedDict):
    """Where a run stands after a command on it (``RunService``): the thread's state, the run's
    counts, the newest round, each participant's newest position, the calls that failed on the way
    and the run itself."""

    discussion_id: str
    run_id: str
    thread_status: str | None
    status: str | None
    run_state: str
    run_status: str
    rounds_requested: int
    rounds_completed: int
    round_number: int
    tokens_used: int
    elapsed_ms: int
    stop_reason: str | None
    answers: int
    round_status: str | None
    votes: list[dict[str, object]]
    failures: list[Failure]
    pending: bool
    run: RunEntry


def round_entry(row: DiscussionRoundsRow) -> dict[str, object]:
    """A round as the API answers it: its columns, with its decision support as ``synthesis``."""
    entry: dict[str, object] = dict(asdict(row))
    entry.pop("synthesis_json", None)
    entry["synthesis"] = read_synthesis(row.synthesis_json)
    return entry


def serialize_run(
    repos: BoardRepositories, run: DiscussionRunsRow, *, with_rounds: bool = True
) -> RunEntry:
    return {
        "id": run.id,
        "discussion_id": run.discussion_id,
        "status": run.status,
        "autonomy": bool(run.autonomy),
        "rounds_requested": run.rounds_requested,
        "rounds_completed": run.rounds_completed,
        "token_budget": run.token_budget,
        "tokens_used": run.tokens_used,
        "time_budget_seconds": run.time_budget_seconds,
        "elapsed_ms": run.elapsed_ms,
        "stop_reason": run.stop_reason,
        "error": failure_error(run.stop_reason, run.error),
        "started_by_actor_id": run.started_by_actor_id,
        "started_by_type": run.started_by_type,
        "started_by_name": run.started_by_name,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "rounds": (
            [round_entry(row) for row in repos.rounds.for_run(run.id)] if with_rounds else []
        ),
    }


def recent_runs(
    repos: BoardRepositories, discussion_id: str, *, limit: int = 10
) -> list[RunEntry]:
    """The thread's latest runs, newest first, each with its rounds."""
    return [serialize_run(repos, run) for run in repos.runs.recent(discussion_id, limit=limit)]


# A run in one of these has rounds ahead of it; in any other it is over.
ACTIVE_RUN_STATUSES = ("running", "paused")


def require_run(repos: BoardRepositories, *, discussion_id: str, run_id: str) -> DiscussionRunsRow:
    run = repos.runs.get(run_id)
    if run is None or run.discussion_id != discussion_id:
        raise NotFound("Discussion run not found")
    return run


def run_summary(repos: BoardRepositories, *, discussion_id: str, run_id: str) -> RunSummary:
    """Where the run stands after a command on it, as the thread and the run stand in ``repos``."""
    thread = repos.threads.get(discussion_id)
    run = require_run(repos, discussion_id=discussion_id, run_id=run_id)
    last_round = repos.rounds.last_for_run(run_id)
    latest: dict[str, dict[str, object]] = {}
    for vote in repos.votes.newest_first(discussion_id):
        latest.setdefault(
            vote.participant_id,
            {"participant_id": vote.participant_id, "position": vote.position},
        )
    summary = serialize_run(repos, run)
    return {
        "discussion_id": discussion_id,
        "run_id": run_id,
        "thread_status": thread.status if thread else None,
        "status": thread.status if thread else None,
        "run_state": thread.run_state if thread else "idle",
        "run_status": run.status,
        "rounds_requested": run.rounds_requested,
        "rounds_completed": run.rounds_completed,
        "round_number": run.rounds_completed,
        "tokens_used": run.tokens_used,
        "elapsed_ms": run.elapsed_ms,
        "stop_reason": run.stop_reason,
        "answers": last_round.answers if last_round else 0,
        "round_status": last_round.status if last_round else None,
        "votes": list(latest.values()),
        "failures": [],
        "pending": run.status == "running",
        "run": summary,
    }
