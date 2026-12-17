"""The discussion round engine, run control and discussions on the in-memory fakes, with the agent
call replaced by a scripted answer: no model, no network, no database."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TypeIs

import pytest

from app.core.build import BUILD_UNKNOWN
from app.core.config import Settings as AppSettings
from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailure
from app.db.generated.board import DiscussionParticipantsRow, DiscussionRunsRow
from app.db.generated.registry import AgentsRow
from app.repositories.registry import RegistryUnitOfWork
from app.schemas.discussions import DiscussionCreate, DiscussionMessageCreate, DiscussionRunStart
from app.services.agents import AgentService, RoleSnapshot
from app.services.board_work import BoardWorkService
from app.services.discussion_answers import (
    ROUND_INSTRUCTIONS_VERSION,
    answer_instructions,
    read_answer,
)
from app.services.discussion_ask import AnswerCall
from app.services.discussion_messages import requests_agent_reply
from app.services.discussion_route_access import WriteReach
from app.services.discussions import (
    DiscussionService,
    RoleSnapshots,
)
from app.services.events import (
    AGENT_FAILED,
    HUMAN_REVIEW_COMPLETED,
    STATUS_CHANGED,
    EventService,
)
from app.services.global_roles import failure_error, roles_view
from app.services.orchestrator import Orchestrator, usage_tokens
from app.services.orchestrator_round import RoundOutcome
from app.services.organisation_overview import OrganisationOverviewService
from app.services.role_answers import role_answer_instructions
from app.services.runs import RunService, classify, serialize_run
from app.services.runtime import Completion, CredentialUnusable, ResponseSchema, timeout_error
from app.services.runtime_tools import Message
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    card_row,
    discussion_row,
    list_row,
    loop_row,
)
from tests.unit.fakes.registry import RegistryState, agent_row, board_row, registry_unit_of_work
from tests.unit.log_lines import events
from tests.unit.unit_settings import UNIT_SETTINGS

NOW = "2026-11-03T10:00:00Z"
STAMP = "2334d0f1a2b3 2026-12-03"
# The digest of the round's instructions (both answer forms) under each version.
ROUND_INSTRUCTION_DIGESTS = {
    1: "1f7597005dbc0f78630caef8b828f9db71f031522480837058f57372b3e17a27",
}
THREAD = "thread-1"
CARD = "card-1"
ADA = ActorContext(
    actor_id="actor-1",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"discussions:write", "discussions:admin"}),
)
BOT = ActorContext(
    actor_id="agent-key", actor_type="agent", actor_name="Bot", scopes=frozenset(ADA.scopes)
)


def agent_service_fits(service: AgentService) -> RoleSnapshots:
    """Never called: pyright proves that AgentService gives discussions their role snapshots."""
    return service


def runtime_fits() -> AnswerCall:
    """Never called: pyright proves that runtime.call_completion fits the engine's agent call."""
    from app.services import runtime

    return runtime.call_completion


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"id-{self.issued}"


@dataclass
class ScriptedAgents:
    """Answers per agent id, in order; a missing script means the call failed, and an agent in
    ``unusable_keys`` has a stored key that cannot be decrypted, as ``runtime`` refuses it. Every
    call's messages and schema are kept, so a test reads what a repair asked."""

    scripts: dict[str, list[Completion]] = field(default_factory=dict[str, list[Completion]])
    calls: list[str] = field(default_factory=list[str])
    prompts: list[Sequence[Message]] = field(default_factory=list[Sequence[Message]])
    schemas: list[ResponseSchema | None] = field(default_factory=list[ResponseSchema | None])
    unusable_keys: set[str] = field(default_factory=set[str])

    def __call__(
        self,
        settings: AppSettings,
        agent_row: AgentsRow,
        *,
        system_prompt: str,
        messages: Sequence[Message],
        response_schema: ResponseSchema | None,
    ) -> Completion:
        del settings, system_prompt
        agent_id = agent_row.id
        self.calls.append(agent_id)
        self.prompts.append(messages)
        self.schemas.append(response_schema)
        if agent_id in self.unusable_keys:
            raise CredentialUnusable("Agent credential cannot be decrypted")
        script = self.scripts.get(agent_id) or []
        if not script:
            return {"ok": False, "error": "unreachable", "text": "", "tool_calls": []}
        return script.pop(0)


def said(text: str, tokens: int = 10) -> Completion:
    """A provider's answer with this text."""
    return {
        "ok": True,
        "error": None,
        "text": text,
        "tool_calls": [],
        "model": "m",
        "usage": {"total_tokens": tokens},
    }


def fails(error: str) -> Completion:
    """A provider call that failed with ``error``."""
    return {"ok": False, "error": error, "text": "", "tool_calls": []}


def answer(
    text: str, position: str = "yes", tokens: int = 10, **fields: object
) -> Completion:
    """An answer in the standard: the position, a recommendation and ``text`` as its reasoning."""
    payload: dict[str, object] = {
        "position": position,
        "recommendation": f"Recommend: {text}",
        "confidence": "high",
        "reasoning": text,
    }
    if position == "yes_with_conditions":
        payload["conditions"] = ["A rollback exists."]
    if position == "unclear":
        payload["open_questions"] = ["Who owns it?"]
    payload.update(fields)
    return said(json.dumps(payload), tokens)


@dataclass
class Settings:
    discussion_max_rounds: int = 4
    discussion_token_budget: int = 0
    discussion_time_budget_seconds: int = 0


