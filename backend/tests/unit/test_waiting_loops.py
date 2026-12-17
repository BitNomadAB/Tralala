"""What waits for a person across the boards, on the fakes: the Loops whose next step is a
person's decision, and those whose POC decisions or missing things call a person, each read by the
rule ``loop_summaries`` answers a worker with, every board opened once with the same statements
however many Loops it holds, and only the boards in use."""

from __future__ import annotations

from collections.abc import Callable, Collection, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeIs

import pytest

from app.core.config import Settings
from app.core.context import SCOPES, ActorContext
from app.core.errors import Forbidden
from app.db.generated.board import CardsRow, LoopsRow
from app.repositories.board import BoardRepositories
from app.schemas.loops import LoopSummaryOut, LoopTicketCountsOut
from app.schemas.poc_decisions import PocCountsOut
from app.schemas.waiting_loops import BoardLoopsOut, WaitingLoopOut, WaitingLoopsOut
from app.services.agent_tools import loop_summaries
from app.services.agent_tools_loops import LoopSummaryRow, LoopTicketCounts
from app.services.cards import CardService
from app.services.lists import ListService
from app.services.loop_plans import LoopPlanService
from app.services.loops import LoopService
from app.services.poc_decision_rules import PocCounts
from app.services.poc_decisions import PocDecisionService
from app.services.waiting_loops import BoardLoops, WaitingLoop, WaitingLoops, WaitingLoopService
from tests.unit.fakes.board import (
    CREATED,
    BoardState,
    FakeBoardChecks,
    FakeBoardRepositories,
    FakeBoardUnitOfWork,
    card_row,
    document_row,
    list_row,
    loop_row,
    phase_row,
    plan_item_row,
    plan_row,
)
from tests.unit.fakes.poc_decisions import FakePocDecisionRepository
from tests.unit.fakes.registry import (
    FakeRegistryUnitOfWork,
    RegistryState,
    board_row,
    registry_unit_of_work,
)
from tests.unit.test_discussion_inbox import Boards
from tests.unit.test_poc_decision_rules import poc_row

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
ADA = ActorContext(
    actor_id="actor-ada", actor_type="user", actor_name="Ada", scopes=frozenset(SCOPES)
)
STRICT = "00000000-0000-4000-8000-00000000000a"
FAST = "00000000-0000-4000-8000-00000000000b"
SHELF = "00000000-0000-4000-8000-00000000000c"


def uid(n: int) -> str:
    """A Loop's id as its row has it, a UUID: the address of a decision is built from it."""
    return f"00000000-0000-4000-8000-{n:012d}"


def loop(n: int, stage: str) -> LoopsRow:
    return loop_row(uid(n), stage=stage).__replace__(sequence=n, key=f"L-{n}", name=f"Loop {n}")


def ticket(card_id: str, loop_id: str, *, done: bool = False, waits: str = "nothing") -> CardsRow:
    """A Ticket added by hand, in the Loop's one column."""
    return card_row(card_id, f"col-{loop_id}", loop_id).__replace__(
        kind="manual", completed_at=CREATED if done else None, waiting_for=waits
    )


def board_state(loops: list[LoopsRow], cards: list[CardsRow]) -> BoardState:
    """The Loops given, each with one column, and the Tickets given."""
    state = BoardState()
    state.loops = {row.id: row for row in loops}
    state.lists = {f"col-{row.id}": list_row(f"col-{row.id}", row.id, 512) for row in loops}
    state.cards = {card.id: card for card in cards}
    return state


