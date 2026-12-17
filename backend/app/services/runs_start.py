"""What starting a discussion run writes: the run as the request and the settings bound it, the
thread's run state, the start's event and its activity."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ..core.context import ActorContext
from ..core.errors import Conflict, ValidationFailure
from ..db.generated.board import DiscussionRunsRow
from ..repositories.board import BoardRepositories
from .board_work import BoardReach
from .discussion_privacy import effective
from .events import RUN_STARTED, Event, EventService
from .runs_access import admit
from .runs_rounds import log_run_activity, record_event

# A thread in one of these starts no run and takes no review; ``closed`` is its opener's word.
CLOSED_THREAD_STATUSES = frozenset({"approved", "vetoed", "cancelled", "closed"})


class RunSettings(Protocol):
    @property
    def discussion_max_rounds(self) -> int: ...

    @property
    def discussion_token_budget(self) -> int: ...

    @property
    def discussion_time_budget_seconds(self) -> int: ...


@dataclass(frozen=True, slots=True)
class RunRequest:
    """What a start asks for: the rounds, autonomy, the budgets and whether the rounds are
    answered in the back (``None``: as the rounds decide)."""

    rounds: int | None
    autonomous: bool
    token_budget: int | None
    time_budget_seconds: int | None
    background: bool | None


@dataclass(frozen=True, slots=True)
class StartedRun:
    """A run a start writes: who starts it in which thread, with the reach read from the registry
    just before, under which id, as asked and within the installation's settings."""

    actor: ActorContext
    discussion_id: str
    reach: BoardReach | None
    run_id: str
    request: RunRequest
    settings: RunSettings


def write_start(
    repos: BoardRepositories,
    started: StartedRun,
    *,
    now: str,
    events: EventService | None,
    new_id: Callable[[], str],
) -> tuple[bool, Event | None]:
    """Write the run as running; whether its rounds are answered in the back, and the start's
    event to publish once the write is committed."""
    actor, discussion_id, run_id = started.actor, started.discussion_id, started.run_id
    rounds, autonomous = started.request.rounds, started.request.autonomous
    token_budget = started.request.token_budget
    time_budget_seconds = started.request.time_budget_seconds
    background, settings = started.request.background, started.settings
    stored = admit(repos, actor, discussion_id, started.reach)
    # A private thread whose silence ran out is closed and starts no round.
    thread = effective(stored, now)
    if thread.status in CLOSED_THREAD_STATUSES:
        raise Conflict("Discussion is closed", details={"status": thread.status})
    if not repos.participants.count(discussion_id):
        raise ValidationFailure("Discussion has no AI participants")
    active = repos.runs.active(discussion_id)
    if active is not None:
        raise Conflict(
            "A run is already active",
            details={"run_id": active.id, "status": active.status},
        )
    requested = rounds if rounds is not None else (thread.max_rounds if autonomous else 1)
    limit = max(1, int(settings.discussion_max_rounds))
    requested = max(1, min(requested, limit))
    # A round cap bounds how many calls a question makes; the budgets bound how big each
    # call may be, which is what actually protects the bill. A configured value of 0 turns
    # the default off, while an explicit 0 from a caller still means "exhaust immediately".
    if token_budget is None and int(settings.discussion_token_budget) > 0:
        token_budget = int(settings.discussion_token_budget)
    if time_budget_seconds is None and int(settings.discussion_time_budget_seconds) > 0:
        time_budget_seconds = int(settings.discussion_time_budget_seconds)
    deferred = bool(autonomous or requested > 1) if background is None else background
    repos.runs.add(
        DiscussionRunsRow(
            id=run_id,
            discussion_id=discussion_id,
            status="running",
            autonomy=int(bool(autonomous)),
            rounds_requested=requested,
            rounds_completed=0,
            token_budget=token_budget,
            tokens_used=0,
            time_budget_seconds=time_budget_seconds,
            elapsed_ms=0,
            stop_reason=None,
            error=None,
            started_by_actor_id=actor.actor_id,
            started_by_type=actor.actor_type,
            started_by_name=actor.actor_name,
            created_at=now,
            started_at=now,
            finished_at=None,
        )
    )
    repos.threads.set_run_state(discussion_id, "running", now=now)
    started_event = record_event(
        events,
        repos,
        discussion_id=discussion_id,
        type=RUN_STARTED,
        payload={
            "run_id": run_id,
            "rounds_requested": requested,
            "autonomous": bool(autonomous),
            "token_budget": token_budget,
            "time_budget_seconds": time_budget_seconds,
        },
        actor=actor,
    )
    log_run_activity(
        repos,
        actor,
        "discussion.run_started",
        discussion_id,
        {
            "run_id": run_id,
            "rounds": requested,
            "autonomous": bool(autonomous),
            "token_budget": token_budget,
            "time_budget_seconds": time_budget_seconds,
        },
        now,
        new_id=new_id,
    )
    return deferred, started_event
