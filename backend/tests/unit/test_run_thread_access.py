"""A round is a write in its thread, and the run service holds that to the end, on the fakes.

Starting, pausing, resuming and stopping a run are checked inside the transaction that writes them,
so a route that is committed as that transaction opens still decides. Each round a run goes on to
is checked again against the one who stands behind it: who started it, or after a pause who resumed
it, also when the run was resumed while a round was still being answered. A key that a new route
leaves out gets no further round and the run stops, saying so; a route never narrows a person. The
participant rule of a private thread is asked in the same two places; nothing in the product removes
a participant today, so those tests take one away in the stored state. The composition root gives
the run service the discussion service's own reading of the boards.

The same question before each round also asks the registry whether the one behind the run would
still be let in (a key revoked, an account disabled, the right taken off the key) and whether the
board still takes writes. And a pause that a round brings back is not written a second time, so a
run resumed while that round was still being answered goes on.
"""

from __future__ import annotations

import ast
import inspect
import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden, NotFound
from app.db.generated.board import DiscussionRunsRow
from app.db.generated.registry import BoardsRow
from app.repositories.board import BoardRepositories, BoardUnitOfWork
from app.services import runs as runs_module
from app.services.board_work import BoardReach
from app.services.discussion_privacy import NOT_FOUND
from app.services.discussion_route_access import ROUTED_ELSEWHERE
from app.services.events import (
    CONSENSUS_PROPOSED,
    RUN_FINISHED,
    STATUS_CHANGED,
    Event,
    EventService,
)
from app.services.orchestrator_round import RoundOutcome
from app.services.runs import ACCESS_ENDED, WRITE_SCOPE, RunService, Standing, ThreadWriteReach
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import BoardState, FakeBoardChecks
from tests.unit.fakes.registry import actor_row, board_row
from tests.unit.test_discussion_route_access import (
    BILLING_KEY,
    PERSON,
    SHOP_KEY,
    route_to_shop,
)
from tests.unit.test_discussion_services import run_row
from tests.unit.test_global_roles import (
    BILLING,
    GLOBAL,
    NOW,
    OPENER,
    PROJECT,
    RunSettings,
    World,
    ask,
    without_a_round,
    world,
)
from tests.unit.test_private_threads import CODEX, Private, open_private, private_world


def nothing(round_number: int) -> None:
    del round_number


@dataclass
class Rounds:
    """A round engine in which every participant says something new, so only the run service ends
    the run. ``during`` runs while a round is being answered."""

    during: Callable[[int], None] = nothing
    asked: list[int] = field(default_factory=list[int])
    # The rounds in which a participant found the run paused, so the round stopped there.
    saw_a_pause: frozenset[int] = frozenset()
    # The rounds in which every participant agreed, which ends the run.
    agreed: frozenset[int] = frozenset()
    # The rounds that broke.
    broken: frozenset[int] = frozenset()

    def run_round(
        self,
        board_id: str,
        discussion_id: str,
        *,
        run_id: str,
        round_number: int,
        token_budget: int | None,
    ) -> RoundOutcome:
        del board_id, discussion_id, run_id, token_budget
        self.asked.append(round_number)
        self.during(round_number)
        if round_number in self.broken:
            raise RuntimeError("the round broke")
        return {
            "round_number": round_number,
            "answers": 1,
            "repeats": 0,
            "failures": [],
            "tokens": 0,
            "elapsed_ms": 0,
            "interrupted": "paused" if round_number in self.saw_a_pause else None,
            "budget_hit": False,
            "time_hit": False,
            "unanimous": round_number in self.agreed,
            "participants": 2,
            "latest_positions": [],
            "card_id": None,
        }


@dataclass
class RunIds:
    """The ids of the rows a run writes, none of which the scene already holds."""

    issued: int = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"run-row-{self.issued}"


class InlineRuns(RunService):
    """Runs a background run's rounds at once, in the caller's thread, as a worker would later,
    and counts the workers that were asked for. Each hook runs once and stands for what another
    request does in that moment: ``started`` just after a new run is committed, ``leaving`` just
    before a worker lets its run go, ``left`` just after."""

    submitted: int = 0
    started: Callable[[], None] | None = None
    leaving: Callable[[], None] | None = None
    left: Callable[[], None] | None = None

    @property
    def claimed(self) -> set[str]:
        """The runs a worker has now."""
        return set(self._claimed)

    @property
    def behind(self) -> set[str]:
        """The runs somebody stands behind now."""
        return set(self._behind)

    def _submit(self, board_id: str, *, discussion_id: str, run_id: str) -> None:
        self.submitted += 1
        self._worker(board_id, discussion_id=discussion_id, run_id=run_id)

    def _publish(self, board_id: str, *events: Event | None) -> None:
        super()._publish(board_id, *events)
        started, self.started = self.started, None
        if started is not None:
            started()

    def _release(self, run_id: str) -> None:
        leaving, self.leaving = self.leaving, None
        if leaving is not None:
            leaving()
        super()._release(run_id)
        left, self.left = self.left, None
        if left is not None:
            left()