def strict_board() -> BoardState:
    """A strict board: an analysis to approve, a Ticket waiting for an answer, a Loop without a
    plan whose work is done (with a POC decision due), one whose Ticket is ready while something
    is missing from a person, and a draft."""
    review, asks, closing, working, draft = (
        loop(1, "analysis_review"),
        loop(2, "in_progress"),
        loop(3, "in_progress"),
        loop(4, "in_progress"),
        loop(5, "draft"),
    )
    state = board_state(
        [review, asks, closing, working, draft],
        [
            ticket("c-asks", asks.id, waits="decision"),
            ticket("c-closing", closing.id, done=True),
            ticket("c-working", working.id),
        ],
    )
    state.documents = [
        document_row("i1", review.id, "info", content="Why"),
        document_row("a1", review.id, "analysis_ai", status="ready_for_review", info="i1"),
    ]
    state.poc_decisions = [
        poc_row(1).__replace__(loop_id=closing.id),
        poc_row(2, kind="missing").__replace__(id="poc-m", loop_id=working.id),
    ]
    return state


def fast_board() -> BoardState:
    """A Fasttrack board whose one Loop is done with a POC decision due: the decision stays quiet
    there, so only the Loop's close waits."""
    done = loop(11, "in_progress")
    state = board_state([done], [ticket("c-done", done.id, done=True)])
    state.poc_decisions = [poc_row(1).__replace__(id="poc-f", loop_id=done.id)]
    return state


class Opened(Boards):
    """The boards, counting each reader opened on one."""

    def __init__(self, stores: dict[str, FakeBoardUnitOfWork]) -> None:
        super().__init__(stores)
        self.opened: list[str] = []

    @contextmanager
    def reader(self, board_id: str) -> Generator[BoardRepositories]:
        self.opened.append(board_id)
        with super().reader(board_id) as repos:
            yield repos


@dataclass(frozen=True, slots=True)
class World:
    service: WaitingLoopService
    boards: Opened
    registry: RegistryState


def world(settings: Settings, boards: Mapping[str, tuple[str, str, BoardState]]) -> World:
    """The boards given by id, each with its status, workflow mode and database."""
    registry = RegistryState()
    for board_id, (status, mode, _) in boards.items():
        registry.boards[board_id] = board_row(
            board_id, name=f"Board {board_id[-1]}", status=status, workflow_mode=mode
        )
    stores = Opened(
        {
            board_id: FakeBoardUnitOfWork(state, databases=(board_id,))
            for board_id, (_, _, state) in boards.items()
        }
    )
    service = WaitingLoopService(settings, registry_unit_of_work(registry), stores)
    return World(service, stores, registry)


def two_boards(settings: Settings) -> World:
    return world(
        settings,
        {
            STRICT: ("active", "strict", strict_board()),
            FAST: ("active", "fasttrack", fast_board()),
        },
    )


def waiting(answer: WaitingLoops) -> list[tuple[str, str, str, str]]:
    return [
        (row["board_id"], row["loop"]["key"], row["kind"], row["action"]) for row in answer["items"]
    ]


# --- the rows ------------------------------------------------------------------------------------


def test_each_loop_that_waits_for_a_person_names_the_action(settings: Settings) -> None:
    answer = two_boards(settings).service.waiting(ADA)
    assert waiting(answer) == [
        (STRICT, "L-1", "next", "approve_analysis"),
        (STRICT, "L-2", "next", "clear_wait"),
        (STRICT, "L-3", "next", "close_loop"),
        (STRICT, "L-3", "poc", "review_decisions"),
        (STRICT, "L-4", "poc", "review_decisions"),
        (FAST, "L-11", "next", "close_loop"),
    ]
    assert answer["total"] == 6
    first = answer["items"][0]
    assert (first["board_name"], first["workflow_mode"]) == ("Board a", "strict")