def participant(agent_id: str, joined_at: str = NOW) -> DiscussionParticipantsRow:
    return DiscussionParticipantsRow(
        id=f"p-{agent_id}",
        discussion_id=THREAD,
        participant_id=agent_id,
        participant_type="agent",
        display_name=agent_id.title(),
        role_template_id=None,
        role_template_name="Reviewer",
        role_template_updated_at=None,
        role_source="default",
        system_prompt="Review it.",
        system_prompt_sha256="0" * 64,
        snapshot_at=joined_at,
        joined_at=joined_at,
    )


def run_row(
    run_id: str = "run-1", *, status: str = "running", requested: int = 1
) -> DiscussionRunsRow:
    return DiscussionRunsRow(
        id=run_id,
        discussion_id=THREAD,
        status=status,
        autonomy=0,
        rounds_requested=requested,
        rounds_completed=0,
        token_budget=None,
        tokens_used=0,
        time_budget_seconds=None,
        elapsed_ms=0,
        stop_reason=None,
        error=None,
        started_by_actor_id="actor-1",
        started_by_type="user",
        started_by_name="Ada",
        created_at=NOW,
        started_at=NOW,
        finished_at=None,
    )


@dataclass
class World:
    state: BoardState
    store: FakeBoardUnitOfWork
    registry: RegistryState
    agents: ScriptedAgents
    engine: Orchestrator
    runs: RunService
    discussions: DiscussionService


class Snapshots:
    def role_snapshot(self, agent_id: str) -> RoleSnapshot:
        return {
            "agent_id": agent_id,
            "agent_name": agent_id,
            "role_template_id": None,
            "role_template_name": "Reviewer",
            "role_template_updated_at": None,
            "role_source": "default",
            "system_prompt": f"You are {agent_id}.",
            "system_prompt_sha256": "0" * 64,
            "snapshot_at": NOW,
        }


@dataclass
class SlowAgents(ScriptedAgents):
    """Scripted agents whose every call takes ``seconds`` on ``clock``, the engine's monotonic
    time: a round's time passes without a sleep."""

    seconds: float = 0.0
    clock: list[float] = field(default_factory=lambda: [0.0])

    def monotonic(self) -> float:
        return self.clock[0]

    def __call__(
        self,
        settings: AppSettings,
        agent_row: AgentsRow,
        *,
        system_prompt: str,
        messages: Sequence[Message],
        response_schema: ResponseSchema | None,
    ) -> Completion:
        self.clock[0] += self.seconds
        return super().__call__(
            settings,
            agent_row,
            system_prompt=system_prompt,
            messages=messages,
            response_schema=response_schema,
        )


def world(
    *agent_ids: str,
    mode: str = "manual",
    agents: ScriptedAgents | None = None,
    monotonic: Callable[[], float] = lambda: 0.0,
    build: str = BUILD_UNKNOWN,
) -> World:
    state = BoardState()
    state.loops["loop-a"] = loop_row("loop-a")
    state.lists["list-a"] = list_row("list-a", "loop-a", 1)
    state.cards[CARD] = card_row(CARD, "list-a", "loop-a")
    thread = discussion_row(THREAD, card_id=CARD)
    state.discussions[THREAD] = thread.__replace__(mode=mode)
    for agent_id in agent_ids:
        state.participants.append(participant(agent_id))
    registry = RegistryState()
    registry.boards[BOARD_ID] = board_row(BOARD_ID, name="Board")
    for agent_id in agent_ids:
        registry.agents[agent_id] = agent_row(agent_id, name=agent_id.title())
    store = FakeBoardUnitOfWork(state)
    agents = ScriptedAgents() if agents is None else agents
    engine, runs, discussions = discussion_services(
        store,
        registry_unit_of_work(registry),
        agents,
        Ids(),
        monotonic=monotonic,
        build=build,
    )
    return World(state, store, registry, agents, engine, runs, discussions)


def discussion_services(
    store: FakeBoardUnitOfWork,
    registry_store: RegistryUnitOfWork,
    agents: ScriptedAgents,
    ids: Ids,
    *,
    now: str = NOW,
    monotonic: Callable[[], float] = lambda: 0.0,
    build: str = BUILD_UNKNOWN,
) -> tuple[Orchestrator, RunService, DiscussionService]:
    """The round engine, the run service and the discussion service over the fakes, as the
    composition root builds them: one reading of the boards for both services, the run service
    first, and the discussion service with its rounds, events and overview."""
    engine = Orchestrator(
        UNIT_SETTINGS,
        store,
        registry_store,
        call_completion=agents,
        clock=clock_at(now),
        new_id=ids,
        monotonic=monotonic,
        build=build,
    )
    checks = FakeBoardChecks()
    work = BoardWorkService(registry_store)
    reach = WriteReach(work)
    events = EventService(checks, store, clock=clock_at(now))
    runs = RunService(
        Settings(),
        checks,
        engine,
        store,
        events,
        write_reach=reach,
        standing=lambda _actor, _scope: True,
        clock=clock_at(now),
        new_id=ids,
    )
    discussions = DiscussionService(
        checks,
        Snapshots(),
        store,
        registry_store,
        runs=runs,
        events=events,
        overview=OrganisationOverviewService(registry_store, store, work).read,
        reach=reach,
        clock=clock_at(now),
        new_id=ids,
    )
    return engine, runs, discussions


