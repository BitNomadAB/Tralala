"""The proposals for the reference material that wait for a person, across the boards, on the
fakes: one row a board in use with an open proposal, gone once a person approves or rejects it,
and none for a key."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from app.core.context import SCOPES, ActorContext
from app.core.errors import Forbidden
from app.services.board_reference import BoardReferenceService, ReferenceProposalService
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import BOARD_ID, BoardState, FakeBoardChecks, FakeBoardUnitOfWork
from tests.unit.fakes.registry import RegistryState, board_row, registry_unit_of_work
from tests.unit.test_discussion_inbox import Boards

NOW = "2026-12-14T10:00:00Z"
OTHER = "b-2"
ADA = ActorContext(
    actor_id="actor-ada", actor_type="user", actor_name="Ada", scopes=frozenset(SCOPES)
)
ADA_KEY = ActorContext(
    actor_id="actor-ada",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset(SCOPES),
    credential_id="cred-1",
)
WORKER = ActorContext(
    actor_id="agent-1",
    actor_type="agent",
    actor_name="Worker",
    scopes=frozenset({"boards:read", "boards:write"}),
)


@dataclass(frozen=True, slots=True)
class World:
    material: BoardReferenceService
    proposals: ReferenceProposalService
    registry: RegistryState


def world(*, other_status: str = "active", unavailable: bool = False) -> World:
    """Two registered boards, each with a database of its own: Homepage (``BOARD_ID``) and
    Memorial (``OTHER``, in ``other_status``; its database under repair with ``unavailable``)."""
    registry = RegistryState()
    registry.boards[BOARD_ID] = board_row(BOARD_ID, name="Homepage")
    registry.boards[OTHER] = board_row(OTHER, name="Memorial", status=other_status)
    stores = Boards(
        {
            BOARD_ID: FakeBoardUnitOfWork(BoardState()),
            OTHER: FakeBoardUnitOfWork(
                BoardState(), databases=(OTHER,), unavailable=(OTHER,) if unavailable else ()
            ),
        }
    )
    counter = iter(range(1, 1000))
    material = BoardReferenceService(
        FakeBoardChecks(), stores, clock=clock_at(NOW), new_id=lambda: f"id-{next(counter)}"
    )
    proposals = ReferenceProposalService(registry_unit_of_work(registry), stores)
    return World(material, proposals, registry)


def boards_waiting(w: World) -> list[str]:
    return [row["board_name"] for row in w.proposals.waiting(ADA)["items"]]


def test_a_board_with_an_open_proposal_yields_one_row() -> None:
    w = world()
    w.material.write(ADA, BOARD_ID, "Use British spelling.")
    assert w.proposals.waiting(ADA) == {"items": [], "total": 0}

    w.material.write(WORKER, BOARD_ID, "Use British spelling. Dates are ISO 8601.")
    # A second proposal replaces the first: still one row for the board.
    proposed = w.material.write(WORKER, BOARD_ID, "Dates are ISO 8601.")["written"]
    page = w.proposals.waiting(ADA)
    assert page == {
        "items": [
            {
                "board_id": BOARD_ID,
                "board_name": "Homepage",
                "revision_id": proposed["id"],
                "revision_number": proposed["revision_number"],
                "author_name": "Worker",
                "author_type": "agent",
                "created_at": NOW,
            }
        ],
        "total": 1,
    }


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_a_persons_decision_removes_the_row(decision: str) -> None:
    w = world()
    w.material.write(WORKER, BOARD_ID, "Dates are ISO 8601.")
    w.material.write(WORKER, OTHER, "Name the release in the title.")
    assert boards_waiting(w) == ["Homepage", "Memorial"]

    revision_id = w.proposals.waiting(ADA)["items"][0]["revision_id"]
    decide = w.material.approve if decision == "approve" else w.material.reject
    decide(ADA, BOARD_ID, revision_id=revision_id)

    assert boards_waiting(w) == ["Memorial"]


def test_only_boards_in_use_are_listed() -> None:
    archived = world(other_status="archived")
    archived.material.write(WORKER, OTHER, "Kept from before the archive.")
    assert boards_waiting(archived) == []

    repairing = world(unavailable=True)
    repairing.material.write(WORKER, BOARD_ID, "Dates are ISO 8601.")
    # A board whose database cannot be read now is left out, not an error.
    assert boards_waiting(repairing) == ["Homepage"]


@pytest.mark.parametrize("actor", [WORKER, ADA_KEY], ids=["agent key", "a person's key"])
def test_a_key_gets_no_rows(actor: ActorContext) -> None:
    w = world()
    w.material.write(WORKER, BOARD_ID, "Dates are ISO 8601.")
    assert w.proposals.waiting(actor) == {"items": [], "total": 0}


def test_reading_the_boards_needs_boards_read() -> None:
    w = world()
    reader = ActorContext(actor_id="actor-x", actor_type="user", actor_name="X")
    with pytest.raises(Forbidden):
        w.proposals.waiting(reader)