class Unserved(RunService):
    """A run service after its shutdown: no worker can be asked for."""

    @property
    def claimed(self) -> set[str]:
        return set(self._claimed)

    @property
    def behind(self) -> set[str]:
        return set(self._behind)

    def close_the_pool(self) -> None:
        """The workers are told to stop while the service still holds them: asking for a worker
        is refused from now on."""
        executor = self._executor
        assert executor is not None
        executor.shutdown()


@dataclass
class WatchedWrites:
    """The board store, in which ``before`` runs each time a write opens: what another request
    committed just before that write began."""

    inner: BoardUnitOfWork
    before: Callable[[], None]

    def exists(self, board_id: str) -> bool:
        return self.inner.exists(board_id)

    def reader(self, board_id: str) -> AbstractContextManager[BoardRepositories]:
        return self.inner.reader(board_id)

    def writer(self, board_id: str) -> AbstractContextManager[BoardRepositories]:
        self.before()
        return self.inner.writer(board_id)


@dataclass
class ChangedAsTheWriterOpens:
    """The board store, in which ``change`` is committed just as the first writer opens: after
    everything a caller read before its write, and before the write reads anything."""

    inner: BoardUnitOfWork
    change: Callable[[], None]
    changed: bool = False

    def exists(self, board_id: str) -> bool:
        return self.inner.exists(board_id)

    def reader(self, board_id: str) -> AbstractContextManager[BoardRepositories]:
        return self.inner.reader(board_id)

    def writer(self, board_id: str) -> AbstractContextManager[BoardRepositories]:
        if not self.changed:
            self.changed = True
            self.change()
        return self.inner.writer(board_id)


def stands(actor: ActorContext, scope: str) -> bool:
    """Everyone still stands: the registry withdrew nothing."""
    del actor, scope
    return True


@dataclass
class Boards:
    """The registry side of the boards; ``archived`` is filled when one stops taking writes and
    ``gone`` when one is deleted."""

    archived: set[str] = field(default_factory=set[str])
    gone: set[str] = field(default_factory=set[str])

    def require_row(self, board_id: str) -> BoardsRow:
        return board_row(board_id)

    def ensure_active(self, board_id: str) -> BoardsRow:
        if board_id in self.gone:
            raise NotFound("Board not found")
        if board_id in self.archived:
            raise Conflict("Board is archived", code="board_archived")
        return board_row(board_id)


def run_service(
    store: BoardUnitOfWork,
    engine: Rounds,
    write_reach: ThreadWriteReach,
    *,
    standing: Standing = stands,
    boards: Boards | FakeBoardChecks | None = None,
) -> InlineRuns:
    runs = InlineRuns(
        RunSettings(),
        boards or FakeBoardChecks(),
        engine,
        store,
        write_reach=write_reach,
        standing=standing,
        clock=clock_at(NOW),
        new_id=RunIds(),
    )
    runs.shutdown()
    return runs


def routed_scene(settings: Settings) -> tuple[World, str]:
    """A global thread the opening key asked, with the organisation's roles as its participants,
    no round started and no route; Shop's key works with Shop and Billing's key with Billing."""
    w = world(settings)
    for key in (SHOP_KEY, BILLING_KEY, OPENER):
        w.registry.actors[key.actor_id] = actor_row(key.actor_id, type_="agent")
    assert w.work.record(actor_id=SHOP_KEY.actor_id, board_id=PROJECT)
    assert w.work.record(actor_id=BILLING_KEY.actor_id, board_id=BILLING)
    without_a_round(w)
    return w, str(ask(w)["id"])


def private_thread(settings: Settings) -> tuple[Private, str]:
    """A private thread between the asking key, Codex, Ada and a local agent, no round started."""
    w = private_world(settings)
    return w, str(open_private(w)["id"])


def state_of(w: World) -> BoardState:
    return w.boards[GLOBAL].state


def stored_run(
    thread_id: str, *, status: str, by: ActorContext = PERSON, requested: int = 3
) -> DiscussionRunsRow:
    return run_row("run-1", status=status, requested=requested).__replace__(
        discussion_id=thread_id,
        started_by_actor_id=by.actor_id,
        started_by_type=by.actor_type,
        started_by_name=by.actor_name,
    )


def leave(state: BoardState, thread_id: str, actor_id: str) -> None:
    """The actor no longer takes part in the thread."""
    state.participants[:] = [
        row
        for row in state.participants
        if (row.discussion_id, row.participant_id) != (thread_id, actor_id)
    ]


# --- how the run service is put together ----------------------------------------------------------


@pytest.mark.parametrize("required", ["write_reach", "standing"])
def test_no_run_service_is_built_without_what_a_round_is_checked_against(required: str) -> None:
    parameter = inspect.signature(RunService).parameters[required]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty


def test_the_server_asks_the_registry_whether_the_one_behind_a_run_still_stands() -> None:
    root = Path(inspect.getfile(runs_module)).with_name("__init__.py")
    tree = ast.parse(root.read_text(encoding="utf-8"))
    assert _built_with(tree, "RunService")["standing"] == "self.auth.still_stands"