def round_of(w: World, run_id: str = "run-1", round_number: int = 1) -> RoundOutcome:
    if run_id not in w.state.runs:
        w.state.runs[run_id] = run_row(run_id)
    return w.engine.run_round(
        BOARD_ID, discussion_id=THREAD, run_id=run_id, round_number=round_number, token_budget=None
    )


# --- the round engine ----------------------------------------------------------------------------


def test_usage_tokens_reads_the_total_or_adds_the_parts() -> None:
    assert usage_tokens({"usage": {"total_tokens": 7}}) == 7
    assert usage_tokens({"usage": {"input_tokens": 2, "output_tokens": 3}}) == 5
    assert usage_tokens({"usage": None}) == 0
    assert usage_tokens({}) == 0


def test_a_round_stores_each_answer_and_vote_and_counts_its_tokens() -> None:
    w = world("alpha", "beta")
    w.agents.scripts = {"alpha": [answer("Yes.", tokens=5)], "beta": [answer("Agreed.", tokens=6)]}
    outcome = round_of(w)
    assert (outcome["answers"], outcome["repeats"], outcome["tokens"]) == (2, 0, 11)
    assert [m.author_actor_id for m in w.state.discussion_messages] == ["alpha", "beta"]
    assert [v.position for v in w.state.votes] == ["yes", "yes"]
    assert [m.content for m in w.state.discussion_messages] == ["Yes.", "Agreed."]
    assert w.state.runs["run-1"].tokens_used == 11
    assert outcome["unanimous"] is True
    assert outcome["card_id"] == CARD


def test_an_answer_records_its_instructions_version_and_the_build() -> None:
    w = world("alpha", build=STAMP)
    w.agents.scripts = {"alpha": [answer("Yes.")]}
    round_of(w)
    (message,) = w.state.discussion_messages
    stored = json.loads(message.answer_json)
    assert (stored["instructions_version"], stored["build"]) == (ROUND_INSTRUCTIONS_VERSION, STAMP)
    # The answer itself reads as before.
    assert read_answer(message.answer_json) is not None


def test_the_round_instructions_are_the_text_of_their_version() -> None:
    """Changing the words a participant is told how to answer in raises the version, so an answer
    can be tied to the words it was given: record the new text's digest under the new version."""
    text = answer_instructions() + "\n" + role_answer_instructions()
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert ROUND_INSTRUCTION_DIGESTS[ROUND_INSTRUCTIONS_VERSION] == digest


def test_an_answer_repeated_word_for_word_is_not_stored_again() -> None:
    w = world("alpha")
    w.agents.scripts = {"alpha": [answer("Same."), answer("Same.")]}
    round_of(w, round_number=1)
    outcome = round_of(w, round_number=2)
    assert (outcome["answers"], outcome["repeats"]) == (0, 1)
    assert len(w.state.discussion_messages) == 1
    # Nothing new was said, so the old agreement cannot count as a fresh one.
    assert outcome["unanimous"] is False


def test_a_vote_is_recorded_only_when_the_position_changes() -> None:
    w = world("alpha")
    w.agents.scripts = {
        "alpha": [answer("A", "yes"), answer("B", "yes"), answer("C", "no")]
    }
    for number in (1, 2, 3):
        round_of(w, round_number=number)
    assert [v.position for v in w.state.votes] == ["yes", "no"]
    assert [v.justification for v in w.state.votes] == ["Recommend: A", "Recommend: C"]


def test_a_failed_or_missing_agent_is_a_failure_not_an_answer() -> None:
    w = world("alpha", "beta")
    del w.registry.agents["beta"]
    outcome = round_of(w)
    assert outcome["answers"] == 0
    # Each failure is its kind, never what the call reported.
    assert outcome["failures"] == [
        {"agent": "Alpha", "error": "could_not_connect"},
        {"agent": "Beta", "error": "agent_missing"},
    ]
    # Each one says so in the thread under its own name; no vote, no answer, no digest.
    assert [
        (m.author_actor_id, m.author_type, m.status, m.content, m.answer_json, m.content_sha256)
        for m in w.state.discussion_messages
    ] == [
        (
            "alpha",
            "agent",
            "failed",
            "Alpha could not answer: its provider could not be reached.",
            "{}",
            None,
        ),
        (
            "beta",
            "agent",
            "failed",
            "Beta could not answer: the agent no longer exists.",
            "{}",
            None,
        ),
    ]
    assert w.state.votes == []
    assert w.state.discussion_messages[0].round_number == 1


def test_one_participant_that_cannot_answer_leaves_the_others_answers_and_fails_the_run() -> None:
    w = world("alpha", "beta")
    w.agents.scripts = {
        "alpha": [answer("Yes.")],
        "beta": [fails("HTTP 503: down at 10.0.0.9")],
    }
    w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, rounds=2, background=False)
    alpha, beta = w.state.discussion_messages
    assert (alpha.content, alpha.status, json.loads(alpha.answer_json)["position"]) == (
        "Yes.",
        "posted",
        "yes",
    )
    assert beta.content == "Beta could not answer: its provider answered with an error status."
    assert [v.participant_id for v in w.state.votes] == ["alpha"]
    run = w.state.runs[next(iter(w.state.runs))]
    # The run stops after the round with the failure and counts as failed.
    assert (run.status, run.stop_reason, run.rounds_completed) == (
        "failed",
        "participant_failed",
        1,
    )
    # The run keeps the kind of failure; the provider's words are not stored.
    assert run.error == "Beta: error_status"
    # The entry is not an answer: a roundtable's next round still needs a real one first.
    with w.store.reader(BOARD_ID) as repos:
        assert repos.messages.agent_answers(THREAD) == 1


