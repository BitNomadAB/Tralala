"""Run control for discussion rounds.

A run is the unit a human steers: it carries the requested rounds, the token and time budgets, the
pause/stop flags and the round history. The engine executes exactly one round at a time; this
service decides whether another round follows, so pause and stop take effect between steps.

A run's JSON lives in ``runs_views`` and the round and finish writes in ``runs_rounds``; this module
keeps the service, its executor and locks, and re-exports what callers import from it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from typing import ClassVar, Protocol

from ..core.context import ActorContext
from ..core.dates import utcnow
from ..core.errors import Conflict, Forbidden, NotFound, ValidationFailure
from ..core.identifiers import new_uuid
from ..core.logging import carry_request_id
from ..db.generated.board import DiscussionRunsRow, DiscussionThreadsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from .board_work import BoardReach
from .discussion_privacy import NOT_FOUND, effective, ensure_may_write, readable
from .events import RUN_FINISHED, RUN_STARTED, STATUS_CHANGED, Event, EventService
from .orchestrator import Failure, RoundOutcome
from .runs_rounds import (
    FinishedRound,
    classify,
    finish_run,
    log_run_activity,
    record_event,
    record_round,
    run_error,
    time_exhausted,
)
from .runs_views import (
    ACTIVE_RUN_STATUSES,
    RunEntry,
    RunSummary,
    recent_runs,
    require_run,
    serialize_run,
)

__all__ = [
    "ACCESS_ENDED",
    "ACTIVE_RUN_STATUSES",
    "CLOSED_THREAD_STATUSES",
    "WORKER_THREADS",
    "WRITE_SCOPE",
    "BoardChecks",
    "RoundEngine",
    "RunEntry",
    "RunService",
    "RunSettings",
    "RunSummary",
    "Standing",
    "ThreadWriteReach",
    "classify",
    "recent_runs",
    "serialize_run",
    "time_exhausted",
]

logger = logging.getLogger("tralala.runs")

# A thread in one of these starts no run and takes no review; ``closed`` is its opener's word.
CLOSED_THREAD_STATUSES = frozenset({"approved", "vetoed", "cancelled", "closed"})
WORKER_THREADS = 4
# The stop reason of a run that ended before a round because the one who set it going may no
# longer write in its thread; the run is ``stopped``.
ACCESS_ENDED = "access_ended"


class BoardChecks(Protocol):
    def require_row(self, board_id: str) -> object: ...

    def ensure_active(self, board_id: str) -> object: ...


class RunSettings(Protocol):
    @property
    def discussion_max_rounds(self) -> int: ...

    @property
    def discussion_token_budget(self) -> int: ...

    @property
    def discussion_time_budget_seconds(self) -> int: ...


class RoundEngine(Protocol):
    def run_round(
        self,
        board_id: str,
        discussion_id: str,
        *,
        run_id: str,
        round_number: int,
        token_budget: int | None,
    ) -> RoundOutcome: ...


# The boards as a route reads them for a write by the actor on the board, read from the registry
# (``DiscussionService.write_reach``): ``None`` when no route can narrow the actor there.
ThreadWriteReach = Callable[[ActorContext, str], BoardReach | None]

WRITE_SCOPE = "discussions:write"
"""The right every run action asks of its caller (``actor.require``), and a round with it."""

# Whether the actor would be let in again now and hold the scope, as the registry is now
# (``AuthService.still_stands``).
Standing = Callable[[ActorContext, str], bool]


class RunService:
    """Owns run records, the round loop, budgets and the duplicate guard."""

    RUN_STATES: ClassVar[dict[str, str]] = {"paused": "paused", "stopped": "stopped"}

    def __init__(
        self,
        settings: RunSettings,
        board_service: BoardChecks,
        engine: RoundEngine,
        store: BoardUnitOfWork,
        events: EventService | None = None,
        *,
        write_reach: ThreadWriteReach,
        standing: Standing,
        clock: Callable[[], str] = utcnow,
        new_id: Callable[[], str] = new_uuid,
    ) -> None:
        self.settings = settings
        self.board_service = board_service
        self.engine = engine
        self.store = store
        self.events = events
        # A round is a write in its thread: not in a private thread the actor may not read, and
        # not as a key outside a routed global thread's route. The rule itself is
        # ``discussion_privacy.ensure_may_write`` and runs here, inside the transaction that
        # writes the run (``_admit``); this is only the registry's half of what it reads.
        # Required, so no run service is built without it.
        self._write_reach = write_reach
        # A request is let in when it arrives; a run's later rounds come long after. Before each
        # of them the registry is asked whether the one behind the run would still be let in
        # (a key revoked, an account disabled, the right taken off the key). Required too.
        self._standing = standing
        self._clock = clock
        self._new_id = new_id
        self._executor: ThreadPoolExecutor | None = ThreadPoolExecutor(
            max_workers=WORKER_THREADS, thread_name_prefix="discussion-run"
        )
        self._lock = Lock()
        # The runs a worker has: one worker a run, so a resumed run never races the round it
        # just interrupted, and a resume of a run its worker still has asks for no second one.
        self._claimed: set[str] = set()
        self._claimed_guard = Lock()
        # Who stands behind the rounds of each run that is not over: the one who started it or,
        # after a pause, the one who resumed it. Kept here and not handed to the worker, because
        # a run resumed while its worker is still in a round goes on in that same worker.
        self._behind: dict[str, ActorContext] = {}
        self._behind_guard = Lock()

    def _admit(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        discussion_id: str,
        reach: BoardReach | None,
    ) -> DiscussionThreadsRow:
        """The thread, when the actor may write in it as it stands in ``repos``: a thread that
        does not exist and a private one the actor may not read are the same ``404``, and a key
        outside a routed global thread's route is ``403 routed_elsewhere``. Every run action calls
        it first inside the transaction that writes, so the thread, its route and its participants
        are the ones the write is made against and no change of them falls between the check and
        the write. ``reach`` was read from the registry just before, as for every other write in
        a thread."""
        thread = repos.threads.get(discussion_id)
        if thread is None:
            raise NotFound(NOT_FOUND)
        ensure_may_write(repos, actor, thread, reach)
        return thread

    def _stand_behind(self, run_id: str, actor: ActorContext) -> None:
        with self._behind_guard:
            self._behind[run_id] = actor

    def _forget(self, run_id: str) -> None:
        with self._behind_guard:
            self._behind.pop(run_id, None)

    def _who_stands_behind(self, run_id: str) -> ActorContext | None:
        with self._behind_guard:
            return self._behind.get(run_id)

    def _access_ended(self, board_id: str, discussion_id: str, run_id: str) -> str | None:
        """Why the one who stands behind the run may no longer write in its thread, or ``None``
        while they may; asked before each of its rounds, with everything a request for the same
        write is asked: whether the registry still lets them in with the right a round needs
        (``standing``), whether the board still takes writes (``board``), and the thread's own
        rule (``thread``). A run nobody stands behind gets no round (``nobody``). A thread or a
        board that is gone is not an access that ended: that raises, and the run fails as any
        broken round does."""
        actor = self._who_stands_behind(run_id)
        if actor is None:
            return "nobody"
        if not self._standing(actor, WRITE_SCOPE):
            return "standing"
        try:
            self.board_service.ensure_active(board_id)
        except Conflict:
            return "board"
        reach = self._write_reach(actor, board_id)
        with self.store.reader(board_id) as repos:
            thread = repos.threads.get(discussion_id)
            if thread is None:
                raise NotFound(NOT_FOUND)
            try:
                ensure_may_write(repos, actor, thread, reach)
            except (NotFound, Forbidden):
                return "thread"
        return None

    def shutdown(self) -> None:
        with self._lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def recover(self, board_id: str) -> int:
        """Fail runs interrupted by a process stop so their threads become usable again.

        An intermediate state is resolved explicitly at startup instead of leaving a thread that
        refuses new runs and review forever.
        """
        if not self.store.exists(board_id):
            return 0
        now = self._clock()
        with self.store.writer(board_id) as repos:
            failed = repos.runs.fail_interrupted(now=now)
            repos.threads.settle_run_states()
        return failed

    # --- serialization -------------------------------------------------------

    def list(
        self, board_id: str, discussion_id: str, *, reader: ActorContext, limit: int = 20
    ) -> list[RunEntry]:
        """The thread's runs, newest first; a private thread the reader may not read is ``404``,
        as a thread that does not exist (``discussion_privacy.readable``)."""
        self.board_service.require_row(board_id)
        with self.store.reader(board_id) as repos:
            readable(repos, reader, discussion_id)
            return recent_runs(repos, discussion_id, limit=limit)

    def get(
        self, board_id: str, discussion_id: str, run_id: str, *, reader: ActorContext
    ) -> RunEntry:
        """One run of the thread; a private thread the reader may not read is ``404``, as a
        thread that does not exist."""
        self.board_service.require_row(board_id)
        with self.store.reader(board_id) as repos:
            readable(repos, reader, discussion_id)
            return serialize_run(repos, require_run(repos, discussion_id, run_id))

    # --- helpers -------------------------------------------------------------

    def _read_run(self, board_id: str, run_id: str) -> DiscussionRunsRow:
        with self.store.reader(board_id) as repos:
            run = repos.runs.get(run_id)
        if run is None:
            raise NotFound("Discussion run not found")
        return run

    def _record(
        self,
        repos: BoardRepositories,
        discussion_id: str,
        type: str,
        payload: Mapping[str, object],
        actor: ActorContext | None = None,
    ) -> Event | None:
        return record_event(self.events, repos, discussion_id, type, payload, actor)

    def _publish(self, board_id: str, *events: Event | None) -> None:
        if self.events is None:
            return
        for event in events:
            if event is not None:
                self.events.publish(board_id, event)

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        action: str,
        discussion_id: str,
        changes: Mapping[str, object],
        now: str,
    ) -> None:
        log_run_activity(repos, actor, action, discussion_id, changes, now, new_id=self._new_id)

    # --- commands ------------------------------------------------------------

    def start(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        *,
        rounds: int | None = None,
        autonomous: bool = False,
        token_budget: int | None = None,
        time_budget_seconds: int | None = None,
        background: bool | None = None,
    ) -> RunSummary:
        """Start a run. A single interactive round runs inline; anything longer runs in the back."""
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        run_id = self._new_id()
        # Before the run can be seen: once it is committed, a pause and a resume may come at
        # once, and the resume must find who stands behind the run and that it has its worker
        # (this request, or the one it asks for below), so it asks for no second one.
        self._stand_behind(run_id, actor)
        self._claim(run_id)
        try:
            deferred = self._prepare(
                actor,
                board_id,
                discussion_id,
                self._write_reach(actor, board_id),
                run_id=run_id,
                rounds=rounds,
                autonomous=autonomous,
                token_budget=token_budget,
                time_budget_seconds=time_budget_seconds,
                background=background,
            )
        except BaseException:
            self._release(run_id)
            self._forget(run_id)
            raise
        if deferred:
            self._submit(board_id, discussion_id, run_id)
            return {**self._summary(board_id, discussion_id, run_id), "pending": True}
        return self._execute(board_id, discussion_id, run_id)

    def pause(
        self, actor: ActorContext, board_id: str, discussion_id: str, run_id: str
    ) -> RunSummary:
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        reach = self._write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            self._admit(repos, actor, discussion_id, reach)
            run = require_run(repos, discussion_id, run_id)
            if run.status != "running":
                raise Conflict("Only a running run can be paused", details={"status": run.status})
            now = self._clock()
            repos.runs.pause(run_id, "paused_by_user")
            repos.threads.set_run_state(discussion_id, "paused", now=now)
            paused_event = self._record(
                repos, discussion_id, STATUS_CHANGED, {"run_state": "paused", "run_id": run_id}
            )
        self._publish(board_id, paused_event)
        return {**self._summary(board_id, discussion_id, run_id), "pending": True}

    def resume(
        self, actor: ActorContext, board_id: str, discussion_id: str, run_id: str
    ) -> RunSummary:
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        reach = self._write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            self._admit(repos, actor, discussion_id, reach)
            run = require_run(repos, discussion_id, run_id)
            if run.status != "paused":
                raise Conflict("Only a paused run can be resumed", details={"status": run.status})
            now = self._clock()
            repos.runs.resume(run_id)
            repos.threads.set_run_state(discussion_id, "running", now=now)
            resumed_event = self._record(
                repos, discussion_id, STATUS_CHANGED, {"run_state": "running", "run_id": run_id}
            )
            # Before the commit, so a worker that reads the run as running again already checks
            # its next round against the one who resumed it.
            self._stand_behind(run_id, actor)
        self._publish(board_id, resumed_event)
        self._hand_over(board_id, discussion_id, run_id)
        return {**self._summary(board_id, discussion_id, run_id), "pending": True}

    def stop(
        self, actor: ActorContext, board_id: str, discussion_id: str, run_id: str
    ) -> RunSummary:
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        reach = self._write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            self._admit(repos, actor, discussion_id, reach)
            run = require_run(repos, discussion_id, run_id)
            if run.status not in ACTIVE_RUN_STATUSES:
                raise Conflict("Run is already finished", details={"status": run.status})
            now = self._clock()
            repos.runs.stop(run_id, now=now)
            repos.threads.set_run_state(discussion_id, "stopped", now=now)
            stopped_event = self._record(
                repos,
                discussion_id,
                RUN_FINISHED,
                {"run_id": run_id, "run_status": "stopped", "stop_reason": "human_stop"},
                actor,
            )
            status_event = self._record(
                repos, discussion_id, STATUS_CHANGED, {"run_state": "stopped", "run_id": run_id}
            )
            self._log(
                repos, actor, "discussion.run_stopped", discussion_id, {"run_id": run_id}, now
            )
        self._forget(run_id)
        self._publish(board_id, stopped_event, status_event)
        return self._summary(board_id, discussion_id, run_id)

    # --- preparation ---------------------------------------------------------

    def _prepare(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        reach: BoardReach | None,
        *,
        run_id: str,
        rounds: int | None,
        autonomous: bool,
        token_budget: int | None,
        time_budget_seconds: int | None,
        background: bool | None,
    ) -> bool:
        """Write the run ``run_id`` as running; whether its rounds are answered in the back."""
        now = self._clock()
        with self.store.writer(board_id) as repos:
            stored = self._admit(repos, actor, discussion_id, reach)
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
            requested = (
                rounds if rounds is not None else (thread.max_rounds if autonomous else 1)
            )
            limit = max(1, int(self.settings.discussion_max_rounds))
            requested = max(1, min(requested, limit))
            # A round cap bounds how many calls a question makes; the budgets bound how big each
            # call may be, which is what actually protects the bill. A configured value of 0 turns
            # the default off, while an explicit 0 from a caller still means "exhaust immediately".
            if token_budget is None and int(self.settings.discussion_token_budget) > 0:
                token_budget = int(self.settings.discussion_token_budget)
            if (
                time_budget_seconds is None
                and int(self.settings.discussion_time_budget_seconds) > 0
            ):
                time_budget_seconds = int(self.settings.discussion_time_budget_seconds)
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
            started_event = self._record(
                repos,
                discussion_id,
                RUN_STARTED,
                {
                    "run_id": run_id,
                    "rounds_requested": requested,
                    "autonomous": bool(autonomous),
                    "token_budget": token_budget,
                    "time_budget_seconds": time_budget_seconds,
                },
                actor,
            )
            self._log(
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
            )
        self._publish(board_id, started_event)
        return deferred

    # --- execution -----------------------------------------------------------

    def _claim(self, run_id: str) -> bool:
        """Take the run for one worker; False while another has it."""
        with self._claimed_guard:
            if run_id in self._claimed:
                return False
            self._claimed.add(run_id)
            return True

    def _release(self, run_id: str) -> None:
        with self._claimed_guard:
            self._claimed.discard(run_id)

    def _hand_over(self, board_id: str, discussion_id: str, run_id: str) -> None:
        """Give a resumed run to a worker, unless one has it: a run resumed while its worker is
        still in a round goes on in that worker (``_execute``), so pausing and resuming it any
        number of times never takes a second worker from the other runs."""
        if self._claim(run_id):
            self._submit(board_id, discussion_id, run_id)

    def _submit(self, board_id: str, discussion_id: str, run_id: str) -> None:
        """Ask for a worker for a run the caller claimed. When none can be asked for (the
        service is shutting down) the claim goes back and nobody stands behind the run any more:
        it gets no round in this process, and the next start fails it (``recover``)."""
        with self._lock:
            executor = self._executor
        if executor is None:
            self._release(run_id)
            self._forget(run_id)
            return
        try:
            executor.submit(carry_request_id(self._worker), board_id, discussion_id, run_id)
        except RuntimeError:
            self._release(run_id)
            self._forget(run_id)
            raise

    def _worker(self, board_id: str, discussion_id: str, run_id: str) -> None:
        try:
            self._execute(board_id, discussion_id, run_id)
        except Exception as exc:  # noqa: BLE001 - a crashed worker must never take the process down
            logger.error(
                "discussion_run_crashed",
                extra={"run_id": run_id, "error_type": type(exc).__name__},
            )
            self._fail(board_id, discussion_id, run_id, "worker_crashed")

    def _execute(self, board_id: str, discussion_id: str, run_id: str) -> RunSummary:
        """The run's rounds, by the worker that claimed the run (``_claim``). When the rounds
        stop, the worker lets the run go and then reads it once more: a resume that found the
        run still claimed asked for no worker, so a run that is running again by then is taken
        back and goes on here. The resume commits before it looks at the claim and the worker
        lets go before it reads, so one of the two always sees the other."""
        failures: list[Failure] = []
        while True:
            try:
                summary = self._run_loop(board_id, discussion_id, run_id, failures)
            finally:
                self._release(run_id)
            if self._read_run(board_id, run_id).status != "running" or not self._claim(run_id):
                return summary

    def _run_loop(
        self, board_id: str, discussion_id: str, run_id: str, failures: list[Failure]
    ) -> RunSummary:
        """Round after round until the run ends or is paused; the calls that failed on the way
        are added to ``failures``, which the answer carries. Each round is a write in the thread
        on the word of the one who stands behind the run (who started or, after a pause, resumed
        it), so before every round everything that admitted that action is asked again
        (``_access_ended``): a key that was revoked or lost the right, an account that was
        disabled, a board that stopped taking writes and a key that a new route leaves out get no
        further round, and the run stops with ``ACCESS_ENDED``. The participant rule of a private
        thread is asked the same way, though nothing removes a participant today. A route never
        narrows a person, so it never ends a run a person started or resumed. A round that is
        already being answered is not interrupted; the answers it brings stand."""
        try:
            while True:
                run = self._read_run(board_id, run_id)
                if run.status != "running":
                    break
                if run.rounds_completed >= run.rounds_requested:
                    self._finish(board_id, discussion_id, run_id, "completed", "rounds_completed")
                    break
                if time_exhausted(run):
                    self._finish(
                        board_id, discussion_id, run_id, "budget_exhausted", "time_budget"
                    )
                    break
                behind = self._who_stands_behind(run_id)
                cause = self._access_ended(board_id, discussion_id, run_id)
                if cause is not None and self._who_stands_behind(run_id) is not behind:
                    # Someone else resumed the run while the question was asked: it is asked
                    # again, of them, once the run is read again.
                    continue
                if cause is not None:
                    # The ending is written only while the one who was asked about still stands
                    # behind the run. A resume names who stands behind it inside its own write,
                    # so the two writes see each other: resumed by someone else since, the run
                    # is not ended for the first one, and the question is asked again of them.
                    if not self._finish(
                        board_id,
                        discussion_id,
                        run_id,
                        "stopped",
                        ACCESS_ENDED,
                        still=lambda behind=behind: self._who_stands_behind(run_id) is behind,
                    ):
                        continue
                    logger.info(
                        "discussion_run_access_ended",
                        extra={
                            "board_id": board_id,
                            "discussion_id": discussion_id,
                            "run_id": run_id,
                            "round": run.rounds_completed + 1,
                            "cause": cause,
                        },
                    )
                    break
                outcome = self.engine.run_round(
                    board_id,
                    discussion_id,
                    run_id=run_id,
                    round_number=run.rounds_completed + 1,
                    token_budget=run.token_budget,
                )
                failures.extend(outcome["failures"])
                status, reason = classify(run, outcome)
                self._record_round(board_id, discussion_id, run, outcome, status)
                if status != "completed" or reason == "consensus":
                    # A run that a participant's failure ended keeps each failed call's kind of
                    # failure, so the thread can say why that participant did not answer.
                    error = run_error(reason, outcome["failures"])
                    self._finish(board_id, discussion_id, run_id, status, reason, error=error)
                    if status == "paused":
                        # The pause is on the run already: that is how the round saw it. Read the
                        # run again: still paused, this worker is done; resumed while the round
                        # was being answered, it is running and its next round is answered here.
                        continue
                    break
        except Exception as exc:  # noqa: BLE001 - recorded on the run, surfaced to the caller
            # Exception text can carry SQL values from the board database; keep only the type.
            logger.error(
                "discussion_run_failed",
                extra={"run_id": run_id, "error_type": type(exc).__name__},
            )
            self._fail(board_id, discussion_id, run_id, f"round_failed:{type(exc).__name__}")
        summary = self._summary(board_id, discussion_id, run_id)
        if summary["run_status"] not in ACTIVE_RUN_STATUSES:
            self._forget(run_id)
        summary["failures"] = failures
        return summary

    def _record_round(
        self,
        board_id: str,
        discussion_id: str,
        run: DiscussionRunsRow,
        outcome: RoundOutcome,
        status: str,
    ) -> None:
        now = self._clock()
        with self.store.writer(board_id) as repos:
            published = record_round(
                repos,
                FinishedRound(discussion_id, run, outcome, status),
                now=now,
                new_id=self._new_id,
                events=self.events,
            )
        self._publish(board_id, *published)

    def _finish(
        self,
        board_id: str,
        discussion_id: str,
        run_id: str,
        status: str,
        reason: str | None,
        *,
        error: str | None = None,
        still: Callable[[], bool] | None = None,
    ) -> bool:
        """End the run, or note that it stays paused. ``still`` is asked inside the write, after
        every write that came before it: when it says no, nothing is written and the answer is
        False."""
        now = self._clock()
        with self.store.writer(board_id) as repos:
            if still is not None and not still():
                return False
            published = finish_run(
                repos,
                discussion_id,
                run_id,
                status,
                reason,
                now=now,
                new_id=self._new_id,
                events=self.events,
                run_states=self.RUN_STATES,
                error=error,
            )
        self._publish(board_id, *published)
        return True

    def _fail(self, board_id: str, discussion_id: str, run_id: str, error: str) -> None:
        """Fail a run that has rounds ahead of it. One that is over already (a person stopped
        it) is left as it is and nothing is told of it: the thread's state may be a newer run's."""
        now = self._clock()
        failed_event: Event | None = None
        with self.store.writer(board_id) as repos:
            run = repos.runs.get(run_id)
            if run is not None and run.status in ACTIVE_RUN_STATUSES:
                repos.runs.fail(run_id, error=error[:2000], now=now)
                repos.threads.set_run_state(discussion_id, "idle", now=now)
                failed_event = self._record(
                    repos,
                    discussion_id,
                    RUN_FINISHED,
                    {
                        "run_id": run_id,
                        "run_status": "failed",
                        "stop_reason": "error",
                        "error": error,
                    },
                )
        self._publish(board_id, failed_event)

    # --- summaries -----------------------------------------------------------

    def _summary(self, board_id: str, discussion_id: str, run_id: str) -> RunSummary:
        with self.store.reader(board_id) as repos:
            thread = repos.threads.get(discussion_id)
            run = require_run(repos, discussion_id, run_id)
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