def _built_with(tree: ast.Module, service: str) -> dict[str | None, str]:
    built = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == service
    ]
    assert len(built) == 1, service
    return {keyword.arg: ast.unparse(keyword.value) for keyword in built[0].keywords}


def test_the_server_gives_the_run_service_the_discussion_service_s_own_reading() -> None:
    """The run service and the discussion service are given one ``WriteReach``, so a round is
    checked against the boards as the discussion service reads them for every other write."""
    root = Path(inspect.getfile(runs_module)).with_name("__init__.py")
    tree = ast.parse(root.read_text(encoding="utf-8"))
    assert _built_with(tree, "RunService")["write_reach"] == "self.thread_reach"
    assert _built_with(tree, "DiscussionService")["reach"] == "self.thread_reach"
    assert _built_with(tree, "WriteReach") == {}


def test_the_reading_a_write_is_checked_against_narrows_only_a_key_on_the_global_board(
    settings: Settings,
) -> None:
    w, _ = routed_scene(settings)
    assert w.discussions.write_reach(PERSON, GLOBAL) is None
    assert w.discussions.write_reach(SHOP_KEY, PROJECT) is None
    reach = w.discussions.write_reach(SHOP_KEY, GLOBAL)
    assert reach is not None
    assert (reach.global_id, reach.worked) == (GLOBAL, frozenset({PROJECT}))
    assert set(reach.live) == {PROJECT, BILLING}


# --- the check and the write are one step ---------------------------------------------------------


@pytest.mark.parametrize(
    ("action", "status"),
    [("start", None), ("pause", "running"), ("resume", "paused"), ("stop", "running")],
)
def test_a_route_committed_as_the_write_opens_still_refuses_the_run_action(
    settings: Settings, action: str, status: str | None
) -> None:
    w, thread_id = routed_scene(settings)
    state = state_of(w)
    if status is not None:
        state.runs["run-1"] = stored_run(thread_id, status=status)
    before = dict(state.runs)
    run_state = state.discussions[thread_id].run_state
    engine = Rounds()
    store = ChangedAsTheWriterOpens(w.runs.store, lambda: route_to_shop(w, thread_id))
    runs = run_service(store, engine, w.discussions.write_reach)

    with pytest.raises(Forbidden) as refused:
        if action == "start":
            runs.start(BILLING_KEY, GLOBAL, discussion_id=thread_id, rounds=1, background=False)
        elif action == "pause":
            runs.pause(BILLING_KEY, GLOBAL, discussion_id=thread_id, run_id="run-1")
        elif action == "resume":
            runs.resume(BILLING_KEY, GLOBAL, discussion_id=thread_id, run_id="run-1")
        else:
            runs.stop(BILLING_KEY, GLOBAL, discussion_id=thread_id, run_id="run-1")

    assert store.changed
    assert refused.value.code == ROUTED_ELSEWHERE
    assert dict(state.runs) == before
    assert state.discussions[thread_id].run_state == run_state
    assert engine.asked == []


def test_a_key_that_takes_no_part_as_the_write_opens_is_answered_as_for_no_thread(
    settings: Settings,
) -> None:
    w, thread_id = private_thread(settings)
    state = w.global_state()
    engine = Rounds()
    store = ChangedAsTheWriterOpens(w.boards, lambda: leave(state, thread_id, CODEX.actor_id))
    runs = run_service(store, engine, w.discussions.write_reach)
    with pytest.raises(NotFound) as refused:
        runs.start(CODEX, GLOBAL, discussion_id=thread_id, rounds=1, background=False)
    assert refused.value.message == NOT_FOUND
    assert state.runs == {}
    assert engine.asked == []


# --- between the rounds ---------------------------------------------------------------------------


def test_a_key_that_a_new_route_leaves_out_gets_no_further_round(settings: Settings) -> None:
    w, thread_id = routed_scene(settings)
    engine = Rounds(during=lambda number: route_to_shop(w, thread_id) if number == 1 else None)
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)

    summary = runs.start(BILLING_KEY, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1]
    assert (summary["run_status"], summary["stop_reason"]) == ("stopped", ACCESS_ENDED)
    assert summary["rounds_completed"] == 1
    (run,) = state_of(w).runs.values()
    assert (run.status, run.stop_reason, run.finished_at) == ("stopped", ACCESS_ENDED, NOW)
    assert state_of(w).discussions[thread_id].run_state == "stopped"
    # The thread takes a new run from someone who may write in it.
    again = runs.start(SHOP_KEY, GLOBAL, discussion_id=thread_id, rounds=1, background=False)
    assert again["run_status"] == "completed"


def test_a_run_a_key_inside_the_route_or_a_person_started_goes_on(settings: Settings) -> None:
    for starter in (SHOP_KEY, OPENER, PERSON):
        w, thread_id = routed_scene(settings)
        engine = Rounds(during=lambda number: route_to_shop(w, thread_id) if number == 1 else None)  # noqa: B023 - called inside this pass of the loop
        runs = run_service(w.runs.store, engine, w.discussions.write_reach)
        summary = runs.start(starter, GLOBAL, discussion_id=thread_id, rounds=3, background=True)
        assert engine.asked == [1, 2, 3], starter.actor_name
        assert (summary["run_status"], summary["stop_reason"]) == ("completed", "rounds_completed")