def test_a_participant_that_cannot_answer_on_a_board_thread_leaves_its_entry_too() -> None:
    w = world("alpha")
    w.state.discussions[THREAD] = w.state.discussions[THREAD].__replace__(card_id=None)
    w.agents.scripts = {"alpha": [fails(timeout_error(60))]}
    outcome = round_of(w)
    assert outcome["failures"] == [{"agent": "Alpha", "error": "timed_out"}]
    (entry,) = w.state.discussion_messages
    assert (entry.author_name, entry.status, entry.content) == (
        "Alpha",
        "failed",
        "Alpha could not answer: its provider did not answer in time.",
    )


def test_a_role_whose_stored_key_cannot_be_used_says_so_and_the_round_goes_on() -> None:
    w = world("alpha", "beta", "gamma")
    w.agents.unusable_keys = {"beta"}
    w.agents.scripts = {"alpha": [answer("Yes.")], "gamma": [answer("Yes too.")]}
    w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, rounds=1, background=False)
    assert w.agents.calls == ["alpha", "beta", "gamma"]
    assert [(m.author_actor_id, m.status, m.content) for m in w.state.discussion_messages] == [
        ("alpha", "posted", "Yes."),
        ("beta", "failed", "Beta could not answer: its stored key could not be used."),
        ("gamma", "posted", "Yes too."),
    ]
    run = w.state.runs[next(iter(w.state.runs))]
    assert (run.status, run.stop_reason, run.error) == (
        "failed",
        "participant_failed",
        "Beta: credential_unusable",
    )


