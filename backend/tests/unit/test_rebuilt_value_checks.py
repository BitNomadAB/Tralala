"""The value columns of the tables board revisions ``0036`` and ``0037`` rebuild carry their CHECK.

A Ticket's assignee is a person, a key's agent or a service account, and its version starts at 1;
a Loop document's author is whoever the request ran as; a QA cycle's instructions start at
revision 0. The revisions hold those sets and bounds as named CHECKs (read here as text, never
run), and the fakes refuse a value outside them as SQLite does.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.db.generated.board import CardsRow
from tests.unit.fakes.board import (
    ACTOR_TYPES,
    ASSIGNEE_TYPES,
    BoardState,
    FakeBoardRepositories,
    card_row,
    document_row,
    list_row,
    loop_row,
    qa_cycle_row,
)
from tests.unit.fakes.registry import ConstraintError

VERSIONS = Path(__file__).resolve().parents[2] / "migrations/board/versions"
DOCUMENTS_REVISION = VERSIONS / "0036_document_source_and_qa_run_keys.py"
CARDS_REVISION = VERSIONS / "0037_card_value_checks.py"


def sql_set(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{value}'" for value in values) + ")"


def test_the_actor_types_are_those_an_actor_context_is_built_with() -> None:
    # The registry's actors.type CHECK (user, agent, service) plus the system actor of the services.
    assert ACTOR_TYPES == ("user", "agent", "service", "system")
    assert ASSIGNEE_TYPES == ("user", "agent", "service")


@pytest.mark.parametrize(
    ("revision", "expression"),
    [
        (CARDS_REVISION, f"assignee_type IN {sql_set(ASSIGNEE_TYPES)}"),
        (CARDS_REVISION, "version >= 1"),
        (DOCUMENTS_REVISION, f"author_actor_type IN {sql_set(ACTOR_TYPES)}"),
        (DOCUMENTS_REVISION, "instruction_revision >= 0"),
    ],
)
def test_the_revision_holds_the_check(revision: Path, expression: str) -> None:
    assert expression in revision.read_text(encoding="utf-8")


def valid_card(card_id: str) -> CardsRow:
    """``card_row`` with a kind and mode the CHECKs of 0037 take: only the tested value breaks."""
    return card_row(card_id, "todo", "loop").__replace__(kind="manual", execution_mode="normal")


def state_with_a_list() -> BoardState:
    state = BoardState()
    state.loops = {"loop": loop_row("loop")}
    state.lists = {"todo": list_row("todo", "loop", 1024)}
    return state


@pytest.mark.parametrize(("column", "value"), [("assignee_type", "human"), ("version", 0)])
def test_the_fake_refuses_a_card_outside_the_check(column: str, value: str | int) -> None:
    state = state_with_a_list()
    row = valid_card("c1")
    repos = FakeBoardRepositories(state)
    repos.cards.add(row.__replace__(id="c0"))
    stray = (
        row.__replace__(assignee_type=str(value))
        if column == "assignee_type"
        else row.__replace__(version=int(value))
    )
    with pytest.raises(ConstraintError):
        repos.cards.add(stray)
    assert set(state.cards) == {"c0"}


def test_the_fake_refuses_an_assignment_outside_the_set() -> None:
    state = state_with_a_list()
    repos = FakeBoardRepositories(state)
    repos.cards.add(valid_card("c1"))
    with pytest.raises(ConstraintError):
        repos.cards.update("c1", {"assignee_type": "human"})
    repos.cards.update("c1", {"assignee_type": "agent"})
    assert state.cards["c1"].assignee_type == "agent"


def test_the_fake_refuses_a_document_by_an_unknown_kind_of_author() -> None:
    state = state_with_a_list()
    stray = document_row("d1", "loop", "info").__replace__(author_actor_type="token")
    with pytest.raises(ConstraintError):
        FakeBoardRepositories(state).documents.add(stray)
    assert state.documents == []


def test_the_fake_refuses_a_qa_cycle_with_a_negative_instruction_revision() -> None:
    state = state_with_a_list()
    stray = qa_cycle_row("q1", "loop", 1).__replace__(instruction_revision=-1)
    with pytest.raises(ConstraintError):
        FakeBoardRepositories(state).qa.add(stray)
    assert state.qa_cycles == {}
