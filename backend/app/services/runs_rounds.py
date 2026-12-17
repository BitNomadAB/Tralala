"""How a round ends a discussion run, and the writes that record a round and a run's end.

``RunService`` reads the run, asks the engine for one round and opens the board unit of work; the
functions here take the open repositories, the time, the id source and the event service, write in
the order the service always did, and return the events to publish once the write is committed.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from ..core.context import ActorContext
from ..db.generated.board import DiscussionOutcomesRow, DiscussionRoundsRow, DiscussionRunsRow
from ..repositories.board import BoardRepositories
from .activity import activity_entry
from .discussion_synthesis import RoundSynthesis, latest_answers, synthesize
from .events import (
    CONSENSUS_PROPOSED,
    ROUND_COMPLETED,
    RUN_FINISHED,
    STATUS_CHANGED,
    Event,
    EventService,
)
from .global_roles import FAILED_REASONS, PARTLY_FAILED
from .orchestrator_round import Failure, RoundOutcome
from .runs_views import ACTIVE_RUN_STATUSES, require_run

# The statuses a round or a decision ends a run with, or leaves it paused in.
type RunEnding = Literal[
    "completed", "paused", "stopped", "failed", "budget_exhausted", "no_progress"
]


def classify(run: DiscussionRunsRow, outcome: RoundOutcome) -> tuple[RunEnding, str | None]:
    """How a round ends the run, if it does: the run status and the reason. A participant that
    could not answer fails the run after its round (``participant_failed``), so whoever started
    it hears of it, while the other participants' answers stand."""
    interrupted = outcome["interrupted"]
    if interrupted == "stopped" or interrupted == "paused":
        return interrupted, interrupted
    if outcome["answers"] == 0 and len(outcome["failures"]) >= outcome["participants"]:
        return "failed", "all_participants_failed"
    if outcome["failures"]:
        return "failed", PARTLY_FAILED
    if outcome["answers"] == 0 and outcome["repeats"]:
        return "no_progress", "duplicate_answers"
    if outcome["budget_hit"]:
        return "budget_exhausted", "token_budget"
    if outcome["time_hit"]:
        return "budget_exhausted", "time_budget"
    if outcome["unanimous"]:
        return "completed", "consensus"
    elapsed = run.elapsed_ms + outcome["elapsed_ms"]
    budget = run.time_budget_seconds
    if budget is not None and elapsed > budget * 1000:
        return "budget_exhausted", "time_budget"
    return "completed", None


def failed_calls(failures: Sequence[Failure], *, limit: int = 2000) -> str:
    """Every failed call of a round as ``agent: kind``, joined, at most ``limit`` characters:
    what a run that a participant's failure ended records as its error. A failure carries the class
    of what went wrong (``discussion_ask.failure_kind``), so the stored error, which every reader of
    the thread is answered, never holds the provider's words."""
    return "; ".join(f"{failure['agent']}: {failure['error']}" for failure in failures)[:limit]


def run_error(reason: str | None, failures: Sequence[Failure]) -> str | None:
    """The error a run ends with for ``reason``: each failed call when a participant could not
    answer (``FAILED_REASONS``), else none."""
    return failed_calls(failures) if reason in FAILED_REASONS else None


def time_exhausted(run: DiscussionRunsRow) -> bool:
    budget = run.time_budget_seconds
    if budget is None:
        return False
    return run.elapsed_ms > budget * 1000


def ended_before_round(run: DiscussionRunsRow) -> tuple[RunEnding, str] | None:
    """How the run ends before its next round, if it does: its rounds are all answered, or its
    time is spent."""
    if run.rounds_completed >= run.rounds_requested:
        return "completed", "rounds_completed"
    if time_exhausted(run):
        return "budget_exhausted", "time_budget"
    return None


def started_by(run: DiscussionRunsRow) -> ActorContext:
    return ActorContext(
        actor_id=run.started_by_actor_id,
        actor_type=run.started_by_type,
        actor_name=run.started_by_name,
        scopes=frozenset({"discussions:write"}),
    )


def record_event(  # noqa: PLR0913 - passes EventService.record its keywords, with the actor
    events: EventService | None,
    repos: BoardRepositories,
    *,
    discussion_id: str,
    type: str,
    payload: Mapping[str, object],
    actor: ActorContext | None = None,
) -> Event | None:
    if events is None:
        return None
    return events.record(
        repos, discussion_id=discussion_id, type=type, payload=payload, actor=actor
    )


def log_run_activity(  # noqa: PLR0913 - the activity entry's fields, each named by its caller
    repos: BoardRepositories,
    actor: ActorContext,
    action: str,
    discussion_id: str,
    changes: Mapping[str, object],
    now: str,
    *,
    new_id: Callable[[], str],
) -> None:
    repos.activity.add(
        activity_entry(
            actor,
            action=action,
            entity_type="discussion",
            entity_id=discussion_id,
            changes=changes,
            entry_id=new_id(),
            timestamp=now,
        )
    )