def test_the_providers_words_go_to_the_log_and_every_reader_gets_the_kind_of_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A provider's error status may carry its own words (an address, an account); a reader of the
    thread, its run and its events is told the kind of failure, and the words go to the server's
    log, which only an administrator reads."""
    w = world("alpha", "beta")
    w.engine.events = EventService(FakeBoardChecks(), w.store, clock=clock_at(NOW))
    w.agents.scripts = {
        "alpha": [answer("Yes.")],
        "beta": [fails("HTTP 401: invalid key sk-live-1234 for account acme at 10.0.0.9")],
    }
    with caplog.at_level(logging.WARNING, logger="tralala"):
        summary = w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, rounds=1, background=False)
    assert summary["failures"] == [{"agent": "Beta", "error": "error_status"}]
    [failed] = [e for e in w.state.discussion_events if e.type == AGENT_FAILED]
    assert json.loads(failed.payload_json)["error"] == "error_status"
    run = w.state.runs[next(iter(w.state.runs))]
    with w.store.reader(BOARD_ID) as repos:
        assert serialize_run(repos, run)["error"] == "Beta: error_status"
    stored = [
        *(e.payload_json for e in w.state.discussion_events),
        *(m.content for m in w.state.discussion_messages),
        run.error or "",
    ]
    assert not any("sk-live" in text for text in stored)
    [line] = [
        line for line in events(caplog.records) if line["event"] == "discussion_participant_failed"
    ]
    assert line == {
        "event": "discussion_participant_failed",
        "board_id": BOARD_ID,
        "discussion_id": THREAD,
        "participant_id": "beta",
        "round_number": 1,
        "kind": "error_status",
        "detail": "HTTP 401: invalid key sk-live-1234 for account acme at 10.0.0.9",
    }


def test_a_run_stored_with_the_providers_words_is_answered_with_their_kind() -> None:
    """A run that a participant's failure ended before the change kept each call's own error;
    every reader is answered the kind instead, and a run's other errors pass as Tralala wrote
    them."""
    legacy = (
        "Alpha: HTTP 503: down at 10.0.0.9; for maintenance; Beta: ConnectError; "
        "Gamma: no answer at all"
    )
    assert failure_error("participant_failed", legacy) == (
        "Alpha: error_status; Beta: could_not_connect; Gamma: failed"
    )
    assert failure_error("all_participants_failed", "Beta: credential_unusable") == (
        "Beta: credential_unusable"
    )
    assert failure_error("participant_failed", "Beta: error_status") == "Beta: error_status"
    assert failure_error("error", "round_failed:KeyError") == "round_failed:KeyError"
    assert failure_error("participant_failed", None) is None
    run = run_row(status="failed").__replace__(
        stop_reason="participant_failed", error="Beta: HTTP 503: down at 10.0.0.9"
    )
    assert roles_view(2, run, 1)["reason"] == "Beta: error_status"
    assert roles_view(2, run, 0)["reason"] == "Beta: error_status"


def test_a_roundtable_cannot_agree_in_its_opening_round() -> None:
    w = world("alpha", "beta", mode="roundtable")
    w.agents.scripts = {"alpha": [answer("Yes.")], "beta": [answer("Yes too.")]}
    assert round_of(w)["unanimous"] is False


def test_a_key_s_comment_is_no_earlier_answer_for_a_roundtable() -> None:
    w = world("alpha", "beta", mode="roundtable")
    w.discussions.add_message(
        BOT, BOARD_ID, discussion_id=THREAD, payload=DiscussionMessageCreate(content="Go on.")
    )
    with w.store.reader(BOARD_ID) as repos:
        assert repos.messages.agent_answers(THREAD) == 0
    w.agents.scripts = {"alpha": [answer("Yes.")], "beta": [answer("Yes too.")]}
    assert round_of(w)["unanimous"] is False


def test_a_round_stops_when_the_run_is_no_longer_running() -> None:
    w = world("alpha")
    w.state.runs["run-1"] = run_row(status="paused")
    outcome = round_of(w)
    assert outcome["interrupted"] == "paused"
    assert w.agents.calls == []


def test_a_round_asks_no_participant_once_the_time_budget_is_spent() -> None:
    """The run's time budget is checked before each participant, so a first round obeys it too:
    once a slow answer spends it, nobody else in the round is asked."""
    slow = SlowAgents(seconds=100.0)
    w = world("alpha", "beta", "gamma", agents=slow, monotonic=slow.monotonic)
    slow.scripts = {"alpha": [answer("Yes.")], "beta": [answer("Yes.")], "gamma": [answer("Yes.")]}
    w.state.runs["run-1"] = run_row().__replace__(time_budget_seconds=60)
    outcome = w.engine.run_round(
        BOARD_ID, discussion_id=THREAD, run_id="run-1", round_number=1, token_budget=None
    )
    assert slow.calls == ["alpha"]
    assert (outcome["answers"], outcome["time_hit"], outcome["unanimous"]) == (1, True, False)


def test_the_time_a_run_spent_in_earlier_rounds_counts_before_each_participant() -> None:
    slow = SlowAgents(seconds=20.0)
    w = world("alpha", "beta", agents=slow, monotonic=slow.monotonic)
    slow.scripts = {"alpha": [answer("Yes.")], "beta": [answer("Yes.")]}
    w.state.runs["run-1"] = run_row().__replace__(time_budget_seconds=60, elapsed_ms=50_000)
    outcome = w.engine.run_round(
        BOARD_ID, discussion_id=THREAD, run_id="run-1", round_number=2, token_budget=None
    )
    assert slow.calls == ["alpha"]
    assert outcome["time_hit"] is True


def test_a_run_whose_first_round_spends_the_time_budget_ends_on_it() -> None:
    slow = SlowAgents(seconds=100.0)
    w = world("alpha", "beta", agents=slow, monotonic=slow.monotonic)
    slow.scripts = {"alpha": [answer("Yes.")], "beta": [answer("Yes.")]}
    w.runs.start(
        ADA, BOARD_ID, discussion_id=THREAD, rounds=3, time_budget_seconds=60, background=False
    )
    assert slow.calls == ["alpha"]
    (run,) = w.state.runs.values()
    assert (run.status, run.stop_reason, run.rounds_completed) == (
        "budget_exhausted",
        "time_budget",
        1,
    )


def test_a_round_within_its_time_budget_asks_everyone() -> None:
    slow = SlowAgents(seconds=10.0)
    w = world("alpha", "beta", agents=slow, monotonic=slow.monotonic)
    slow.scripts = {"alpha": [answer("Yes.")], "beta": [answer("Yes.")]}
    w.state.runs["run-1"] = run_row().__replace__(time_budget_seconds=60)
    outcome = w.engine.run_round(
        BOARD_ID, discussion_id=THREAD, run_id="run-1", round_number=1, token_budget=None
    )
    assert slow.calls == ["alpha", "beta"]
    assert outcome["time_hit"] is False


def test_an_unknown_thread_or_run_is_not_found() -> None:
    w = world("alpha")
    with pytest.raises(NotFound):
        w.engine.run_round(
            BOARD_ID, discussion_id="missing", run_id="run-1", round_number=1, token_budget=None
        )


# --- run control ---------------------------------------------------------------------------------


def outcome_of(**changes: object) -> RoundOutcome:
    outcome: RoundOutcome = {
        "round_number": 1,
        "answers": 1,
        "repeats": 0,
        "failures": [],
        "tokens": 0,
        "elapsed_ms": 0,
        "interrupted": None,
        "budget_hit": False,
        "time_hit": False,
        "unanimous": False,
        "participants": 1,
        "latest_positions": [],
        "card_id": CARD,
    }
    for key, value in changes.items():
        if key == "answers" and isinstance(value, int):
            outcome["answers"] = value
        elif key == "repeats" and isinstance(value, int):
            outcome["repeats"] = value
        elif key == "unanimous" and isinstance(value, bool):
            outcome["unanimous"] = value
        elif key == "budget_hit" and isinstance(value, bool):
            outcome["budget_hit"] = value
        elif key == "time_hit" and isinstance(value, bool):
            outcome["time_hit"] = value
        elif key == "interrupted" and (value is None or isinstance(value, str)):
            outcome["interrupted"] = value
    return outcome


def test_classify_names_why_a_round_ends_the_run() -> None:
    run = run_row()
    assert classify(run, outcome_of(interrupted="stopped")) == ("stopped", "stopped")
    assert classify(run, outcome_of(answers=0, repeats=1)) == ("no_progress", "duplicate_answers")
    assert classify(run, outcome_of(budget_hit=True)) == ("budget_exhausted", "token_budget")
    assert classify(run, outcome_of(unanimous=True)) == ("completed", "consensus")
    assert classify(run, outcome_of()) == ("completed", None)
    one_failed = outcome_of(unanimous=True)
    one_failed["failures"] = [{"agent": "Beta", "error": "unreachable"}]
    assert classify(run, one_failed) == ("failed", "participant_failed")
    one_failed["answers"] = 0
    assert classify(run, one_failed) == ("failed", "all_participants_failed")
    timed = run.__replace__(time_budget_seconds=1, elapsed_ms=2000)
    assert classify(timed, outcome_of()) == ("budget_exhausted", "time_budget")
    # A round the time budget cut short ends the run on it, whatever its rounded time says.
    assert classify(run, outcome_of(time_hit=True)) == ("budget_exhausted", "time_budget")


def test_a_single_round_runs_inline_and_finishes_the_run() -> None:
    w = world("alpha")
    w.agents.scripts = {"alpha": [answer("Fine.", "no")]}
    summary = w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, rounds=1, background=False)
    assert summary["run_status"] == "completed"
    assert summary["rounds_completed"] == 1
    (run,) = w.state.runs.values()
    assert (run.status, run.stop_reason) == ("completed", "rounds_completed")
    assert w.state.discussions[THREAD].run_state == "idle"
    assert [r.round_number for r in w.state.rounds] == [1]


def test_a_person_s_ask_defers_its_single_round_so_the_view_opens_at_once() -> None:
    """The Ask dialog sends ``background: true`` on ``/start``: the route turns it into
    ``background=True`` and the service answers before the round has run, so the view opens on
    "Agents are answering". Without the flag a single round stays inline, as a worker expects."""
    assert DiscussionRunStart().background is False
    assert DiscussionRunStart(background=True).background is True
    w = world("alpha")
    w.agents.scripts = {"alpha": [answer("Fine.", "no")]}
    summary = w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, rounds=1, background=True)
    # The deferred path: the answer says pending; the executor (synchronous in this world) then
    # runs the one round exactly as the inline path would.
    assert summary["pending"] is True
    assert summary["rounds_completed"] == 1
    assert w.state.discussions[THREAD].run_state == "idle"
    assert [r.round_number for r in w.state.rounds] == [1]


def test_consensus_ends_the_run_and_proposes_it_on_the_thread() -> None:
    w = world("alpha")
    w.agents.scripts = {"alpha": [answer("Yes.")]}
    w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, rounds=1, background=False)
    assert w.state.discussions[THREAD].status == "consensus_proposed"
    assert [o.summary for o in w.state.outcomes] == ["Every participant supports going ahead."]
    assert json.loads(w.state.outcomes[0].payload_json)["synthesis"]["suggestion"] == {
        "verdict": "yes",
        "reason": "Every participant supports going ahead.",
    }


def test_a_run_needs_participants_an_open_thread_and_no_other_active_run() -> None:
    w = world()
    with pytest.raises(ValidationFailure):
        w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, background=False)
    w = world("alpha")
    w.state.runs["run-0"] = run_row("run-0", status="paused")
    with pytest.raises(Conflict) as active:
        w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, background=False)
    assert active.value.details == {"run_id": "run-0", "status": "paused"}
    w.state.discussions[THREAD] = w.state.discussions[THREAD].__replace__(status="approved")
    with pytest.raises(Conflict):
        w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, background=False)


def test_pause_resume_and_stop_only_apply_in_their_states() -> None:
    w = world("alpha")
    w.state.runs["run-1"] = run_row(status="paused")
    with pytest.raises(Conflict):
        w.runs.pause(ADA, BOARD_ID, discussion_id=THREAD, run_id="run-1")
    w.runs.stop(ADA, BOARD_ID, discussion_id=THREAD, run_id="run-1")
    assert w.state.runs["run-1"].status == "stopped"
    assert w.state.discussions[THREAD].run_state == "stopped"
    with pytest.raises(Conflict):
        w.runs.stop(ADA, BOARD_ID, discussion_id=THREAD, run_id="run-1")
    with pytest.raises(NotFound):
        w.runs.get(BOARD_ID, discussion_id="other-thread", run_id="run-1", reader=ADA)


def test_recover_fails_interrupted_runs_and_settles_their_threads() -> None:
    w = world("alpha")
    w.state.runs["run-1"] = run_row(status="running")
    w.state.discussions[THREAD] = w.state.discussions[THREAD].__replace__(run_state="running")
    assert w.runs.recover(BOARD_ID) == 1
    assert w.state.runs["run-1"].stop_reason == "process_restart"
    assert w.state.discussions[THREAD].run_state == "idle"
    assert w.runs.recover("no-such-board") == 0


# --- discussions ---------------------------------------------------------------------------------


def test_create_snapshots_each_enabled_agent_and_posts_the_goal() -> None:
    w = world()
    w.registry.agents["alpha"] = agent_row("alpha", name="Alpha")
    payload = DiscussionCreate(card_id=CARD, goal="Decide it.", participant_ids=["alpha"])
    created = w.discussions.create(ADA, BOARD_ID, payload)
    new_id = str(created["id"])
    assert created["card_title"] == w.state.cards[CARD].title
    (joined,) = [p for p in w.state.participants if p.discussion_id == new_id]
    assert (joined.participant_id, joined.system_prompt) == ("alpha", "You are alpha.")
    assert [m.content for m in w.state.discussion_messages] == ["Decide it."]


def test_create_refuses_a_missing_ticket_before_a_disabled_agent() -> None:
    w = world()
    w.registry.agents["off"] = agent_row("off", enabled=False)
    missing = DiscussionCreate(card_id="nope", goal="x", participant_ids=["off"])
    with pytest.raises(ValidationFailure) as refused:
        w.discussions.create(ADA, BOARD_ID, missing)
    assert refused.value.details == {"card_id": "nope"}
    disabled = DiscussionCreate(card_id=CARD, goal="x", participant_ids=["off"])
    with pytest.raises(ValidationFailure) as refused:
        w.discussions.create(ADA, BOARD_ID, disabled)
    assert refused.value.details == {"participant_id": "off"}


def test_a_message_reopens_an_open_thread_and_checks_its_parent() -> None:
    w = world("alpha")
    with pytest.raises(ValidationFailure):
        w.discussions.add_message(
            ADA,
            BOARD_ID,
            discussion_id=THREAD,
            payload=DiscussionMessageCreate(content="x", parent_message_id="nope"),
        )
    w.agents.scripts = {"alpha": [answer("Reply.")]}
    detail = w.discussions.add_message(
        BOT,
        BOARD_ID,
        discussion_id=THREAD,
        payload=DiscussionMessageCreate(content="@agents please"),
    )
    assert w.state.discussions[THREAD].status == "discussing"
    # Only a person's message starts a run on its own.
    assert "auto_run" in detail
    assert detail["auto_run"] is None


def test_review_is_a_human_decision_with_a_reason_for_a_veto() -> None:
    w = world("alpha")
    with pytest.raises(Forbidden):
        w.discussions.review(BOT, BOARD_ID, discussion_id=THREAD, decision="approve")
    with pytest.raises(ValidationFailure):
        w.discussions.review(ADA, BOARD_ID, discussion_id=THREAD, decision="veto")
    with pytest.raises(Conflict):
        w.discussions.review(ADA, BOARD_ID, discussion_id=THREAD, decision="approve")
    ready = w.state.discussions[THREAD].__replace__(status="consensus_proposed")
    w.state.discussions[THREAD] = ready
    w.discussions.review(ADA, BOARD_ID, discussion_id=THREAD, decision="approve")
    assert w.state.discussions[THREAD].status == "approved"
    assert w.state.outcomes[-1].summary == "approve by Ada"


def test_a_discussion_service_cannot_be_built_without_its_rounds_events_overview_or_reach() -> None:
    """Each part is a required argument, so no composition can leave one out and have the
    service skip events, rounds or a route's check without a word."""
    parameters = inspect.signature(DiscussionService).parameters
    for name in ("runs", "events", "overview", "reach"):
        assert parameters[name].kind is inspect.Parameter.KEYWORD_ONLY, name
        assert parameters[name].default is inspect.Parameter.empty, name