def test_each_board_in_use_counts_its_open_loops_and_those_a_person_decides(
    settings: Settings,
) -> None:
    answer = two_boards(settings).service.waiting(ADA)
    assert answer["boards"] == [
        {"board_id": STRICT, "open": 5, "waiting": 3},
        {"board_id": FAST, "open": 1, "waiting": 1},
    ]
    assert answer["unreadable"] == []


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def summaries(settings: Settings, board_id: str, state: BoardState, mode: str) -> list[object]:
    """``loop_summaries`` as a worker reads the board, on the real services."""
    checks = FakeBoardChecks(workflow_modes={board_id: mode})
    store = FakeBoardUnitOfWork(state, databases=(board_id,))
    plans = LoopPlanService(clock=lambda: NOW)
    registry = FakeRegistryUnitOfWork(RegistryState())
    cards = CardService(settings, checks, store, registry, plans=plans, clock=lambda: NOW)

    @dataclass(frozen=True, slots=True)
    class Root:
        loop: LoopService
        list: ListService
        card: CardService
        settings: Settings
        poc_decisions: PocDecisionService

    root = Root(
        loop=LoopService(settings, checks, store, plans=plans, tickets=cards, clock=lambda: NOW),
        list=ListService(checks, store),
        card=cards,
        settings=settings,
        poc_decisions=PocDecisionService(checks, store, cards, plans=plans, clock=lambda: NOW),
    )
    rows = loop_summaries(root, ADA, {"board_id": board_id})["loops"]
    assert _is_list(rows)
    return rows


def test_each_row_carries_the_loop_summary_a_worker_reads(settings: Settings) -> None:
    answer = two_boards(settings).service.waiting(ADA)
    by_board = {
        STRICT: summaries(settings, STRICT, strict_board(), "strict"),
        FAST: summaries(settings, FAST, fast_board(), "fasttrack"),
    }
    for row in answer["items"]:
        assert row["loop"] in by_board[row["board_id"]]


def planned_board(loops: int) -> BoardState:
    """``loops`` Loops in delivery, each with a plan of one Phase and two Tickets, one done."""
    rows = [loop(n, "in_progress").__replace__(current_plan_id=f"plan-{n}") for n in range(loops)]
    state = board_state(rows, [])
    for n, row in enumerate(rows):
        state.plans[f"plan-{n}"] = plan_row(f"plan-{n}", row.id)
        state.phases[f"ph-{n}"] = phase_row(f"ph-{n}", row.id, f"plan-{n}", 1)
        for m in (1, 2):
            item = f"item-{n}-{m}"
            state.plan_items[item] = plan_item_row(item, row.id, f"plan-{n}", f"ph-{n}")
            card = card_row(f"card-{n}-{m}", f"col-{row.id}", row.id, plan_item_id=item)
            state.cards[card.id] = card.__replace__(
                kind="ticket", completed_at=CREATED if m == 1 else None
            )
    return state


def recorded(calls: list[str], name: str, method: Callable[..., object]) -> Callable[..., object]:
    def call(*args: object, **kwargs: object) -> object:
        calls.append(name)
        return method(*args, **kwargs)

    return call