def test_a_resumed_run_goes_on_the_word_of_the_one_who_resumed_it(settings: Settings) -> None:
    # A person started it; the key that resumes it is routed out during the next round.
    w, thread_id = routed_scene(settings)
    state_of(w).runs["run-1"] = stored_run(thread_id, status="paused", by=PERSON)
    engine = Rounds(during=lambda number: route_to_shop(w, thread_id) if number == 1 else None)
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)
    runs.resume(BILLING_KEY, GLOBAL, discussion_id=thread_id, run_id="run-1")
    assert engine.asked == [1]
    run = state_of(w).runs["run-1"]
    assert (run.status, run.stop_reason) == ("stopped", ACCESS_ENDED)
    assert run.started_by_actor_id == PERSON.actor_id

    # A key started it and is routed out; the person who resumes it stands behind the rest.
    w, thread_id = routed_scene(settings)
    state_of(w).runs["run-1"] = stored_run(thread_id, status="paused", by=BILLING_KEY)
    route_to_shop(w, thread_id)
    engine = Rounds()
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)
    runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id="run-1")
    assert engine.asked == [1, 2, 3]
    run = state_of(w).runs["run-1"]
    assert (run.status, run.stop_reason) == ("completed", "rounds_completed")


def test_a_run_resumed_during_a_round_goes_on_the_word_of_the_one_who_resumed_it(
    settings: Settings,
) -> None:
    """The worker that is in a round when the run is paused and resumed goes on with the next
    rounds itself; it asks about the one who resumed the run, not the one it was started for."""

    def paused_and_resumed_by(resumer: ActorContext, starter: ActorContext) -> tuple[Rounds, str]:
        w, thread_id = routed_scene(settings)
        engine = Rounds()
        runs = run_service(w.runs.store, engine, w.discussions.write_reach)

        def during(number: int) -> None:
            if number != 1:
                return
            (run,) = state_of(w).runs.values()
            runs.pause(resumer, GLOBAL, discussion_id=thread_id, run_id=run.id)
            runs.resume(resumer, GLOBAL, discussion_id=thread_id, run_id=run.id)
            route_to_shop(w, thread_id)

        engine.during = during
        runs.start(starter, GLOBAL, discussion_id=thread_id, rounds=3, background=False)
        (run,) = state_of(w).runs.values()
        return engine, f"{run.status}/{run.stop_reason}"

    engine, ended = paused_and_resumed_by(BILLING_KEY, starter=PERSON)
    assert (engine.asked, ended) == ([1], f"stopped/{ACCESS_ENDED}")
    engine, ended = paused_and_resumed_by(PERSON, starter=BILLING_KEY)
    assert (engine.asked, ended) == ([1, 2, 3], "completed/rounds_completed")


def test_a_thread_that_is_gone_fails_the_run_and_is_not_an_access_that_ended(
    settings: Settings,
) -> None:
    w, thread_id = routed_scene(settings)
    state = state_of(w)
    asked: list[str] = []

    def reach(actor: ActorContext, board_id: str) -> BoardReach | None:
        # The start, the check before the first round, the check before the second.
        asked.append(actor.actor_id)
        if len(asked) == 3:
            del state.discussions[thread_id]
        return w.discussions.write_reach(actor, board_id)

    engine = Rounds()
    runs = run_service(w.runs.store, engine, reach)
    runs.start(BILLING_KEY, GLOBAL, discussion_id=thread_id, rounds=2, background=False)
    assert engine.asked == [1]
    (run,) = state.runs.values()
    assert (run.status, run.stop_reason, run.error) == ("failed", "error", "round_failed:NotFound")


def test_a_key_that_no_longer_takes_part_in_a_private_thread_gets_no_further_round(
    settings: Settings,
) -> None:
    w, thread_id = private_thread(settings)
    state = w.global_state()
    engine = Rounds(
        during=lambda number: leave(state, thread_id, CODEX.actor_id) if number == 1 else None
    )
    runs = run_service(w.boards, engine, w.discussions.write_reach)

    summary = runs.start(CODEX, GLOBAL, discussion_id=thread_id, rounds=2, background=False)

    assert engine.asked == [1]
    assert (summary["run_status"], summary["stop_reason"]) == ("stopped", ACCESS_ENDED)
    (run,) = state.runs.values()
    assert (run.status, run.rounds_completed) == ("stopped", 1)


# --- the registry and the board, between the rounds -----------------------------------------------


