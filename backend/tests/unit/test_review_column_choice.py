"""Choosing a Loop's review column (``ListService.update`` with ``is_review``) on the fakes: the
mark moves in one transaction, is cleared, never lands on a column named Done or an archived
column, and a read-only Loop refuses it."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest
from pydantic import ValidationError

from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden
from app.repositories.errors import ConstraintViolationError
from app.schemas.lists import ListUpdate
from app.services.lists import REVIEW_COLUMN_INVALID, REVIEW_COLUMN_TAKEN, ListService
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    FakeListRepository,
    list_row,
    loop_row,
)

NOW = "2026-12-14T12:00:00Z"
EARLIER = "2026-12-01T08:00:00Z"
LOOP = "loop-a"
OTHER_LOOP = "loop-b"
PERSON = ActorContext(
    actor_id="actor-1",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"cards:read", "cards:write"}),
)
KEY = ActorContext(
    actor_id="agent-1",
    actor_type="agent",
    actor_name="Worker",
    scopes=frozenset({"cards:read", "cards:write"}),
    credential_id="key-1",
)
READER = ActorContext(
    actor_id="agent-2", actor_type="agent", actor_name="Reader", scopes=frozenset({"cards:read"})
)


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"new-{self.issued}"


@dataclass(slots=True)
class Board:
    state: BoardState
    store: FakeBoardUnitOfWork
    service: ListService

    def marked(self, loop_id: str = LOOP) -> list[str]:
        return sorted(
            row.id
            for row in self.state.lists.values()
            if row.loop_id == loop_id and row.is_review == 1
        )

    def activity(self) -> list[tuple[str, str, object]]:
        return [
            (entry.action, entry.entity_id, json.loads(entry.changes_json))
            for entry in self.state.activity
        ]


def board(**loop: str) -> Board:
    """Backlog, Doing, Review (marked), Done and an archived Old column in ``LOOP``; another Loop
    with its own marked column."""
    state = BoardState()
    state.loops = {LOOP: loop_row(LOOP, **loop), OTHER_LOOP: loop_row(OTHER_LOOP)}
    rows = [
        list_row("backlog", LOOP, 1024, name="Backlog"),
        list_row("doing", LOOP, 2048, name="Doing"),
        list_row("review", LOOP, 3072, name="Review", is_review=True),
        list_row("done", LOOP, 4096, name="Done"),
        list_row("old", LOOP, 512, name="Old", archived_at=EARLIER),
        list_row("theirs", OTHER_LOOP, 1024, name="Check", is_review=True),
    ]
    state.lists = {row.id: row for row in rows}
    store = FakeBoardUnitOfWork(state)
    service = ListService(FakeBoardChecks(), store, clock=clock_at(NOW), new_id=Ids())
    return Board(state, store, service)


def mark(world: Board, list_id: str, value: bool, actor: ActorContext = PERSON) -> object:
    return world.service.update(
        actor, BOARD_ID, loop_id=LOOP, list_id=list_id, payload=ListUpdate(is_review=value)
    )


def test_marking_a_column_clears_the_previous_review_column_in_the_same_transaction() -> None:
    world = board()

    entry = world.service.update(
        PERSON, BOARD_ID, loop_id=LOOP, list_id="doing", payload=ListUpdate(is_review=True)
    )

    assert entry["is_review"] is True
    assert world.marked() == ["doing"]
    assert world.state.lists["review"].updated_at == NOW
    assert world.store.commits == 1
    assert world.activity() == [("list.review_marked", "doing", {"previous_list_id": "review"})]
    # Another Loop's review column is its own.
    assert world.marked(OTHER_LOOP) == ["theirs"]


def test_a_loop_without_a_review_column_gets_one() -> None:
    world = board()
    world.state.lists["review"] = world.state.lists["review"].__replace__(is_review=0)

    mark(world, "backlog", True)

    assert world.marked() == ["backlog"]
    assert world.activity() == [("list.review_marked", "backlog", {"previous_list_id": None})]


def test_clearing_the_mark_leaves_the_loop_without_a_review_column() -> None:
    world = board()

    entry = world.service.update(
        PERSON, BOARD_ID, loop_id=LOOP, list_id="review", payload=ListUpdate(is_review=False)
    )

    assert entry["is_review"] is False
    assert world.marked() == []
    assert world.activity() == [("list.review_cleared", "review", {})]


@pytest.mark.parametrize(("list_id", "value"), [("review", True), ("doing", False)])
def test_marking_what_is_already_so_changes_nothing(list_id: str, value: bool) -> None:
    world = board()
    before = world.state.lists[list_id]

    mark(world, list_id, value)

    assert world.state.lists[list_id] == before
    assert world.marked() == ["review"]
    assert world.activity() == []


@pytest.mark.parametrize(
    "loop",
    [
        {"stage": "completed", "completed_at": EARLIER},
        {"cancelled_at": EARLIER},
        {"archived_at": EARLIER},
    ],
)
def test_a_read_only_loop_refuses_the_mark(loop: dict[str, str]) -> None:
    world = board(**loop)

    for list_id, value in (("doing", True), ("review", False)):
        with pytest.raises(Conflict) as refused:
            mark(world, list_id, value)
        assert refused.value.code == "loop_read_only"

    assert world.marked() == ["review"]
    assert world.state.activity == []


@pytest.mark.parametrize(
    ("list_id", "reason"), [("done", "named_done"), ("old", "archived")]
)
def test_a_column_named_done_or_an_archived_one_is_never_the_review_column(
    list_id: str, reason: str
) -> None:
    world = board()

    with pytest.raises(Conflict) as refused:
        mark(world, list_id, True)

    assert refused.value.code == REVIEW_COLUMN_INVALID
    assert refused.value.details == {"list_id": list_id, "reason": reason}
    assert world.marked() == ["review"]
    assert world.store.rollbacks == 1


def test_a_done_column_is_judged_by_its_name_trimmed_and_in_any_case() -> None:
    world = board()
    world.state.lists["doing"] = world.state.lists["doing"].__replace__(name="  DONE ")

    with pytest.raises(Conflict) as refused:
        mark(world, "doing", True)

    assert refused.value.code == REVIEW_COLUMN_INVALID


def test_renaming_the_review_column_to_done_drops_its_mark() -> None:
    world = board()

    entry = world.service.update(
        PERSON, BOARD_ID, loop_id=LOOP, list_id="review", payload=ListUpdate(name="Done")
    )

    assert (entry["name"], entry["is_review"]) == ("Done", False)
    assert world.marked() == []
    renamed = {"before": "Review", "after": "Done", "review_mark_dropped": True}
    assert world.activity() == [("list.renamed", "review", renamed)]


def test_renaming_to_done_and_keeping_the_mark_is_refused_whole() -> None:
    world = board()

    with pytest.raises(Conflict) as refused:
        world.service.update(
            PERSON,
            BOARD_ID,
            loop_id=LOOP,
            list_id="review",
            payload=ListUpdate(name="Done", is_review=True),
        )

    assert refused.value.code == REVIEW_COLUMN_INVALID
    assert world.state.lists["review"].name == "Review"
    assert world.marked() == ["review"]
    assert world.state.activity == []


def test_a_rename_and_a_mark_in_one_request() -> None:
    world = board()

    entry = world.service.update(
        PERSON,
        BOARD_ID,
        loop_id=LOOP,
        list_id="doing",
        payload=ListUpdate(name="Check", is_review=True),
    )

    assert (entry["name"], entry["is_review"]) == ("Check", True)
    assert [action for action, _, _ in world.activity()] == ["list.renamed", "list.review_marked"]
    assert world.store.commits == 1


def test_a_column_of_another_loop_is_a_loop_mismatch() -> None:
    world = board()

    with pytest.raises(Conflict) as refused:
        mark(world, "theirs", False)

    assert refused.value.code == "loop_mismatch"
    assert world.marked(OTHER_LOOP) == ["theirs"]


def test_the_index_refusing_the_mark_is_a_conflict_and_rolls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = board()
    world.state.lists["review"] = world.state.lists["review"].__replace__(is_review=0)

    def refuse(*_: object, **__: object) -> None:
        raise ConstraintViolationError("ux_lists_review")

    monkeypatch.setattr(FakeListRepository, "set_review", refuse)

    with pytest.raises(Conflict) as refused:
        mark(world, "doing", True)

    assert refused.value.code == REVIEW_COLUMN_TAKEN
    assert refused.value.details == {"loop_id": LOOP, "list_id": "doing"}
    assert world.store.rollbacks == 1
    assert world.state.activity == []


def test_choosing_the_review_column_is_an_ordinary_column_setting() -> None:
    world = board()

    # A key with the right that every column change needs may choose it, as it may rename or
    # archive a column; a key without it is refused.
    mark(world, "doing", True, KEY)
    assert world.marked() == ["doing"]
    with pytest.raises(Forbidden):
        mark(world, "review", True, READER)
    assert world.marked() == ["doing"]


def test_the_update_schema_takes_the_mark_and_nothing_unknown() -> None:
    assert ListUpdate.model_validate({"is_review": True}).is_review is True
    assert ListUpdate.model_validate({}).is_review is None
    with pytest.raises(ValidationError):
        ListUpdate.model_validate({"review": True})