def round_synthesis(
    repos: BoardRepositories, discussion_id: str, round_number: int
) -> RoundSynthesis:
    """The decision support for the thread as the round leaves it, from each participant's latest
    answer; the thread's round count names the round across runs."""
    participants = repos.participants.for_thread(discussion_id)
    latest = latest_answers(repos.messages.for_thread(discussion_id), participants)
    thread = repos.threads.get(discussion_id)
    thread_round = (thread.round_count if thread is not None else 0) + 1
    return synthesize(
        participants, latest, round_number=round_number, thread_round=thread_round
    )


@dataclass(frozen=True, slots=True)
class FinishedRound:
    """A round the engine answered: its thread, its run, what happened and the status it ends
    with."""

    discussion_id: str
    run: DiscussionRunsRow
    outcome: RoundOutcome
    status: str


@dataclass(frozen=True, slots=True)
class _RoundStanding:
    """What a finished round finds: whether its run still has rounds ahead of it, whether the
    round proposes an agreement, the thread status it leaves, its failures and its decision
    support."""

    live: bool
    proposed: bool
    thread_status: str
    failures: int
    synthesis: RoundSynthesis


def record_round(
    repos: BoardRepositories,
    finished: FinishedRound,
    *,
    now: str,
    new_id: Callable[[], str],
    events: EventService | None,
) -> tuple[Event | None, Event | None, Event | None]:
    """Store a finished round on its run and thread with its decision support; the round, status
    and consensus events.

    A round that arrives when its run is over (a person stopped it while the round was being
    answered) is stored with its counters and changes nothing else: the thread keeps its status,
    whatever was done with it since the stop, and no agreement is proposed."""
    standing = _round_standing(repos, finished)
    _store_round(repos, finished, standing, now=now, new_id=new_id)
    published = _round_events(repos, finished, standing, events)
    _log_round(repos, finished, standing, now=now, new_id=new_id)
    return published


def _round_standing(repos: BoardRepositories, finished: FinishedRound) -> _RoundStanding:
    discussion_id, run = finished.discussion_id, finished.run
    outcome = finished.outcome
    live = require_run(
        repos, discussion_id=discussion_id, run_id=run.id
    ).status in ACTIVE_RUN_STATUSES
    proposed = live and outcome["unanimous"]
    thread = repos.threads.get(discussion_id)
    thread_status = "consensus_proposed" if outcome["unanimous"] else "discussing"
    if not live and thread is not None:
        thread_status = thread.status
    failures = len(outcome["failures"])
    synthesis = round_synthesis(repos, discussion_id, outcome["round_number"])
    return _RoundStanding(live, proposed, thread_status, failures, synthesis)


def _store_round(
    repos: BoardRepositories,
    finished: FinishedRound,
    standing: _RoundStanding,
    *,
    now: str,
    new_id: Callable[[], str],
) -> None:
    discussion_id, run = finished.discussion_id, finished.run
    outcome, status = finished.outcome, finished.status
    synthesis = standing.synthesis
    repos.rounds.add(
        DiscussionRoundsRow(
            id=new_id(),
            discussion_id=discussion_id,
            run_id=run.id,
            round_number=outcome["round_number"],
            status=status,
            answers=outcome["answers"],
            failures=standing.failures,
            repeats=outcome["repeats"],
            tokens_used=outcome["tokens"],
            elapsed_ms=outcome["elapsed_ms"],
            created_at=now,
            finished_at=now,
            synthesis_json=json.dumps(synthesis),
        )
    )
    repos.runs.record_round(
        run.id, round_number=outcome["round_number"], elapsed_ms=outcome["elapsed_ms"]
    )
    repos.threads.record_round(
        discussion_id,
        status=standing.thread_status,
        tokens=outcome["tokens"],
        elapsed_ms=outcome["elapsed_ms"],
        now=now,
    )
    if standing.proposed:
        repos.outcomes.add(
            DiscussionOutcomesRow(
                id=new_id(),
                discussion_id=discussion_id,
                summary="Every participant supports going ahead.",
                payload_json=json.dumps({"synthesis": synthesis}),
                created_at=now,
            )
        )


def _round_events(
    repos: BoardRepositories,
    finished: FinishedRound,
    standing: _RoundStanding,
    events: EventService | None,
) -> tuple[Event | None, Event | None, Event | None]:
    discussion_id, run = finished.discussion_id, finished.run
    outcome, status = finished.outcome, finished.status
    round_event = record_event(
        events,
        repos,
        discussion_id=discussion_id,
        type=ROUND_COMPLETED,
        payload={
            "run_id": run.id,
            "round_number": outcome["round_number"],
            "status": status,
            "answers": outcome["answers"],
            "repeats": outcome["repeats"],
            "failures": standing.failures,
            "tokens_used": outcome["tokens"],
            "elapsed_ms": outcome["elapsed_ms"],
            "synthesis": standing.synthesis,
        },
    )
    status_event = (
        record_event(
            events,
            repos,
            discussion_id=discussion_id,
            type=STATUS_CHANGED,
            payload={
                "status": standing.thread_status,
                "run_state": "running",
                "run_id": run.id,
                "round_number": outcome["round_number"],
            },
        )
        if standing.live
        else None
    )
    consensus_event = (
        record_event(
            events,
            repos,
            discussion_id=discussion_id,
            type=CONSENSUS_PROPOSED,
            payload={"run_id": run.id, "round_number": outcome["round_number"]},
        )
        if standing.proposed
        else None
    )
    return round_event, status_event, consensus_event