def test_a_review_records_its_events_for_the_thread() -> None:
    w = world("alpha")
    w.state.discussions[THREAD] = w.state.discussions[THREAD].__replace__(
        status="consensus_proposed"
    )
    w.discussions.review(ADA, BOARD_ID, discussion_id=THREAD, decision="approve")
    assert [event.type for event in w.state.discussion_events] == [
        HUMAN_REVIEW_COMPLETED,
        STATUS_CHANGED,
    ]


def test_a_participant_name_or_at_agents_asks_for_an_answer() -> None:
    people: list[Mapping[str, object]] = [{"participant_id": "a1", "display_name": "Alpha"}]
    assert requests_agent_reply("@agents go", people)
    assert requests_agent_reply("what do you think @Alpha", people)
    assert not requests_agent_reply("just a note", people)


# --- the answer standard in a round ---------------------------------------------------------------


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def entries(value: object) -> list[Mapping[str, object]]:
    """A thread detail's list of rows, narrowed."""
    assert _is_list(value)
    rows = [row for row in value if _is_mapping(row)]
    assert len(rows) == len(value)
    return rows


def answered_position(message: Mapping[str, object]) -> object:
    answer = message["answer"]
    return answer["position"] if _is_mapping(answer) else None


def test_a_round_asks_for_the_standard_and_stores_the_structure_beside_the_prose() -> None:
    w = world("alpha")
    w.agents.scripts = {"alpha": [answer("Small change.", "yes_with_conditions")]}
    round_of(w)
    (stored,) = w.state.discussion_messages
    assert stored.content == "Small change."
    assert json.loads(stored.answer_json)["conditions"] == ["A rollback exists."]
    assert [schema and schema["name"] for schema in w.agents.schemas] == ["discussion_answer"]
    (prompt,) = w.agents.prompts[0]
    assert '"yes" | "yes_with_conditions" | "no" | "unclear"' in prompt["content"]
    assert [v.position for v in w.state.votes] == ["yes_with_conditions"]


