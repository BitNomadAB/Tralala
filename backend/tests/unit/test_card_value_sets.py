"""A Ticket's kind, required actor and execution mode are closed sets: the code compares against
the tuples in ``app/schemas``, board revision ``0037`` holds the same sets as CHECKs on ``cards``
(read here as text, never run), and the fakes refuse a value outside them as SQLite does."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.schemas.cards import CARD_KINDS
from app.schemas.loops import EXECUTION_MODES, REQUIRED_ACTORS
from tests.unit.fakes.board import (
    BoardState,
    FakeBoardRepositories,
    card_row,
    list_row,
    loop_row,
)
from tests.unit.fakes.registry import ConstraintError

VERSIONS = Path(__file__).resolve().parents[2] / "migrations/board/versions"
CARDS_REVISION = VERSIONS / "0037_card_value_checks.py"
PLAN_ITEMS_REVISION = VERSIONS / "0008_loops.py"
SETS = [
    ("kind", CARD_KINDS),
    ("required_actor", REQUIRED_ACTORS),
    ("execution_mode", EXECUTION_MODES),
]


def sql_set(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{value}'" for value in values) + ")"


def test_the_sets_are_the_values_the_writers_and_readers_name() -> None:
    assert CARD_KINDS == ("manual", "ticket", "qa")
    assert REQUIRED_ACTORS == ("any", "human")
    assert EXECUTION_MODES == ("normal", "pre_phase_gate")


@pytest.mark.parametrize(("column", "values"), SETS)
def test_the_revision_checks_each_set_on_cards(column: str, values: tuple[str, ...]) -> None:
    assert f"{column} IN {sql_set(values)}" in CARDS_REVISION.read_text(encoding="utf-8")


@pytest.mark.parametrize(("column", "values"), SETS[1:])
def test_a_plan_item_holds_the_same_set_as_its_ticket(column: str, values: tuple[str, ...]) -> None:
    assert f"{column} IN {sql_set(values)}" in PLAN_ITEMS_REVISION.read_text(encoding="utf-8")


@pytest.mark.parametrize("column", [column for column, _values in SETS])
def test_the_fake_refuses_a_value_outside_the_set(column: str) -> None:
    state = BoardState()
    state.loops = {"loop": loop_row("loop")}
    state.lists = {"todo": list_row("todo", "loop", 1024)}
    # card_row's own kind and mode are outside the sets; start from a row the CHECKs take, so the
    # refusal is for the one stray value.
    row = card_row("c1", "todo", "loop").__replace__(kind="manual", execution_mode="normal")
    FakeBoardRepositories(state).cards.add(row.__replace__(id="c0"))
    stray = {
        "kind": row.__replace__(kind="Human"),
        "required_actor": row.__replace__(required_actor="Human"),
        "execution_mode": row.__replace__(execution_mode="Human"),
    }[column]
    with pytest.raises(ConstraintError):
        FakeBoardRepositories(state).cards.add(stray)
    assert set(state.cards) == {"c0"}