@pytest.mark.parametrize("starter", [BILLING_KEY, SHOP_KEY, PERSON])
def test_one_the_registry_no_longer_lets_in_gets_no_further_round(
    settings: Settings, starter: ActorContext
) -> None:
    """A key revoked, an account disabled or the right taken off a key during round 1: the
    registry is asked before round 2, with the right a round needs, and the run stops saying so."""
    w, thread_id = routed_scene(settings)
    withdrawn: set[str] = set()
    asked: list[tuple[str, str]] = []

    def standing(actor: ActorContext, scope: str) -> bool:
        asked.append((actor.actor_id, scope))
        return actor.actor_id not in withdrawn

    engine = Rounds(during=lambda number: withdrawn.add(starter.actor_id) if number == 1 else None)
    runs = run_service(w.runs.store, engine, w.discussions.write_reach, standing=standing)

    summary = runs.start(starter, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1]
    assert (summary["run_status"], summary["stop_reason"]) == ("stopped", ACCESS_ENDED)
    assert asked == [(starter.actor_id, WRITE_SCOPE)] * 2
    assert WRITE_SCOPE == "discussions:write"
    assert state_of(w).discussions[thread_id].run_state == "stopped"


def test_a_resumed_run_asks_the_registry_about_the_one_who_resumed_it(settings: Settings) -> None:
    w, thread_id = routed_scene(settings)
    state_of(w).runs["run-1"] = stored_run(thread_id, status="paused", by=BILLING_KEY)
    engine = Rounds()
    asked: list[str] = []

    def standing(actor: ActorContext, _scope: str) -> bool:
        asked.append(actor.actor_id)
        return actor.actor_id != BILLING_KEY.actor_id

    runs = run_service(w.runs.store, engine, w.discussions.write_reach, standing=standing)
    runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id="run-1")
    assert engine.asked == [1, 2, 3]
    assert asked == [PERSON.actor_id] * 3


def test_a_board_that_stops_taking_writes_gets_no_further_round(settings: Settings) -> None:
    w, thread_id = routed_scene(settings)
    boards = Boards()
    engine = Rounds(during=lambda number: boards.archived.add(GLOBAL) if number == 1 else None)
    runs = run_service(w.runs.store, engine, w.discussions.write_reach, boards=boards)

    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1]
    assert (summary["run_status"], summary["stop_reason"]) == ("stopped", ACCESS_ENDED)
    assert summary["rounds_completed"] == 1


def test_a_board_that_is_gone_fails_the_run_and_is_not_an_access_that_ended(
    settings: Settings,
) -> None:
    w, thread_id = routed_scene(settings)
    boards = Boards()
    engine = Rounds(during=lambda number: boards.gone.add(GLOBAL) if number == 1 else None)
    runs = run_service(w.runs.store, engine, w.discussions.write_reach, boards=boards)

    runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1]
    (run,) = state_of(w).runs.values()
    assert (run.status, run.stop_reason, run.error) == ("failed", "error", "round_failed:NotFound")


# --- a pause that a round brings back -------------------------------------------------------------


def test_a_run_paused_and_resumed_while_a_round_is_answered_goes_on(settings: Settings) -> None:
    """A participant of round 1 finds the run paused, so the round stops there and comes back
    saying so. By then the run was resumed. The pause is not written again over the resume: the
    worker reads the run as running and answers the rounds that are left. The resume found the
    run with its worker, so it asked for no other one, however often it was paused and resumed."""
    w, thread_id = routed_scene(settings)
    engine = Rounds(saw_a_pause=frozenset({1}))
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)

    def during(number: int) -> None:
        if number != 1:
            return
        (run,) = state_of(w).runs.values()
        for _ in range(3):
            runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
            runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

    engine.during = during
    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1, 2, 3]
    assert (summary["run_status"], summary["stop_reason"]) == ("completed", "rounds_completed")
    assert state_of(w).discussions[thread_id].run_state == "idle"
    assert runs.submitted == 0


def test_a_run_resumed_just_as_its_worker_leaves_goes_on_in_that_worker(
    settings: Settings,
) -> None:
    """The worker read the run as paused and is on its way out, still holding the run, when the
    resume comes: the resume asks for no worker, since one has the run. The worker lets go, reads
    the run once more, finds it running and takes it back, so somebody answers what is left."""
    w, thread_id = routed_scene(settings)
    engine = Rounds(saw_a_pause=frozenset({1}))
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)

    def during(number: int) -> None:
        if number != 1:
            return
        (run,) = state_of(w).runs.values()
        runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

        def resume() -> None:
            runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

        runs.leaving = resume

    engine.during = during
    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1, 2, 3]
    assert (summary["run_status"], summary["stop_reason"]) == ("completed", "rounds_completed")
    assert runs.submitted == 0


def test_a_run_paused_while_a_round_is_answered_stays_paused(settings: Settings) -> None:
    w, thread_id = routed_scene(settings)
    engine = Rounds(saw_a_pause=frozenset({1}))
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)

    def during(number: int) -> None:
        if number == 1:
            (run,) = state_of(w).runs.values()
            runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

    engine.during = during
    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1]
    assert (summary["run_status"], summary["stop_reason"]) == ("paused", "paused_by_user")
    assert state_of(w).discussions[thread_id].run_state == "paused"
    # Resumed later, when no worker has it, it gets one worker, which answers what is left.
    assert runs.submitted == 0
    runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=str(summary["run_id"]))
    assert (engine.asked, runs.submitted) == ([1, 2, 3], 1)