def test_a_round_repairs_an_answer_once_and_keeps_one_that_stays_prose() -> None:
    w = world("alpha", "beta")
    w.agents.scripts = {
        "alpha": [said("Verdict: AGREE", tokens=3), answer("Fixed.", tokens=4)],
        "beta": [said("I would rather wait.", tokens=5), said("Still prose.", tokens=6)],
    }
    outcome = round_of(w)
    assert w.agents.calls == ["alpha", "alpha", "beta", "beta"]
    assert outcome["tokens"] == 18
    alpha, beta = w.state.discussion_messages
    assert (alpha.content, json.loads(alpha.answer_json)["format"]) == ("Fixed.", "repaired")
    kept = json.loads(beta.answer_json)
    assert beta.content == "I would rather wait."
    assert (kept["format"], kept["position"]) == ("prose", "unclear")
    assert [v.position for v in w.state.votes] == ["yes", "unclear"]
    assert w.state.votes[1].justification == "Answered in prose only."
    assert outcome["unanimous"] is False


def test_a_name_the_installation_or_the_thread_holds_passes_the_sign_and_its_repair() -> None:
    w = world("alpha", "beta")
    w.registry.boards["b-2"] = board_row("b-2", name="MatchMap")
    w.state.discussions[THREAD] = w.state.discussions[THREAD].__replace__(
        goal="Should bitnomad keep it?"
    )
    long = " ".join(["word"] * 25)
    w.agents.scripts = {
        "alpha": [answer("Board.", recommendation="Use MatchMap for it.")],
        # The repair is judged with the same names: a name the question holds passes there too.
        "beta": [
            answer("Long.", recommendation=long),
            answer("Short.", recommendation="Ask BitNomad's owner."),
        ],
    }
    round_of(w)
    alpha, beta = (json.loads(m.answer_json) for m in w.state.discussion_messages)
    assert (alpha["format"], alpha["recommendation"]) == ("structured", "Use MatchMap for it.")
    assert (beta["format"], beta["recommendation"]) == ("repaired", "Ask BitNomad's owner.")


