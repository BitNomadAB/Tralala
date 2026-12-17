"""A Loop's review column and the returns of a Ticket's work (revision 0032) on the fakes: which
column a new Loop marks, the one marked active column per Loop the schema holds, and the open
return per Ticket."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.core.config import Settings
from app.core.context import ActorContext
from app.db.generated.board import TicketReturnsRow
from app.repositories.errors import ConstraintViolationError
from app.schemas.loops import LoopCreate
from app.services.cards import CardService
from app.services.lists import ListService
from app.services.loops import LoopService
from app.services.ticket_completion import is_review_name, review_index
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import (
    BOARD_ID,
    CREATED,
    BoardState,
    FakeBoardChecks,
    FakeBoardRepositories,
    FakeBoardUnitOfWork,
    card_row,
    list_row,
    loop_row,
)
from tests.unit.fakes.plans import FakePlanViews, plan_views
from tests.unit.fakes.registry import ConstraintError, FakeRegistryUnitOfWork, RegistryState

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
STAMP = "2026-12-14T10:00:00Z"
LOOP = "loop-a"
HUMAN = ActorContext(
    actor_id="actor-1",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"loops:read", "loops:write", "cards:read", "cards:write"}),
)


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"new-{self.issued}"


def loop_service(settings: Settings, state: BoardState) -> LoopService:
    store = FakeBoardUnitOfWork(state)
    checks = FakeBoardChecks()
    views = plan_views(FakePlanViews())
    ids = Ids()
    cards = CardService(
        settings,
        checks,
        store,
        FakeRegistryUnitOfWork(RegistryState()),
        plans=views,
        clock=lambda: NOW,
        new_id=ids,
    )
    return LoopService(
        settings, checks, store, plans=views, tickets=cards, clock=lambda: NOW, new_id=ids
    )


def marked(state: BoardState) -> list[str]:
    return [row.name for row in state.lists.values() if row.is_review == 1]


# --- a new Loop ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Review", True), ("  review ", True), ("REVIEW", True), ("Reviewed", False), ("Done", False)],
)
def test_a_column_is_named_review_trimmed_and_in_any_case(name: str, expected: bool) -> None:
    assert is_review_name(name) is expected


def test_the_review_column_is_the_one_named_review_and_none_without_one_or_with_two() -> None:
    assert review_index(["Backlog", "Todo", "In Progress", "Review", "Done"]) == 3
    assert review_index(["Backlog", "Done"]) is None
    assert review_index(["Review", " review "]) is None


def test_a_loop_with_the_default_columns_marks_review_and_nothing_else(settings: Settings) -> None:
    state = BoardState()
    loop_service(settings, state).create(HUMAN, BOARD_ID, LoopCreate(name="Loop"))
    assert "Review" in settings.list_names
    assert marked(state) == ["Review"]
    assert len(state.lists) == len(settings.list_names)


@pytest.mark.parametrize(
    "columns", [["Backlog", "Doing", "Done"], ["Backlog", "Review", "review", "Done"]]
)
def test_a_loop_with_no_or_two_columns_named_review_marks_none(
    settings: Settings, columns: list[str]
) -> None:
    state = BoardState()
    service = loop_service(settings, state)
    service.create(HUMAN, BOARD_ID, LoopCreate(name="Loop", column_names=columns))
    assert marked(state) == []


# --- one marked active column per Loop ----------------------------------------------------------


def review_state() -> BoardState:
    state = BoardState()
    state.loops = {LOOP: loop_row(LOOP), "loop-b": loop_row("loop-b").__replace__(sequence=2)}
    state.lists = {
        "todo": list_row("todo", LOOP, 1024, name="Todo"),
        "review": list_row("review", LOOP, 2048, name="Review", is_review=True),
        "check": list_row("check", LOOP, 3072, name="Check"),
        "other": list_row("other", "loop-b", 1024, name="Review", is_review=True),
    }
    return state


def test_the_fake_holds_at_most_one_active_review_column_per_loop() -> None:
    state = review_state()
    lists = FakeBoardRepositories(state).lists
    review = lists.review_column(LOOP)
    assert review is not None and review.id == "review"
    with pytest.raises(ConstraintViolationError):
        lists.set_review("check", True, now=STAMP)
    with pytest.raises(ConstraintError):
        lists.add(list_row("again", LOOP, 4096, is_review=True))
    # Moving the mark clears the old one first; another Loop's mark is its own.
    lists.set_review("review", False, now=STAMP)
    lists.set_review("check", True, now=STAMP)
    moved = lists.review_column(LOOP)
    assert moved is not None and moved.id == "check" and moved.updated_at == STAMP
    other = lists.review_column("loop-b")
    assert other is not None and other.id == "other"


def test_an_archived_column_keeps_its_mark_and_is_no_longer_the_review_column() -> None:
    state = review_state()
    lists = FakeBoardRepositories(state).lists
    lists.archive("review", now=STAMP)
    assert lists.review_column(LOOP) is None
    assert state.lists["review"].is_review == 1
    lists.set_review("check", True, now=STAMP)
    marked_now = lists.review_column(LOOP)
    assert marked_now is not None and marked_now.id == "check"


def test_restoring_a_marked_column_beside_another_drops_its_own_mark() -> None:
    state = review_state()
    state.lists["review"] = state.lists["review"].__replace__(archived_at=CREATED)
    state.lists["check"] = state.lists["check"].__replace__(is_review=1)
    service = ListService(FakeBoardChecks(), FakeBoardUnitOfWork(state), clock=clock_at(STAMP))
    restored = service.restore(HUMAN, BOARD_ID, loop_id=LOOP, list_id="review")
    assert restored["archived_at"] is None
    assert state.lists["review"].is_review == 0
    assert state.lists["check"].is_review == 1
    assert state.activity[-1].action == "list.restored"
    assert '"review_mark_dropped": true' in state.activity[-1].changes_json


def test_restoring_the_only_marked_column_keeps_its_mark() -> None:
    state = review_state()
    state.lists["review"] = state.lists["review"].__replace__(archived_at=CREATED)
    service = ListService(FakeBoardChecks(), FakeBoardUnitOfWork(state), clock=clock_at(STAMP))
    service.restore(HUMAN, BOARD_ID, loop_id=LOOP, list_id="review")
    review = FakeBoardRepositories(state).lists.review_column(LOOP)
    assert review is not None and review.id == "review"


# --- returns ------------------------------------------------------------------------------------


def returned(return_id: str, *, resolved_at: str | None = None) -> TicketReturnsRow:
    return TicketReturnsRow(
        id=return_id,
        card_id="card-1",
        loop_id=LOOP,
        from_list_id="review",
        reason="The tests do not cover the empty list.",
        actor_id="actor-1",
        actor_name="Ada",
        created_at=STAMP,
        resolved_at=resolved_at,
    )


def returns_state() -> BoardState:
    state = review_state()
    state.cards = {
        "card-1": card_row("card-1", "review", LOOP),
        "card-2": card_row("card-2", "todo", LOOP),
    }
    return state


def test_a_ticket_has_at_most_one_open_return_and_completing_resolves_it() -> None:
    state = returns_state()
    returns = FakeBoardRepositories(state).returns
    assert returns.open_for("card-1") is None
    returns.add(returned("r1"))
    with pytest.raises(ConstraintError):
        returns.add(returned("r2"))
    found = returns.open_for("card-1")
    assert found is not None and found.id == "r1"
    assert set(returns.open_for_cards(["card-1", "card-2"])) == {"card-1"}
    returns.resolve("card-1", now="2026-12-15T10:00:00Z")
    assert returns.open_for("card-1") is None
    returns.add(returned("r2"))
    history = returns.for_card("card-1")
    assert [(row.id, row.resolved_at) for row in history] == [
        ("r1", "2026-12-15T10:00:00Z"),
        ("r2", None),
    ]
    # Resolving a Ticket without an open return changes nothing.
    returns.resolve("card-2", now=STAMP)
    assert returns.open_for_cards(["card-2"]) == {}


def test_a_return_needs_a_reason_and_existing_rows() -> None:
    state = returns_state()
    returns = FakeBoardRepositories(state).returns
    with pytest.raises(ConstraintError):
        returns.add(returned("r1").__replace__(reason="   "))
    with pytest.raises(ConstraintError):
        returns.add(returned("r1").__replace__(reason="x" * 2001))
    with pytest.raises(ConstraintError):
        returns.add(returned("r1").__replace__(card_id="missing"))
    with pytest.raises(ConstraintError):
        returns.add(returned("r1").__replace__(from_list_id="missing"))


def test_a_return_goes_with_its_ticket_and_outlives_its_column() -> None:
    state = returns_state()
    repos = FakeBoardRepositories(state)
    repos.returns.add(returned("r1"))
    repos.lists.delete("review")
    assert state.returns[0].from_list_id is None
    repos.cards.delete("card-1")
    assert state.returns == []
