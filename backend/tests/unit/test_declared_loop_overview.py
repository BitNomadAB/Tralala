"""A Loop's overview is one shape: ``loop_overview`` builds it field by field from the services on
the fakes, the ``read_loop`` tool answers it to a worker and the Loop's overview route to a
person's session, its keys are exactly those of its ``TypedDict`` and of the route's
``DeclaredOutModel``, a field nobody declared never passes the model, and an actor without
``loops:read`` or a Loop the board does not hold gets nothing.

``test_agent_tools_documents`` pins the tool's answer value by value."""

from __future__ import annotations

import inspect
from collections.abc import Mapping

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel

from app.api.v1 import loop_status
from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Forbidden, NotFound
from app.schemas.common import DeclaredOutModel
from app.schemas.envelope import Envelope
from app.schemas.loop_overview import (
    LoopOverviewOut,
    OverviewBlockedReasonOut,
    OverviewBoardOut,
    OverviewColumnOut,
    OverviewDocumentOut,
    OverviewLoopOut,
    OverviewNoteOut,
    OverviewPhaseOut,
    OverviewStopsOut,
    OverviewUnplannedTicketOut,
    OverviewWorkInstructionOut,
)
from app.schemas.poc_decisions import PocCountsOut
from app.services.agent_tools import read_loop
from app.services.agent_tools_documents import loop_overview
from app.services.loop_overview import (
    DocumentSummary,
    LoopOverview,
    OverviewBoard,
    OverviewColumn,
    OverviewLoop,
    OverviewNote,
    OverviewPhase,
    OverviewStops,
)
from app.services.loop_work_instruction import WorkInstruction
from app.services.plan_views import BlockedReason, UnplannedTicket
from app.services.poc_decision_rules import PocCounts
from tests.unit.fakes.board import BOARD_ID, FakeBoardChecks
from tests.unit.test_agent_tools_documents import (
    LOOP,
    READER,
    DocumentWorld,
    ask,
    document_world,
)

SECRET = "an internal field nobody declared"
PERSON = ActorContext(
    actor_id="user-ada",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"loops:read", "cards:read"}),
)


def _fields(model: type[BaseModel]) -> set[str]:
    return set(model.model_fields)


def _world(settings: Settings) -> DocumentWorld:
    """``document_world`` with its first Ticket added by hand: work outside the plan."""
    world = document_world(settings)
    world.state.cards["a"] = world.state.cards["a"].__replace__(kind="manual")
    return world


def test_the_overview_answers_exactly_its_declared_fields(settings: Settings) -> None:
    answer = loop_overview(_world(settings), READER, BOARD_ID, loop_id=LOOP)
    note = answer["notes"][0]
    (unplanned,) = answer["unplanned_tickets"]

    assert set(answer) == set(LoopOverview.__required_keys__)
    assert set(answer["board"]) == set(OverviewBoard.__required_keys__)
    assert set(answer["loop"]) == set(OverviewLoop.__required_keys__)
    assert all(
        set(document) == set(DocumentSummary.__required_keys__)
        for document in answer["documents"].values()
    )
    assert set(answer["columns"][0]) == set(OverviewColumn.__required_keys__)
    assert set(note) == set(OverviewNote.__required_keys__)
    assert set(unplanned) == set(UnplannedTicket.__required_keys__)
    assert set(answer["stops"]) == set(OverviewStops.__required_keys__)
    assert set(answer["work_instruction"]) == set(WorkInstruction.__required_keys__)
    assert set(answer["poc_decisions"]) == set(PocCounts.__required_keys__)


def test_the_overview_models_declare_every_answered_field() -> None:
    pairs: list[tuple[type[BaseModel], frozenset[str]]] = [
        (LoopOverviewOut, LoopOverview.__required_keys__),
        (OverviewBoardOut, OverviewBoard.__required_keys__),
        (OverviewLoopOut, OverviewLoop.__required_keys__),
        (OverviewDocumentOut, DocumentSummary.__required_keys__),
        (OverviewColumnOut, OverviewColumn.__required_keys__),
        (OverviewNoteOut, OverviewNote.__required_keys__),
        (OverviewPhaseOut, OverviewPhase.__required_keys__),
        (OverviewUnplannedTicketOut, UnplannedTicket.__required_keys__),
        (OverviewStopsOut, OverviewStops.__required_keys__),
        (OverviewWorkInstructionOut, WorkInstruction.__required_keys__),
        (PocCountsOut, PocCounts.__required_keys__),
        (
            OverviewBlockedReasonOut,
            BlockedReason.__required_keys__ | BlockedReason.__optional_keys__,
        ),
    ]
    for model, keys in pairs:
        assert issubclass(model, DeclaredOutModel), model
        assert _fields(model) == set(keys), model