def test_a_run_resumed_just_after_its_worker_left_gets_one_worker_and_the_first_is_done(
    settings: Settings,
) -> None:
    """The worker read the run as paused and has let it go when the resume comes: nobody has the
    run, so the resume asks for a worker, which answers what is left. The first worker reads the
    run once more, finds nothing running that is free, and is done."""
    w, thread_id = routed_scene(settings)
    engine = Rounds(saw_a_pause=frozenset({1}))
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)

    def during(number: int) -> None:
        if number != 1:
            return
        (run,) = state_of(w).runs.values()
        runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

        def resume() -> None:
            runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

        runs.left = resume

    engine.during = during
    runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert (engine.asked, runs.submitted) == ([1, 2, 3], 1)
    (run,) = state_of(w).runs.values()
    assert (run.status, run.stop_reason) == ("completed", "rounds_completed")
    assert runs.claimed == set()


@pytest.mark.parametrize("background", [False, True])
def test_a_run_paused_and_resumed_as_it_starts_has_one_worker(
    settings: Settings, background: bool
) -> None:
    """The run is committed and can be seen, and before the request that started it goes on, it
    is paused and resumed. The run had its worker before it could be seen, so the resume asks for
    none; the rounds are answered once, on the word of the one who resumed it."""
    w, thread_id = routed_scene(settings)
    asked: list[str] = []

    def standing(actor: ActorContext, _scope: str) -> bool:
        asked.append(actor.actor_id)
        return True

    engine = Rounds()
    runs = run_service(w.runs.store, engine, w.discussions.write_reach, standing=standing)

    def started() -> None:
        (run,) = state_of(w).runs.values()
        runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
        runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

    runs.started = started
    runs.start(BILLING_KEY, GLOBAL, discussion_id=thread_id, rounds=3, background=background)

    # In the back the start itself asks for the one worker; answered at once, nobody is asked.
    assert (engine.asked, runs.submitted) == ([1, 2, 3], 1 if background else 0)
    assert asked == [PERSON.actor_id] * 3
    assert runs.claimed == set()


def test_a_run_that_cannot_start_leaves_no_claim_and_nobody_behind_it(
    settings: Settings,
) -> None:
    w, thread_id = routed_scene(settings)
    state_of(w).runs["run-1"] = stored_run(thread_id, status="running")
    runs = run_service(w.runs.store, Rounds(), w.discussions.write_reach)

    with pytest.raises(Conflict):
        runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=1, background=False)

    assert (runs.claimed, runs.behind) == (set(), set())
    assert set(state_of(w).runs) == {"run-1"}


def test_a_round_that_breaks_fails_the_run_and_lets_it_go(settings: Settings) -> None:
    w, thread_id = routed_scene(settings)
    engine = Rounds(broken=frozenset({2}))
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)

    runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    (run,) = state_of(w).runs.values()
    assert (run.status, run.error) == ("failed", "round_failed:RuntimeError")
    assert (engine.asked, runs.claimed, runs.behind) == ([1, 2], set(), set())


def test_a_run_no_worker_can_be_asked_for_is_let_go(settings: Settings) -> None:
    """After the shutdown there is no worker to ask: the claim the start took goes back, so the
    run is not held by a worker that will never come, and nobody stands behind a run that gets
    no round."""
    w, thread_id = routed_scene(settings)
    runs = Unserved(
        RunSettings(),
        FakeBoardChecks(),
        Rounds(),
        w.runs.store,
        write_reach=w.discussions.write_reach,
        standing=stands,
        clock=clock_at(NOW),
        new_id=RunIds(),
    )
    runs.shutdown()

    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=True)

    assert summary["run_status"] == "running"
    assert (runs.claimed, runs.behind) == (set(), set())


def test_a_resumed_run_whose_worker_is_refused_is_let_go(settings: Settings) -> None:
    """The workers were told to stop just as a paused run is resumed: the resume is committed,
    asking for a worker is refused, and the run is left with no claim and nobody behind it."""
    w, thread_id = routed_scene(settings)
    state_of(w).runs["run-1"] = stored_run(thread_id, status="paused")
    runs = Unserved(
        RunSettings(),
        FakeBoardChecks(),
        Rounds(),
        w.runs.store,
        write_reach=w.discussions.write_reach,
        standing=stands,
        clock=clock_at(NOW),
        new_id=RunIds(),
    )
    runs.close_the_pool()

    with pytest.raises(RuntimeError):
        runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id="run-1")

    assert state_of(w).runs["run-1"].status == "running"
    assert (runs.claimed, runs.behind) == (set(), set())
    runs.shutdown()


# --- an ending that a pause came too late for -----------------------------------------------------


def test_an_agreement_ends_the_run_also_when_it_was_paused_while_the_round_was_answered(
    settings: Settings,
) -> None:
    """The pause came after the round's last look at the run, so the round was answered to its
    end and every participant agreed. The run is over: it does not stay paused, and a resume
    cannot give it another round."""
    w, thread_id = routed_scene(settings)
    engine = Rounds(agreed=frozenset({1}))
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)

    def during(number: int) -> None:
        del number
        (run,) = state_of(w).runs.values()
        runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

    engine.during = during
    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1]
    assert (summary["run_status"], summary["stop_reason"]) == ("completed", "consensus")
    assert state_of(w).discussions[thread_id].run_state == "idle"
    with pytest.raises(Conflict):
        runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=str(summary["run_id"]))
    assert engine.asked == [1]


