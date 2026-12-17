"""Workers read returns on the fakes: ``read_ticket`` says why a person sent the work back, who and
when, until the Ticket is completed again; ``list_tickets`` marks every row and filters on it; a
return changes no Ticket's state; and no worker tool sends a Ticket back.

The handlers and the services run their real code on the typed fakes in ``tests/unit/fakes``;
``read_ticket`` reads the whole composition root, so its return is tested through the part that
reads no service (``ticket_returned``), on the Ticket ``CardService.get`` answers.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeIs

import pytest
from pydantic import JsonValue

from app.api.llms_documents import workflow_md
from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import ValidationFailure
from app.schemas.cards import CardUpdate
from app.services.agent_tools import ToolResult, list_tickets, tool_catalog
from app.services.agent_tools_ticket_view import ticket_returned
from app.services.cards import CardService
from app.services.lists import ListService
from app.services.loops import LoopService
from app.services.ticket_returns import TicketReturnService
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    card_row,
    list_row,
    loop_row,
)
from tests.unit.fakes.plans import FakePlanViews, plan_views
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
STAMP = "2026-12-14T10:00:00Z"
LOOP = "open"
REASON = "The empty list still shows an error."
PERSON = ActorContext(
    actor_id="user-1",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"cards:read", "cards:write", "loops:read"}),
)
KEY = ActorContext(
    actor_id="agent-1",
    actor_type="agent",
    actor_name="Reader",
    scopes=frozenset({"cards:read", "loops:read"}),
    credential_id="cred-1",
)
SERVICES_ROOT = Path(__file__).resolve().parents[2] / "app" / "services"


@dataclass(frozen=True, slots=True)
class ReturnsWorld:
    """What ``list_tickets`` uses of the composition root, the return service and the board."""

    card: CardService
    loop: LoopService
    list: ListService
    returns: TicketReturnService
    state: BoardState


def returns_world(settings: Settings) -> ReturnsWorld:
    """Loop L-1 with Backlog, Review (marked) and Done; ``a`` and ``b`` completed in Review, ``c``
    open in Backlog."""
    state = BoardState()
    state.loops = {LOOP: loop_row(LOOP, stage="in_progress").__replace__(key="L-1")}
    state.lists = {
        "backlog": list_row("backlog", LOOP, 1024, name="Backlog"),
        "review": list_row("review", LOOP, 2048, name="Review", is_review=True),
        "done": list_row("done", LOOP, 3072, name="Done"),
    }
    state.cards = {
        "a": card_row("a", "review", LOOP).__replace__(
            ticket_key="L-1-UNP-001", title="Login", completed_at=STAMP
        ),
        "b": card_row("b", "review", LOOP).__replace__(
            ticket_key="L-1-UNP-002", title="Search", completed_at=STAMP
        ),
        "c": card_row("c", "backlog", LOOP).__replace__(ticket_key="L-1-UNP-003", title="Docs"),
    }
    checks = FakeBoardChecks()
    store = FakeBoardUnitOfWork(state)
    views = plan_views(FakePlanViews())
    cards = CardService(
        settings,
        checks,
        store,
        FakeRegistryUnitOfWork(RegistryState()),
        plans=views,
        clock=lambda: NOW,
    )
    return ReturnsWorld(
        card=cards,
        loop=LoopService(settings, checks, store, plans=views, tickets=cards, clock=lambda: NOW),
        list=ListService(checks, store),
        returns=TicketReturnService(checks, store, cards, clock=lambda: NOW),
        state=state,
    )


def send_back(world: ReturnsWorld, card_id: str) -> None:
    version = world.state.cards[card_id].version
    world.returns.return_ticket(
        PERSON, BOARD_ID, loop_id=LOOP, card_id=card_id, version=version, reason=REASON
    )


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def _is_rows(value: object) -> TypeIs[list[Mapping[str, object]]]:
    return _is_list(value) and all(isinstance(row, Mapping) for row in value)


def rows(answer: ToolResult) -> list[Mapping[str, object]]:
    found = answer["tickets"]
    assert _is_rows(found)
    return found


def ask(**arguments: JsonValue) -> dict[str, JsonValue]:
    return {"board_id": BOARD_ID, **arguments}


# --- read_ticket ---------------------------------------------------------------------------------


def test_read_ticket_holds_the_reason_the_person_and_the_time_until_completion(
    settings: Settings,
) -> None:
    world = returns_world(settings)
    assert ticket_returned(world.card.get(BOARD_ID, loop_id=LOOP, card_id="a")) is None
    send_back(world, "a")
    entry = world.card.get(BOARD_ID, loop_id=LOOP, card_id="a")
    assert entry["returned"] == {"reason": REASON, "actor_name": "Ada", "created_at": STAMP}
    assert ticket_returned(entry) == {
        "reason": REASON,
        "returned_by": "Ada",
        "returned_at": STAMP,
    }
    world.card.update(
        PERSON,
        BOARD_ID,
        loop_id=LOOP,
        card_id="a",
        payload=CardUpdate(version=entry["version"], completed=True),
    )
    done = world.card.get(BOARD_ID, loop_id=LOOP, card_id="a")
    assert done["returned"] is None
    assert ticket_returned(done) is None
    assert "returned" in tool_catalog()["read_ticket"].description


def test_a_returned_ticket_without_a_wait_is_ready(settings: Settings) -> None:
    world = returns_world(settings)
    send_back(world, "a")
    entry = world.card.get(BOARD_ID, loop_id=LOOP, card_id="a")
    assert (entry["completed_at"], entry["waiting_for"]) == (None, "nothing")
    assert entry["state"] == "ready"
    assert entry["needs_person"] is False


# --- list_tickets --------------------------------------------------------------------------------


def test_list_tickets_flags_every_row_and_filters_the_returned_ones(settings: Settings) -> None:
    world = returns_world(settings)
    send_back(world, "a")
    everything = rows(list_tickets(world, KEY, ask(include_completed=True)))
    assert {row["id"]: row["returned"] for row in everything} == {
        "a": True,
        "b": False,
        "c": False,
    }
    returned = list_tickets(world, KEY, ask(returned=True, include_completed=True))
    assert [row["id"] for row in rows(returned)] == ["a"]
    assert returned["filters"] == {"returned": True, "include_completed": True}
    others = rows(list_tickets(world, KEY, ask(returned=False, include_completed=True)))
    assert sorted(str(row["id"]) for row in others) == ["b", "c"]
    # The brief rows stay id, key and title.
    brief = rows(list_tickets(world, KEY, ask(returned=True, fields="brief")))
    assert brief == [{"id": "a", "key": "L-1-UNP-001", "title": "Login"}]


def test_the_returned_filter_is_true_or_false(settings: Settings) -> None:
    world = returns_world(settings)
    with pytest.raises(ValidationFailure) as refused:
        list_tickets(world, KEY, ask(returned="yes"))
    assert refused.value.details == {"argument": "returned"}
    schema = tool_catalog()["list_tickets"].input_schema
    properties = schema["properties"]
    assert isinstance(properties, Mapping)
    assert properties["returned"] == {
        "type": "boolean",
        "description": (
            "Optional: only Tickets a person sent back from review and that were not completed "
            "since (true), or only the others (false)"
        ),
    }


# --- no worker returns a Ticket ------------------------------------------------------------------


def test_no_worker_tool_sends_a_ticket_back() -> None:
    catalogue = tool_catalog()
    assert not [name for name in catalogue if "return" in name or "send_back" in name]
    for path in sorted(SERVICES_ROOT.glob("agent_tools*.py")):
        source = path.read_text(encoding="utf-8")
        assert "ticket_returns" not in source, path.name
        assert "return_ticket" not in source, path.name


def test_the_workflow_tells_a_worker_how_to_read_and_answer_a_return(settings: Settings) -> None:
    workflow = workflow_md(settings)
    working = " ".join(
        workflow.split("### Working a Ticket", 1)[1].split("### Follow-ups", 1)[0].split()
    )
    for part in (
        "send a Ticket's work back from the Loop's review column",
        "`returned` (`reason`, `returned_by`, `returned_at`)",
        "complete the Ticket with `complete_ticket`, which ends the mark",
        "`returned: true`",
        "A return is not a wait",
        "No tool sends work back",
    ):
        assert part in working, part
    reading = " ".join(workflow.split("### Reading", 1)[1].split("### Starting", 1)[0].split())
    assert "`returned`" in reading
    rules = workflow.split("## Rules that never change", 1)[1].split("\n## ", 1)[0]
    rules = " ".join(rules.split())
    assert "sending a Ticket's work back" in rules
