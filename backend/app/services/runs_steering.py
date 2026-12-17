"""What a pause, a resume and a stop write on a discussion run, each admitted in the transaction
that writes it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc
from ..core.errors import Conflict
from ..repositories.board import BoardRepositories
from .board_work import BoardReach
from .events import RUN_FINISHED, STATUS_CHANGED, Event, EventService
from .runs_access import admit
from .runs_rounds import log_run_activity, record_event
from .runs_views import ACTIVE_RUN_STATUSES, require_run


@dataclass(frozen=True, slots=True)
class RunAction:
    """An action on a run: who takes it, in which thread, on which run, with the reach read from
    the registry just before."""

    actor: ActorContext
    discussion_id: str
    run_id: str
    reach: BoardReach | None


def pause_run(
    repos: BoardRepositories, action: RunAction, *, clock: Clock, events: EventService | None
) -> Event | None:
    """Pause a running run; the status event to publish once the write is committed."""
    actor, discussion_id, run_id = action.actor, action.discussion_id, action.run_id
    admit(repos, actor, discussion_id, action.reach)
    run = require_run(repos, discussion_id=discussion_id, run_id=run_id)
    if run.status != "running":
        raise Conflict("Only a running run can be paused", details={"status": run.status})
    now = iso_utc(clock())
    repos.runs.pause(run_id, "paused_by_user")
    repos.threads.set_run_state(discussion_id, "paused", now=now)
    return record_event(
        events, repos, discussion_id=discussion_id, type=STATUS_CHANGED, payload={
            "run_state": "paused", "run_id": run_id
        }
    )


def resume_run(
    repos: BoardRepositories, action: RunAction, *, clock: Clock, events: EventService | None
) -> Event | None:
    """Resume a paused run; the status event to publish once the write is committed."""
    actor, discussion_id, run_id = action.actor, action.discussion_id, action.run_id
    admit(repos, actor, discussion_id, action.reach)
    run = require_run(repos, discussion_id=discussion_id, run_id=run_id)
    if run.status != "paused":
        raise Conflict("Only a paused run can be resumed", details={"status": run.status})
    now = iso_utc(clock())
    repos.runs.resume(run_id)
    repos.threads.set_run_state(discussion_id, "running", now=now)
    return record_event(
        events, repos, discussion_id=discussion_id, type=STATUS_CHANGED, payload={
            "run_state": "running", "run_id": run_id
        }
    )


def stop_run(
    repos: BoardRepositories,
    action: RunAction,
    *,
    clock: Clock,
    events: EventService | None,
    new_id: Callable[[], str],
) -> tuple[Event | None, Event | None]:
    """Stop a run that has rounds ahead of it; the run's end and status events to publish once
    the write is committed."""
    actor, discussion_id, run_id = action.actor, action.discussion_id, action.run_id
    admit(repos, actor, discussion_id, action.reach)
    run = require_run(repos, discussion_id=discussion_id, run_id=run_id)
    if run.status not in ACTIVE_RUN_STATUSES:
        raise Conflict("Run is already finished", details={"status": run.status})
    now = iso_utc(clock())
    repos.runs.stop(run_id, now=now)
    repos.threads.set_run_state(discussion_id, "stopped", now=now)
    stopped_event = record_event(
        events,
        repos,
        discussion_id=discussion_id,
        type=RUN_FINISHED,
        payload={"run_id": run_id, "run_status": "stopped", "stop_reason": "human_stop"},
        actor=actor,
    )
    status_event = record_event(
        events, repos, discussion_id=discussion_id, type=STATUS_CHANGED, payload={
            "run_state": "stopped", "run_id": run_id
        }
    )
    log_run_activity(
        repos,
        actor,
        "discussion.run_stopped",
        discussion_id,
        {"run_id": run_id},
        now,
        new_id=new_id,
    )
    return stopped_event, status_event