def test_a_field_nobody_declared_never_passes_the_model(settings: Settings) -> None:
    answer = loop_overview(_world(settings), READER, BOARD_ID, loop_id=LOOP)
    wider: dict[str, object] = {
        **answer,
        "internal": SECRET,
        "loop": {**answer["loop"], "internal": SECRET},
        "notes": [{**note, "internal": SECRET} for note in answer["notes"]],
        "documents": {
            kind: {**document, "internal": SECRET} for kind, document in answer["documents"].items()
        },
    }
    dumped = LoopOverviewOut.model_validate(wider).model_dump()
    assert SECRET not in str(dumped)
    # Everything declared passes as it was given.
    assert dumped == LoopOverviewOut.model_validate(answer).model_dump()
    assert dumped == answer


def test_the_tool_answers_what_the_route_answers(settings: Settings) -> None:
    world = _world(settings)
    shared = loop_overview(world, READER, BOARD_ID, loop_id=LOOP)
    tool: Mapping[str, object] = read_loop(world, READER, ask())
    assert tool == shared
    # The tool also takes the Loop's key; the route takes its id. Both name the same Loop.
    assert read_loop(world, READER, ask(loop_id="L-1")) == shared
    # A signed-in person with the same right reads the same overview.
    assert loop_overview(world, PERSON, BOARD_ID, loop_id=LOOP) == shared


def test_the_overview_refuses_an_actor_without_loops_read(settings: Settings) -> None:
    world = document_world(settings)
    for actor in (READER.__replace__(scopes=frozenset()), PERSON.__replace__(scopes=frozenset())):
        with pytest.raises(Forbidden):
            loop_overview(world, actor, BOARD_ID, loop_id=LOOP)
    with pytest.raises(Forbidden):
        loop_overview(
            world, READER.__replace__(scopes=frozenset({"cards:read"})), BOARD_ID, loop_id=LOOP
        )


def test_the_board_is_read_from_the_registry_before_its_database(settings: Settings) -> None:
    world = document_world(settings)
    checks = world.loop_document.boards
    assert isinstance(checks, FakeBoardChecks)
    loop_overview(world, READER, BOARD_ID, loop_id=LOOP)
    assert checks.calls[0] == ("require_row", BOARD_ID)
    checks.unregistered = frozenset({BOARD_ID})
    with pytest.raises(NotFound, match="Board"):
        loop_overview(world, READER, BOARD_ID, loop_id=LOOP)


def test_a_loop_the_board_does_not_hold_is_not_found(settings: Settings) -> None:
    world = document_world(settings)
    with pytest.raises(NotFound):
        loop_overview(world, READER, BOARD_ID, loop_id="0b6c1d2e-3f4a-4b5c-8d6e-7f8091a2b3c4")
    # The route takes an id, never a key: a key in its place is a Loop the board does not hold.
    with pytest.raises(NotFound):
        loop_overview(world, READER, BOARD_ID, loop_id="L-1")


OVERVIEW_PATH = "/boards/{board_id}/loops/{loop_id}/overview"


def test_the_overview_route_answers_the_declared_model_and_calls_the_shared_function() -> None:
    (route,) = [
        route
        for route in loop_status.router.routes
        if isinstance(route, APIRoute) and route.path == OVERVIEW_PATH
    ]
    assert route.methods == {"GET"}
    assert route.response_model is Envelope[LoopOverviewOut]
    # The route holds no rule of its own: the shared function checks the scope and the Loop.
    source = inspect.getsource(route.endpoint)
    assert "loop_overview(ctx.services, ctx.actor, board_id, loop_id=loop_id)" in source