def count_repository_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every call of a fake repository's public method from now on, by class and method: what a
    SQL repository would send as a statement."""
    calls: list[str] = []
    sample = FakeBoardRepositories(BoardState())
    attributes: list[object] = list(vars(sample).values())
    repositories = {type(value) for value in attributes}
    for repository in repositories:
        if not repository.__name__.endswith("Repository"):
            continue
        for name, method in list(vars(repository).items()):
            if name.startswith("_") or isinstance(method, staticmethod | classmethod):
                continue
            if callable(method):
                label = f"{repository.__name__}.{name}"
                monkeypatch.setattr(repository, name, recorded(calls, label, method))
    return calls


def test_each_board_is_opened_once_with_the_same_statements_however_many_loops(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    small = world(settings, {STRICT: ("active", "strict", planned_board(1))})
    large = world(settings, {STRICT: ("active", "strict", planned_board(6))})
    calls = count_repository_calls(monkeypatch)

    small.service.waiting(ADA)
    one_loop = sorted(calls)
    calls.clear()
    answer = large.service.waiting(ADA)
    six_loops = sorted(calls)

    assert answer["boards"] == [{"board_id": STRICT, "open": 6, "waiting": 0}]
    assert (small.boards.opened, large.boards.opened) == ([STRICT], [STRICT])
    assert one_loop == six_loops
    assert len(one_loop) <= 16


def test_only_the_poc_decisions_of_the_open_loops_are_read(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A completed Loop is not listed, so its records are never read, however many it holds.
    state = fast_board()
    finished = loop(12, "completed").__replace__(completed_at=CREATED)
    state.loops[finished.id] = finished
    state.poc_decisions.append(poc_row(2).__replace__(id="poc-old", loop_id=finished.id))
    asked: list[list[str]] = []
    marks = FakePocDecisionRepository.marks

    def noted(repository: FakePocDecisionRepository, loop_ids: Collection[str]) -> object:
        asked.append(sorted(loop_ids))
        return marks(repository, loop_ids)

    monkeypatch.setattr(FakePocDecisionRepository, "marks", noted)
    answer = world(settings, {FAST: ("active", "fasttrack", state)}).service.waiting(ADA)
    assert asked == [[uid(11)]]
    assert waiting(answer) == [(FAST, "L-11", "next", "close_loop")]


# --- what the reader may see ---------------------------------------------------------------------


def test_an_archived_board_is_neither_listed_nor_counted(settings: Settings) -> None:
    w = world(
        settings,
        {
            STRICT: ("active", "strict", strict_board()),
            SHELF: ("archived", "strict", fast_board()),
        },
    )
    answer = w.service.waiting(ADA)
    assert {row["board_id"] for row in answer["items"]} == {STRICT}
    assert answer["total"] == 5
    assert [entry["board_id"] for entry in answer["boards"]] == [STRICT]
    # Nothing is decided on an archived board, so its database is never opened.
    assert w.boards.opened == [STRICT]


def test_the_global_board_is_no_project_and_is_left_out(settings: Settings) -> None:
    w = two_boards(settings)
    w.registry.boards[FAST] = w.registry.boards[FAST].__replace__(is_global=1)
    answer = w.service.waiting(ADA)
    assert {row["board_id"] for row in answer["items"]} == {STRICT}
    assert [entry["board_id"] for entry in answer["boards"]] == [STRICT]


def test_a_board_that_cannot_be_read_now_is_named_and_not_counted(settings: Settings) -> None:
    w = two_boards(settings)
    w.boards.stores[FAST] = FakeBoardUnitOfWork(
        fast_board(), databases=(FAST,), unavailable=(FAST,)
    )
    answer = w.service.waiting(ADA)
    assert {row["board_id"] for row in answer["items"]} == {STRICT}
    assert answer["total"] == 5
    assert answer["unreadable"] == [FAST]


@pytest.mark.parametrize("missing", ["boards:read", "loops:read"])
def test_a_reader_without_both_read_scopes_gets_no_row_and_no_count(
    settings: Settings, missing: str
) -> None:
    w = two_boards(settings)
    reader = ActorContext(
        actor_id="agent-1",
        actor_type="agent",
        actor_name="Reader",
        scopes=frozenset(SCOPES) - {missing},
    )
    with pytest.raises(Forbidden):
        w.service.waiting(reader)
    assert w.boards.opened == []


def test_the_declared_answer_names_exactly_the_fields_the_service_builds() -> None:
    pairs: list[tuple[set[str], frozenset[str]]] = [
        (set(WaitingLoopsOut.model_fields), WaitingLoops.__required_keys__),
        (set(WaitingLoopOut.model_fields), WaitingLoop.__required_keys__),
        (set(BoardLoopsOut.model_fields), BoardLoops.__required_keys__),
        (set(LoopSummaryOut.model_fields), LoopSummaryRow.__required_keys__),
        (set(LoopTicketCountsOut.model_fields), LoopTicketCounts.__required_keys__),
        (set(PocCountsOut.model_fields), PocCounts.__required_keys__),
    ]
    for declared, built in pairs:
        assert declared == built
