"""The organisation's roles on a global thread, on the fakes: opening one makes every enabled
organisation role a participant and starts their round in the background; their prompt carries
the installation's overview (a pure briefing with a cap on its length, from names and
descriptions only); without a role the thread says so and stays open for everyone, and a round
that fails or cannot start says why."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeIs

import pytest

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import ServiceUnavailable
from app.repositories.discussions import UNROUTED
from app.schemas.discussions import DiscussionCreate, DiscussionMessageCreate
from app.services.agents import AgentService
from app.services.board_work import BoardWorkService
from app.services.discussion_privacy import thread_reader
from app.services.discussion_reading import DiscussionFilters
from app.services.discussion_route_access import WriteReach
from app.services.discussions import DiscussionEntry, DiscussionService
from app.services.events import EventService
from app.services.global_roles import no_roles, roles_view
from app.services.orchestrator import Orchestrator
from app.services.organisation_overview import (
    BoardLine,
    LoopLine,
    OrganisationOverview,
    OrganisationOverviewService,
    RepositoryLine,
    organisation_briefing,
)
from app.services.runs import RunService, RunSummary
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import (
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    loop_row,
)
from tests.unit.fakes.registry import (
    FakeRegistryUnitOfWork,
    RegistryState,
    actor_row,
    agent_row,
    board_repository_row,
    board_row,
    registry_unit_of_work,
    repository_row,
    role_template_row,
)
from tests.unit.log_lines import events
from tests.unit.test_agent_tools_global_threads import Boards
from tests.unit.test_discussion_services import Ids, ScriptedAgents, answer, run_row
from tests.unit.unit_settings import UNIT_SETTINGS

NOW = "2026-12-02T09:00:00Z"
PROJECT = "11111111-1111-4111-8111-111111111111"
BILLING = "22222222-2222-4222-8222-222222222222"
ARCHIVED = "44444444-4444-4444-8444-444444444444"
GLOBAL = "33333333-3333-4333-8333-333333333333"
OPENER = ActorContext(
    actor_id="key-claude",
    actor_type="agent",
    actor_name="Claude",
    scopes=frozenset({"discussions:read", "discussions:write"}),
    credential_id="cred-claude",
)


@dataclass
class RunSettings:
    discussion_max_rounds: int = 4
    discussion_token_budget: int = 0
    discussion_time_budget_seconds: int = 0


@dataclass
class World:
    registry: RegistryState
    boards: Mapping[str, FakeBoardUnitOfWork]
    agents: ScriptedAgents
    work: BoardWorkService
    engine: Orchestrator
    runs: RunService
    discussions: DiscussionService


def registry(*, roles: bool = True) -> RegistryState:
    """A project board with a repository, a second one, an archived one and the global board; a
    board role and, unless ``roles`` is false, two enabled organisation roles and a disabled one."""
    state = RegistryState()
    state.boards[PROJECT] = board_row(PROJECT, name="Shop").__replace__(
        description="The web shop\nand its checkout."
    )
    state.boards[BILLING] = board_row(BILLING, name="Billing")
    state.boards[ARCHIVED] = board_row(ARCHIVED, name="Old", status="archived")
    state.boards[GLOBAL] = board_row(GLOBAL, name="Global threads", is_global=True)
    state.code_repositories["repo-api"] = repository_row(
        "repo-api", name="shop-api", url="https://github.com/example/shop-api"
    )
    state.code_repositories["repo-docs"] = repository_row(
        "repo-docs", name="docs", url="https://github.com/example/docs"
    )
    state.repository_links[(PROJECT, "repo-api")] = board_repository_row(PROJECT, "repo-api")
    state.repository_links[(BILLING, "repo-api")] = board_repository_row(BILLING, "repo-api")
    state.role_templates["role-lead"] = role_template_row("role-lead", name="Lead Developer")
    state.agents["agent-lead"] = agent_row(
        "agent-lead", name="Lead", role_template_id="role-lead"
    )
    if roles:
        state.role_templates["role-coord"] = role_template_row(
            "role-coord", name="Coordinator", scope="organisation"
        )
        state.role_templates["role-arch"] = role_template_row(
            "role-arch", name="Architect", scope="organisation"
        )
        state.agents["agent-coord"] = agent_row(
            "agent-coord", name="Coordinator", role_template_id="role-coord"
        )
        state.agents["agent-arch"] = agent_row(
            "agent-arch", name="Architect", role_template_id="role-arch"
        )
        state.agents["agent-off"] = agent_row(
            "agent-off", name="Retired", role_template_id="role-coord", enabled=False
        )
    state.actors["key-codex"] = actor_row("key-codex", type_="agent", name="Codex")
    return state


def project_state() -> BoardState:
    state = BoardState()
    state.loops["loop-open"] = loop_row("loop-open").__replace__(
        name="Checkout", key="SH001", goal="Pay with one click.", stage="in_progress"
    )
    state.loops["loop-done"] = loop_row("loop-done", completed_at=NOW).__replace__(
        name="Old work", key="SH000", stage="completed"
    )
    state.loops["loop-cancelled"] = loop_row("loop-cancelled").__replace__(
        name="Dropped", key="SH002", stage="cancelled"
    )
    return state


def world(settings: Settings, *, roles: bool = True, unreadable: bool = False) -> World:
    state = registry(roles=roles)
    store = registry_unit_of_work(state)
    boards = {
        PROJECT: FakeBoardUnitOfWork(project_state(), databases=(PROJECT,)),
        BILLING: FakeBoardUnitOfWork(
            BoardState(), databases=(BILLING,), unavailable=(BILLING,) if unreadable else ()
        ),
        GLOBAL: FakeBoardUnitOfWork(BoardState(), databases=(GLOBAL,)),
    }
    store_of_boards = Boards(boards)
    work = BoardWorkService(
        FakeRegistryUnitOfWork(state), clock=lambda: datetime(2026, 12, 2, 9, tzinfo=UTC)
    )
    overview = OrganisationOverviewService(store, store_of_boards, work)
    agents = ScriptedAgents()
    ids = Ids()
    engine = Orchestrator(
        UNIT_SETTINGS,
        store_of_boards,
        store,
        call_completion=agents,
        clock=clock_at(NOW),
        new_id=ids,
        monotonic=lambda: 0.0,
        overview=overview.read,
    )
    checks = FakeBoardChecks()
    # As the composition root builds them: a round is a write in the thread, checked against the
    # same reading of the boards as every other write, and the run service comes first.
    reach = WriteReach(work)
    events = EventService(checks, store_of_boards, clock=clock_at(NOW))
    runs = RunService(
        RunSettings(),
        checks,
        engine,
        store_of_boards,
        events,
        write_reach=reach,
        standing=lambda _actor, _scope: True,
        clock=clock_at(NOW),
        new_id=ids,
    )
    # Nothing executes a background round in a unit test: a test runs the round itself.
    runs.shutdown()
    discussions = DiscussionService(
        checks,
        AgentService(settings, store),
        store_of_boards,
        store,
        runs=runs,
        events=events,
        overview=overview.read,
        reach=reach,
        clock=clock_at(NOW),
        new_id=ids,
    )
    return World(state, boards, agents, work, engine, runs, discussions)


def ask(w: World, **extra: object) -> DiscussionEntry:
    payload = DiscussionCreate.model_validate(
        {
            "title": "Who owns the payment API?",
            "goal": "Two projects call it. Who decides changes?",
            "human_goal": "Two projects call it. Who decides changes?",
            "mode": "manual",
            "participant_ids": [],
            **extra,
        }
    )
    return w.discussions.create(OPENER, GLOBAL, payload)


# --- the briefing ---------------------------------------------------------------------------------


OVERVIEW = OrganisationOverview(
    boards=(
        BoardLine(
            id=PROJECT,
            name="Shop",
            description="The web shop\n  and its checkout.",
            status="active",
            loops=(LoopLine(key="SH001", name="Checkout", goal="Pay fast.", stage="in_progress"),),
            workers=("Claude", "Codex"),
        ),
        BoardLine(
            id=BILLING,
            name="Billing",
            description="",
            status="maintenance",
            loops=None,
            workers=(),
        ),
    ),
    repositories=(
        RepositoryLine(
            id="repo-api",
            name="shop-api",
            url="https://github.com/example/shop-api",
            boards=("Shop",),
        ),
    ),
    window_days=14,
)


def test_the_briefing_names_boards_loops_keys_and_repositories() -> None:
    text = organisation_briefing(OVERVIEW, "Who owns the payment API?")
    assert "Who owns the payment API?" in text
    assert f"- Board Shop (board id {PROJECT})" in text
    # A description is one line, whatever its line breaks.
    assert "About: The web shop and its checkout." in text
    assert "SH001 Checkout [in_progress]: Pay fast." in text
    assert "Keys that worked here recently: Claude, Codex" in text
    assert "in the last 14 days" in text
    assert f"- Board Billing (board id {BILLING}, maintenance)" in text
    assert "Open Loops: could not be read now" in text
    assert "- shop-api: https://github.com/example/shop-api (linked to Shop)" in text
    assert "their code is not read here" in text


def test_the_briefing_says_when_there_is_nothing_to_show() -> None:
    empty = OrganisationOverview(boards=(), repositories=(), window_days=7)
    text = organisation_briefing(empty, "Anyone?")
    assert "No project board exists yet." in text
    assert "No repository is registered." in text


def test_the_briefing_keeps_to_its_cap_and_says_what_it_left_out() -> None:
    many = OrganisationOverview(
        boards=tuple(
            BoardLine(
                id=f"board-{n}",
                name=f"Board {n}",
                description="x" * 200,
                status="active",
                loops=(),
                workers=(),
            )
            for n in range(200)
        ),
        repositories=(),
        window_days=14,
    )
    full = organisation_briefing(many, "Q", limit=1_000_000)
    assert len(full) > 2_000
    cut = organisation_briefing(many, "Q", limit=2_000)
    assert len(cut) <= 2_000
    assert cut.splitlines()[-1].startswith("(The overview is cut here: ")
    assert full.startswith(cut.rsplit("\n", 1)[0])
    assert organisation_briefing(many, "Q") == organisation_briefing(many, "Q")
    assert len(organisation_briefing(many, "Q")) <= 16_000


# --- the overview, read -----------------------------------------------------------------------


def test_the_overview_reads_project_boards_open_loops_repositories_and_who_worked_where(
    settings: Settings,
) -> None:
    w = world(settings)
    w.work.record(actor_id="key-codex", board_id=PROJECT)
    w.work.record(actor_id="key-codex", board_id=GLOBAL)
    read = OrganisationOverviewService(
        registry_unit_of_work(w.registry), Boards(w.boards), w.work
    ).read()
    # The archived board and the global one are left out; the rest by name.
    assert [board.name for board in read.boards] == ["Billing", "Shop"]
    shop = read.boards[1]
    assert shop.description == "The web shop\nand its checkout."
    assert shop.loops == (
        LoopLine(key="SH001", name="Checkout", goal="Pay with one click.", stage="in_progress"),
    )
    assert shop.workers == ("Codex",)
    assert read.boards[0].loops == ()
    assert read.repositories == (
        RepositoryLine(
            id="repo-docs", name="docs", url="https://github.com/example/docs", boards=()
        ),
        RepositoryLine(
            id="repo-api",
            name="shop-api",
            url="https://github.com/example/shop-api",
            boards=("Billing", "Shop"),
        ),
    )
    assert read.window_days == 14


def test_a_board_that_cannot_be_read_is_named_without_its_loops(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    w = world(settings, unreadable=True)
    with caplog.at_level(logging.WARNING, logger="tralala.organisation"):
        read = OrganisationOverviewService(
            registry_unit_of_work(w.registry), Boards(w.boards), w.work
        ).read()
    assert [(board.name, board.loops is None) for board in read.boards] == [
        ("Billing", True),
        ("Shop", False),
    ]
    assert events(caplog.records) == [
        {
            "event": "organisation_overview_board_unreadable",
            "board_id": BILLING,
            "error": "ServiceUnavailable",
        }
    ]


# --- opening a global thread ----------------------------------------------------------------------


def test_a_global_thread_starts_a_round_with_the_organisation_roles(settings: Settings) -> None:
    w = world(settings)
    created = ask(w)
    thread_id = str(created["id"])
    state = w.boards[GLOBAL].state
    # Every enabled organisation role takes part; the board role and the disabled one do not.
    assert sorted(p.participant_id for p in state.participants) == ["agent-arch", "agent-coord"]
    # Their round started in the background, as the opener, with the round's settings.
    (run,) = state.runs.values()
    assert (run.discussion_id, run.status, run.rounds_requested) == (thread_id, "running", 1)
    assert run.started_by_actor_id == "key-claude"
    assert created.get("roles") == roles_view(2, run, 0)
    assert created.get("roles") == {
        "state": "answering",
        "reason": None,
        "message": "The organisation's roles are answering.",
    }


def test_the_roles_prompt_carries_the_overview_in_place_of_the_board(settings: Settings) -> None:
    w = world(settings)
    thread_id = str(ask(w)["id"])
    (run,) = w.boards[GLOBAL].state.runs.values()
    w.agents.scripts = {
        "agent-coord": [answer("Billing owns it.", "yes", guidance="Ask the billing team.")],
        "agent-arch": [answer("Both call shop-api.", "yes", guidance="Ask the shop team.")],
    }
    w.engine.run_round(
        GLOBAL, discussion_id=thread_id, run_id=run.id, round_number=1, token_budget=None
    )
    assert w.agents.calls == ["agent-arch", "agent-coord"]
    prompt = str(w.agents.prompts[0])
    assert "Global thread: a question that belongs to no single project" in prompt
    assert "Who owns the payment API?" in prompt
    assert "SH001 Checkout [in_progress]: Pay with one click." in prompt
    assert "shop-api: https://github.com/example/shop-api (linked to Billing, Shop)" in prompt
    assert "Board description" not in prompt


def test_a_caller_with_its_own_agents_and_round_starts_no_second_one(settings: Settings) -> None:
    """ask_agents names its agents and starts its own round, so the thread keeps the agents it
    named and the round it starts is the only one."""
    w = world(settings)
    payload = DiscussionCreate.model_validate(
        {
            "title": "Who owns the payment API?",
            "goal": "Two projects call it.",
            "human_goal": "Two projects call it.",
            "mode": "roundtable",
            "participant_ids": ["agent-coord"],
        }
    )
    created = w.discussions.create(OPENER, GLOBAL, payload, start_roles=False)
    state = w.boards[GLOBAL].state
    assert [p.participant_id for p in state.participants] == ["agent-coord"]
    assert state.runs == {}
    w.runs.start(OPENER, GLOBAL, discussion_id=str(created["id"]), rounds=1, background=True)
    assert len(state.runs) == 1


def test_a_thread_on_a_project_board_starts_no_round(settings: Settings) -> None:
    w = world(settings)
    payload = DiscussionCreate.model_validate(
        {
            "title": "Status",
            "goal": "Anyone on checkout?",
            "human_goal": "Anyone on checkout?",
            "mode": "manual",
            "participant_ids": [],
        }
    )
    created = w.discussions.create(OPENER, PROJECT, payload)
    assert "roles" not in created
    assert w.boards[PROJECT].state.runs == {}
    assert w.boards[PROJECT].state.participants == []


def test_without_an_organisation_role_the_thread_says_so_and_stays_open(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    w = world(settings, roles=False)
    with caplog.at_level(logging.INFO, logger="tralala.discussions"):
        created = ask(w)
    assert created.get("roles") == no_roles()
    assert created["status"] == "open"
    assert w.boards[GLOBAL].state.runs == {}
    thread_id = str(created["id"])
    listed = w.discussions.list(GLOBAL, DiscussionFilters(), limit=50, reader=OPENER)
    assert [entry.get("roles") for entry in listed] == [no_roles()]
    assert events(caplog.records) == [
        {"event": "global_thread_without_roles", "board_id": GLOBAL, "discussion_id": thread_id}
    ]


def test_a_round_whose_calls_all_fail_says_why(settings: Settings) -> None:
    w = world(settings)
    without_a_round(w)  # opened without a start, then asked inline as a person would
    thread_id = str(ask(w)["id"])
    assert w.discussions.get(GLOBAL, discussion_id=thread_id, reader=OPENER).get("roles") == {
        "state": "not_started",
        "reason": None,
        "message": "The organisation's roles take part but no round has run.",
    }
    w.runs.start(OPENER, GLOBAL, discussion_id=thread_id, rounds=1, background=False)
    (run,) = w.boards[GLOBAL].state.runs.values()
    assert (run.status, run.stop_reason) == ("failed", "all_participants_failed")
    assert run.error == "Architect: could_not_connect; Coordinator: could_not_connect"
    roles = w.discussions.get(GLOBAL, discussion_id=thread_id, reader=OPENER).get("roles")
    assert roles == {
        "state": "failed",
        "reason": "Architect: could_not_connect; Coordinator: could_not_connect",
        "message": "The organisation's roles could not answer. The thread stays open for "
        "everyone.",
    }
    assert w.discussions.get(GLOBAL, discussion_id=thread_id, reader=OPENER)[
        "status"
    ] == "discussing"


def test_a_round_with_an_answer_says_the_roles_answered(settings: Settings) -> None:
    w = world(settings)
    without_a_round(w)
    thread_id = str(ask(w)["id"])
    w.agents.scripts = {
        "agent-arch": [answer("Both call shop-api.", "yes", guidance="Ask the shop team.")],
        "agent-coord": [answer("Billing owns it.", "yes", guidance="Ask the billing team.")],
    }
    w.runs.start(OPENER, GLOBAL, discussion_id=thread_id, rounds=1, background=False)
    assert w.discussions.get(GLOBAL, discussion_id=thread_id, reader=OPENER).get("roles") == {
        "state": "answered",
        "reason": None,
        "message": "The organisation's roles answered.",
    }


def test_a_role_that_cannot_be_reached_says_so_under_its_name_and_fails_the_run(
    settings: Settings,
) -> None:
    w = world(settings)
    without_a_round(w)
    thread_id = str(ask(w)["id"])
    # The Coordinator has no script: its provider cannot be reached.
    w.agents.scripts = {
        "agent-arch": [answer("Both call shop-api.", "yes", guidance="Ask the shop team.")]
    }
    w.runs.start(OPENER, GLOBAL, discussion_id=thread_id, rounds=1, background=False)
    (run,) = w.boards[GLOBAL].state.runs.values()
    assert (run.status, run.stop_reason, run.error) == (
        "failed",
        "participant_failed",
        "Coordinator: could_not_connect",
    )
    detail = w.discussions.get(GLOBAL, discussion_id=thread_id, reader=OPENER)
    messages = [
        (m["author_name"], m["status"], m["content"], m["answer"] is None)
        for m in detail_rows(detail, "messages")
    ]
    assert messages == [
        ("Claude", "posted", "Two projects call it. Who decides changes?", True),
        ("Architect", "posted", "Both call shop-api.", False),
        (
            "Coordinator",
            "failed",
            "Coordinator could not answer: its provider could not be reached.",
            True,
        ),
    ]
    # The Architect's answer stands; the Coordinator has no position and reads as not answered.
    assert [p["participant"] for p in detail_rows(detail, "positions")] == ["Architect"]
    synthesis = detail.get("synthesis")
    assert isinstance(synthesis, dict)
    assert synthesis["missing"] == ["Coordinator"]
    assert detail.get("roles") == {
        "state": "answered",
        "reason": "Coordinator: could_not_connect",
        "message": "The organisation's roles answered. Some could not; the thread says which.",
    }
    # The run counts as failed for whoever started it.
    with w.boards[GLOBAL].reader(GLOBAL) as repos:
        (notice,) = repos.reads.notices(thread_reader(OPENER), limit=10, reach=UNROUTED)
        # Only the Architect's answer counts: not the opening key's question, not the entry.
        assert repos.messages.agent_answers(thread_id) == 1
    assert notice.run_failed is True


def _is_row(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def detail_rows(detail: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
    value = detail[key]
    assert _is_list(value)
    rows = [row for row in value if _is_row(row)]
    assert len(rows) == len(value)
    return rows


class RefusingRuns(RunService):
    """A run service whose start is refused, as a board under repair refuses it: a thread then
    opens without its round."""

    def start(
        self,
        actor: ActorContext,
        board_id: str,
        *,
        discussion_id: str,
        rounds: int | None = None,
        autonomous: bool = False,
        token_budget: int | None = None,
        time_budget_seconds: int | None = None,
        background: bool | None = None,
    ) -> RunSummary:
        del actor, board_id, discussion_id, rounds, autonomous
        del token_budget, time_budget_seconds, background
        raise ServiceUnavailable("Board is being repaired", code="board_schema_outdated")


def without_a_round(w: World) -> None:
    """The threads the world opens from here on start no round of their own (the start is
    refused), so a test runs the round itself through ``w.runs``."""
    refusing = RefusingRuns(
        RunSettings(),
        FakeBoardChecks(),
        w.engine,
        Boards(w.boards),
        write_reach=w.discussions.reach,
        standing=lambda _actor, _scope: True,
    )
    refusing.shutdown()
    w.discussions.runs = refusing


def test_a_start_that_is_refused_never_fails_the_question(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    w = world(settings)
    without_a_round(w)
    with caplog.at_level(logging.WARNING, logger="tralala.discussions"):
        created = ask(w)
    assert created.get("roles") == {
        "state": "not_started",
        "reason": "board_schema_outdated",
        "message": "The organisation's roles take part but no round has run.",
    }
    assert created["status"] == "open"
    assert events(caplog.records) == [
        {
            "event": "global_thread_roles_not_started",
            "board_id": GLOBAL,
            "discussion_id": str(created["id"]),
            "error": "ServiceUnavailable",
        }
    ]


# --- where the roles stand ------------------------------------------------------------------------


def test_roles_view_reads_each_state_from_the_thread() -> None:
    assert roles_view(0, None, 0)["state"] == "no_roles"
    assert roles_view(2, None, 0)["state"] == "not_started"
    assert roles_view(2, run_row(), 0)["state"] == "answering"
    assert roles_view(2, run_row(status="paused"), 0)["state"] == "answering"
    done = run_row(status="completed").__replace__(stop_reason="rounds_completed")
    assert roles_view(2, done, 1)["state"] == "answered"
    # A run that ended without one answer failed, with why it stopped.
    assert roles_view(2, done, 0) == {
        "state": "failed",
        "reason": "rounds_completed",
        "message": "The organisation's roles could not answer. The thread stays open for "
        "everyone.",
    }
    crashed = run_row(status="failed").__replace__(stop_reason="error", error="worker_crashed")
    assert roles_view(2, crashed, 3)["reason"] == "worker_crashed"


# --- who may be asked on the global board -------------------------------------------------------


def test_the_global_board_asks_organisation_profiles_and_a_project_board_board_profiles(
    settings: Settings,
) -> None:
    service = AgentService(settings, registry_unit_of_work(registry()))
    assert [entry["id"] for entry in service.askable_agents(GLOBAL)] == [
        "agent-arch",
        "agent-coord",
    ]
    assert [entry["id"] for entry in service.askable_agents(PROJECT)] == ["agent-lead"]


def test_a_run_that_failed_with_some_roles_reads_answered_only_when_a_role_answered() -> None:
    run = run_row(status="failed").__replace__(
        stop_reason="participant_failed", error="Coordinator: unreachable"
    )
    assert roles_view(2, run, 1)["state"] == "answered"
    assert roles_view(2, run, 0) == {
        "state": "failed",
        "reason": "Coordinator: could_not_connect",
        "message": "The organisation's roles could not answer. The thread stays open for everyone.",
    }


def test_a_thread_with_only_a_key_s_messages_has_no_agent_answer(settings: Settings) -> None:
    """A key writes as an agent too; its question and its comment are no answer of the roles."""
    w = world(settings)
    without_a_round(w)
    thread_id = str(ask(w)["id"])
    w.discussions.add_message(
        OPENER,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(
            content="Anyone? BitNomad waits.",
            human_content="Anyone available to answer?",
        ),
    )
    state = w.boards[GLOBAL].state
    state.runs["run-1"] = run_row(status="completed").__replace__(discussion_id=thread_id)
    with w.boards[GLOBAL].reader(GLOBAL) as repos:
        assert repos.messages.agent_answers(thread_id) == 0
    roles = w.discussions.get(GLOBAL, discussion_id=thread_id, reader=OPENER).get("roles")
    assert isinstance(roles, dict)
    assert roles["state"] == "failed"