def test_a_role_s_reasoning_names_nothing_but_a_key_s_message_does() -> None:
    w = world("alpha", "beta")
    key_says = DiscussionMessageCreate(content="See MatchMap.")
    w.discussions.add_message(BOT, BOARD_ID, discussion_id=THREAD, payload=key_says)
    w.agents.scripts = {
        "alpha": [answer("It is loopQuestions in the code.", recommendation="Ship it.")],
        "beta": [
            answer("Code.", recommendation="Rename loopQuestions."),
            answer("Key.", recommendation="Keep MatchMap."),
        ],
    }
    round_of(w)
    assert w.agents.calls == ["alpha", "beta", "beta"]
    repair = w.agents.prompts[2][2]["content"]
    assert repair.startswith("recommendation: looks like a code symbol (loopQuestions)\n")
    beta = json.loads(w.state.discussion_messages[-1].answer_json)
    assert (beta["format"], beta["recommendation"]) == ("repaired", "Keep MatchMap.")


def test_a_symbol_nothing_names_still_costs_the_repair() -> None:
    w = world("alpha")
    w.agents.scripts = {
        "alpha": [answer("Code.", recommendation="Rename loopQuestions."), answer("Fine.")]
    }
    round_of(w)
    assert w.agents.calls == ["alpha", "alpha"]
    repair = w.agents.prompts[1][2]["content"]
    assert repair.startswith("recommendation: looks like a code symbol (loopQuestions)\n")


def test_the_next_participant_reads_the_earlier_answer_as_one_line_first() -> None:
    w = world("alpha", "beta")
    w.agents.scripts = {"alpha": [answer("Small.")], "beta": [answer("Fine.")]}
    round_of(w)
    (prompt,) = w.agents.prompts[1]
    assert (
        "[Alpha · agent] (position: yes; recommendation: Recommend: Small.)\nSmall."
        in prompt["content"]
    )


def test_consensus_counts_yes_with_conditions_as_going_ahead() -> None:
    w = world("alpha", "beta")
    w.agents.scripts = {
        "alpha": [answer("Go.")],
        "beta": [answer("Go, if.", "yes_with_conditions")],
    }
    assert round_of(w)["unanimous"] is True
    w = world("alpha", "beta")
    w.agents.scripts = {"alpha": [answer("Go.")], "beta": [answer("Stop.", "no")]}
    assert round_of(w)["unanimous"] is False


def test_each_round_stores_its_synthesis_and_the_thread_answers_the_newest() -> None:
    w = world("alpha", "beta")
    w.agents.scripts = {
        "alpha": [answer("Go."), answer("Go again.")],
        "beta": [answer("Stop.", "no"), answer("Unsure.", "unclear")],
    }
    w.runs.start(ADA, BOARD_ID, discussion_id=THREAD, rounds=2, background=False)
    first, second = w.state.rounds
    assert json.loads(first.synthesis_json)["suggestion"]["reason"] == (
        "The participants differ: 1 for going ahead and 1 against."
    )
    assert json.loads(second.synthesis_json)["thread_round"] == 2
    detail = w.discussions.get(BOARD_ID, discussion_id=THREAD, reader=ADA)
    synthesis = detail.get("synthesis")
    assert isinstance(synthesis, dict)
    assert synthesis["round_id"] == second.id
    assert synthesis["suggestion"] == {
        "verdict": "unclear",
        "reason": "Not settled yet: 1 for going ahead and 1 cannot tell; read the open questions.",
    }
    stances = entries(detail.get("positions"))
    assert [(s["participant"], s["position"]) for s in stances] == [
        ("Alpha", "yes"),
        ("Beta", "unclear"),
    ]
    messages = entries(detail.get("messages"))
    assert [answered_position(m) for m in messages] == ["yes", "no", "yes", "unclear"]
    assert all("answer_json" not in m for m in messages)


def test_a_persons_message_has_no_answer_and_a_thread_without_rounds_no_synthesis() -> None:
    w = world("alpha")
    w.discussions.add_message(
        BOT, BOARD_ID, discussion_id=THREAD, payload=DiscussionMessageCreate(content="Note.")
    )
    detail = w.discussions.get(BOARD_ID, discussion_id=THREAD, reader=ADA)
    assert "synthesis" in detail
    assert detail["synthesis"] is None
    assert detail.get("positions") == []
    assert [m["answer"] for m in entries(detail.get("messages"))] == [None]