def _log_round(
    repos: BoardRepositories,
    finished: FinishedRound,
    standing: _RoundStanding,
    *,
    now: str,
    new_id: Callable[[], str],
) -> None:
    run, outcome = finished.run, finished.outcome
    log_run_activity(
        repos,
        started_by(run),
        "discussion.round_completed",
        finished.discussion_id,
        {
            "run_id": run.id,
            "round": outcome["round_number"],
            "answers": outcome["answers"],
            "repeats": outcome["repeats"],
            "failures": standing.failures,
            "status": finished.status,
        },
        now,
        new_id=new_id,
    )


def finish_run(  # noqa: PLR0913 - the ending RunService decided, and what it writes with
    repos: BoardRepositories,
    *,
    discussion_id: str,
    run_id: str,
    status: RunEnding,
    reason: str | None,
    now: str,
    new_id: Callable[[], str],
    events: EventService | None,
    run_states: Mapping[str, str],
    error: str | None = None,
) -> tuple[Event | None, ...]:
    """End the run, with ``error`` when it failed, or tell of the pause the run already
    carries; the events to publish. None while the run is still running, and none for a run that
    was over before this call (a person stopped it while the round was being answered): whoever
    ended it told of it, and the thread's state may be a newer run's by now."""
    # A round that found its run paused ends nothing and pauses nothing: the request that asked
    # for the pause wrote it. Pausing here again would pause a run that was resumed while the
    # round was still being answered, and nobody would be running it. Any other ending ends the
    # run, also one that was paused after the round's last look at it: an agreement, a failed
    # participant or a used-up budget is not undone by a pause that came too late to stop it.
    run = require_run(repos, discussion_id=discussion_id, run_id=run_id)
    if status == "paused":
        if run.status != "paused":
            return ()
    else:
        if run.status not in ACTIVE_RUN_STATUSES:
            return ()
        repos.runs.end(run_id, status=status, reason=reason, now=now, error=error)
        run = require_run(repos, discussion_id=discussion_id, run_id=run_id)
    run_state = run_states.get(run.status, "idle")
    repos.threads.set_run_state(discussion_id, run_state, now=now)
    finished_event = record_event(
        events,
        repos,
        discussion_id=discussion_id,
        type=RUN_FINISHED,
        payload={
            "run_id": run_id,
            "run_status": run.status,
            "stop_reason": run.stop_reason,
            "rounds_completed": run.rounds_completed,
            "rounds_requested": run.rounds_requested,
            "tokens_used": run.tokens_used,
            "elapsed_ms": run.elapsed_ms,
        },
    )
    thread = repos.threads.get(discussion_id)
    status_event = record_event(
        events,
        repos,
        discussion_id=discussion_id,
        type=STATUS_CHANGED,
        payload={
            "run_state": run_state,
            "run_id": run_id,
            "status": thread.status if thread is not None else None,
        },
    )
    log_run_activity(
        repos,
        started_by(run),
        "discussion.run_finished",
        discussion_id,
        {"run_id": run_id, "status": run.status, "stop_reason": run.stop_reason},
        now,
        new_id=new_id,
    )
    return finished_event, status_event


@dataclass(frozen=True, slots=True)
class FailedRun:
    """A run that ends in an error: its thread, its id and the error."""

    discussion_id: str
    run_id: str
    error: str


def fail_run(
    repos: BoardRepositories, failed: FailedRun, *, now: str, events: EventService | None
) -> Event | None:
    """Fail a run that has rounds ahead of it; the event to publish once the write is committed.
    One that is over already is left as it is, and there is no event."""
    discussion_id, run_id, error = failed.discussion_id, failed.run_id, failed.error
    failed_event: Event | None = None
    run = repos.runs.get(run_id)
    if run is not None and run.status in ACTIVE_RUN_STATUSES:
        repos.runs.fail(run_id, error=error[:2000], now=now)
        repos.threads.set_run_state(discussion_id, "idle", now=now)
        failed_event = record_event(
            events,
            repos,
            discussion_id=discussion_id,
            type=RUN_FINISHED,
            payload={
                "run_id": run_id,
                "run_status": "failed",
                "stop_reason": "error",
                "error": error,
            },
        )
    return failed_event