def test_a_run_a_person_stopped_is_not_ended_again_by_its_round(settings: Settings) -> None:
    w, thread_id = routed_scene(settings)
    engine = Rounds(agreed=frozenset({1}))
    runs = run_service(w.runs.store, engine, w.discussions.write_reach)

    def during(number: int) -> None:
        del number
        (run,) = state_of(w).runs.values()
        runs.stop(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

    engine.during = during
    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert (summary["run_status"], summary["stop_reason"]) == ("stopped", "human_stop")


# --- a round that arrives after its run is over ---------------------------------------------------


def keeping_history(runs: InlineRuns, w: World) -> InlineRuns:
    """The run service, recording the thread's events as the application does."""
    runs.events = EventService(FakeBoardChecks(), w.runs.store, clock=clock_at(NOW))
    return runs


def told_of_the_round(w: World, run_id: str) -> list[str]:
    """What the thread's history tells of the run's rounds beyond the round itself: a new status
    of the thread, and an agreement proposed."""
    told: list[str] = []
    for row in state_of(w).discussion_events:
        payload = json.loads(row.payload_json)
        if payload.get("run_id") != run_id:
            continue
        of_a_round = row.type == STATUS_CHANGED and "round_number" in payload
        if row.type == CONSENSUS_PROPOSED or of_a_round:
            told.append(row.type)
    return told


def told_finished(w: World, run_id: str) -> list[str]:
    """The endings the thread's history tells of the run, in order."""
    told: list[str] = []
    for row in state_of(w).discussion_events:
        payload = json.loads(row.payload_json)
        if row.type == RUN_FINISHED and payload["run_id"] == run_id:
            told.append(str(payload["run_status"]))
    return told


def test_a_round_that_arrives_after_a_stop_leaves_the_thread_as_it_is_by_then(
    settings: Settings,
) -> None:
    """A person stops the run while its round waits for an answer, which frees the thread, and
    the thread is closed. The answer arrives, and every participant agrees: the round is kept,
    the thread stays closed, no agreement is proposed and the run's ending is told once."""
    w, thread_id = routed_scene(settings)
    engine = Rounds(agreed=frozenset({1}))
    runs = keeping_history(
        run_service(w.runs.store, engine, w.discussions.write_reach), w
    )
    assert state_of(w).outcomes == []

    def during(number: int) -> None:
        del number
        state = state_of(w)
        (run,) = state.runs.values()
        runs.stop(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
        state.discussions[thread_id] = state.discussions[thread_id].__replace__(status="closed")

    engine.during = during
    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    state = state_of(w)
    thread = state.discussions[thread_id]
    (run,) = state.runs.values()
    assert (thread.status, thread.run_state) == ("closed", "stopped")
    assert (thread.round_count, run.rounds_completed) == (1, 1)
    assert state.outcomes == []
    assert told_finished(w, str(summary["run_id"])) == ["stopped"]
    assert told_of_the_round(w, str(summary["run_id"])) == []


def test_a_round_of_a_run_that_goes_on_tells_the_threads_status_and_the_agreement(
    settings: Settings,
) -> None:
    """The same round with nothing in its way: the history tells both."""
    w, thread_id = routed_scene(settings)
    runs = keeping_history(
        run_service(w.runs.store, Rounds(agreed=frozenset({1})), w.discussions.write_reach), w
    )

    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert told_of_the_round(w, str(summary["run_id"])) == [STATUS_CHANGED, CONSENSUS_PROPOSED]


def test_a_stopped_runs_late_ending_does_not_touch_the_run_that_came_after_it(
    settings: Settings,
) -> None:
    """The run is stopped while its round waits, and a new run is started and ends in agreement.
    Then the first run's answers arrive, agreeing too: the thread's state is the newer run's,
    the agreement is proposed once, and the first run's ending is not told again."""
    w, thread_id = routed_scene(settings)
    engine = Rounds(agreed=frozenset({1}))
    runs = keeping_history(
        run_service(w.runs.store, engine, w.discussions.write_reach), w
    )
    first: list[str] = []

    def during(number: int) -> None:
        del number
        if first:
            return
        (run,) = state_of(w).runs.values()
        first.append(run.id)
        runs.stop(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
        runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=1, background=False)

    engine.during = during
    runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    state = state_of(w)
    thread = state.discussions[thread_id]
    assert engine.asked == [1, 1]
    assert {run.status for run in state.runs.values()} == {"stopped", "completed"}
    assert (thread.status, thread.run_state) == ("consensus_proposed", "idle")
    assert len(state.outcomes) == 1
    assert told_finished(w, first[0]) == ["stopped"]


def test_a_round_that_breaks_after_a_stop_fails_nothing(settings: Settings) -> None:
    w, thread_id = routed_scene(settings)
    engine = Rounds(broken=frozenset({1}))
    runs = keeping_history(
        run_service(w.runs.store, engine, w.discussions.write_reach), w
    )

    def during(number: int) -> None:
        del number
        (run,) = state_of(w).runs.values()
        runs.stop(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

    engine.during = during
    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    state = state_of(w)
    (run,) = state.runs.values()
    assert (run.status, run.stop_reason, run.error) == ("stopped", "human_stop", None)
    assert state.discussions[thread_id].run_state == "stopped"
    assert told_finished(w, str(summary["run_id"])) == ["stopped"]


def test_a_round_that_saw_a_pause_tells_nothing_of_a_run_stopped_since(settings: Settings) -> None:
    """The round stopped asking because the run was paused; before it was recorded, a person
    stopped the run. The stop told of the ending, and the round tells nothing more."""
    w, thread_id = routed_scene(settings)
    engine = Rounds(saw_a_pause=frozenset({1}))
    runs = keeping_history(
        run_service(w.runs.store, engine, w.discussions.write_reach), w
    )

    def during(number: int) -> None:
        del number
        (run,) = state_of(w).runs.values()
        runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
        runs.stop(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

    engine.during = during
    summary = runs.start(PERSON, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert (summary["run_status"], summary["stop_reason"]) == ("stopped", "human_stop")
    assert state_of(w).discussions[thread_id].run_state == "stopped"
    assert told_finished(w, str(summary["run_id"])) == ["stopped"]


# --- the access question and whoever stands behind the run by then --------------------------------


def test_a_run_someone_else_resumed_while_access_was_asked_goes_on_for_them(
    settings: Settings,
) -> None:
    """Before round 2 the key that started the run is found to have lost its access. While that
    was asked, a person paused and resumed the run and stands behind it now: the question is
    asked again, of the person, and the run goes on."""
    w, thread_id = routed_scene(settings)
    engine = Rounds()
    took_over: list[str] = []
    asked: list[str] = []

    def standing(actor: ActorContext, scope: str) -> bool:
        del scope
        if actor.actor_id != SHOP_KEY.actor_id:
            asked.append(actor.actor_id)
            return True
        if engine.asked == [1] and not took_over:
            (run,) = state_of(w).runs.values()
            took_over.append(run.id)
            runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
            runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
        return not took_over

    runs = run_service(w.runs.store, engine, w.discussions.write_reach, standing=standing)
    summary = runs.start(SHOP_KEY, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1, 2, 3]
    assert (summary["run_status"], summary["stop_reason"]) == ("completed", "rounds_completed")
    assert PERSON.actor_id in asked
    assert runs.submitted == 0


def test_a_run_paused_while_access_was_asked_ends_when_that_access_ended(
    settings: Settings,
) -> None:
    """The key behind the run lost its access, and a person paused the run while that was asked.
    Nobody else stands behind it, so the run ends saying so and cannot be resumed."""
    w, thread_id = routed_scene(settings)
    engine = Rounds()
    paused: list[str] = []

    def standing(actor: ActorContext, scope: str) -> bool:
        del scope
        if actor.actor_id != SHOP_KEY.actor_id:
            return True
        if engine.asked == [1] and not paused:
            (run,) = state_of(w).runs.values()
            paused.append(run.id)
            runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
        return not paused

    runs = run_service(w.runs.store, engine, w.discussions.write_reach, standing=standing)
    summary = runs.start(SHOP_KEY, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert engine.asked == [1]
    assert (summary["run_status"], summary["stop_reason"]) == ("stopped", ACCESS_ENDED)
    assert state_of(w).discussions[thread_id].run_state == "stopped"
    with pytest.raises(Conflict):
        runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=paused[0])


def test_a_run_someone_else_resumed_before_the_ending_was_written_goes_on_for_them(
    settings: Settings,
) -> None:
    """The key behind the run lost its access and still stood behind it when that was asked.
    Just before the ending is written, a person pauses and resumes the run: nothing is ended
    for the key, the question is asked again, of the person, and the run goes on."""
    w, thread_id = routed_scene(settings)
    engine = Rounds()
    ended: list[str] = []
    took_over: list[str] = []
    asked: list[str] = []

    def standing(actor: ActorContext, scope: str) -> bool:
        del scope
        if actor.actor_id != SHOP_KEY.actor_id:
            asked.append(actor.actor_id)
            return True
        if engine.asked == [1]:
            ended.append(actor.actor_id)
        return not ended

    def before() -> None:
        if ended and not took_over:
            (run,) = state_of(w).runs.values()
            took_over.append(run.id)
            runs.pause(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)
            runs.resume(PERSON, GLOBAL, discussion_id=thread_id, run_id=run.id)

    store = WatchedWrites(w.runs.store, before)
    runs = run_service(store, engine, w.discussions.write_reach, standing=standing)
    summary = runs.start(SHOP_KEY, GLOBAL, discussion_id=thread_id, rounds=3, background=False)

    assert took_over
    assert engine.asked == [1, 2, 3]
    assert (summary["run_status"], summary["stop_reason"]) == ("completed", "rounds_completed")
    assert PERSON.actor_id in asked
    assert runs.submitted == 0
