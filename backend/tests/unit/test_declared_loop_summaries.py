"""The Loop summaries answer a declared field list (TH040-UNP-007, SE038): the answer the board
route and the ``loop_summaries`` tool give is built field by field from the services on the fakes,
its keys are exactly those of its ``TypedDict`` and of the route's ``DeclaredOutModel``, a field
nobody declared never passes the model, and the tool answers what the route answers.

``test_agent_tools_loops.test_loop_summaries_names_the_tickets_the_key_took_and_has_not_reported_on``
pins the whole answer as it was before the declaration, value by value."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel

from app.core.config import Settings
from app.schemas.common import DeclaredOutModel
from app.schemas.loops import (
    LoopSummariesOut,
    LoopSummaryOut,
    LoopTicketCountsOut,
    UnreportedTicketOut,
)
from app.schemas.poc_decisions import PocCountsOut
from app.services.agent_tools_loops import (
    LoopSummariesEntry,
    LoopSummaryRow,
    LoopTicketCounts,
    loop_summaries,
    loop_summary_answer,
)
from app.services.agent_tools_reports import UnreportedRow
from app.services.poc_decision_rules import PocCounts
from tests.unit.test_agent_tools_loops import KEY, ask, taken_world

SECRET = "an internal field nobody declared"


def _answer(settings: Settings) -> LoopSummariesEntry:
    """One Loop in progress with a Ticket the calling key took and has not reported on."""
    return loop_summary_answer(taken_world(settings), KEY, ask())


def _fields(model: type[BaseModel]) -> set[str]:
    return set(model.model_fields)


def test_the_loop_summaries_answer_exactly_their_declared_fields(settings: Settings) -> None:
    answer = _answer(settings)
    (row,) = answer["loops"]
    (unreported,) = answer["unreported"]

    assert set(answer) == set(LoopSummariesEntry.__required_keys__)
    assert set(row) == set(LoopSummaryRow.__required_keys__)
    assert set(row["tickets"]) == set(LoopTicketCounts.__required_keys__)
    assert set(row["poc_decisions"]) == set(PocCounts.__required_keys__)
    assert set(unreported) == set(UnreportedRow.__required_keys__)


def test_the_loop_summary_models_declare_every_answered_field() -> None:
    pairs: list[tuple[type[BaseModel], frozenset[str]]] = [
        (LoopSummariesOut, LoopSummariesEntry.__required_keys__),
        (LoopSummaryOut, LoopSummaryRow.__required_keys__),
        (LoopTicketCountsOut, LoopTicketCounts.__required_keys__),
        (PocCountsOut, PocCounts.__required_keys__),
        (UnreportedTicketOut, UnreportedRow.__required_keys__),
    ]
    for model, keys in pairs:
        assert issubclass(model, DeclaredOutModel), model
        assert _fields(model) == set(keys), model


def test_a_field_nobody_declared_never_passes_the_model(settings: Settings) -> None:
    answer = _answer(settings)
    (row,) = answer["loops"]
    (unreported,) = answer["unreported"]
    wider: dict[str, object] = {
        **answer,
        "internal": SECRET,
        "loops": [{**row, "internal": SECRET, "tickets": {**row["tickets"], "internal": SECRET}}],
        "unreported": [{**unreported, "internal": SECRET}],
    }
    dumped = LoopSummariesOut.model_validate(wider).model_dump()
    assert SECRET not in str(dumped)
    # Everything declared passes as it was given.
    assert dumped == LoopSummariesOut.model_validate(answer).model_dump()
    assert dumped == answer


def test_the_tool_answers_what_the_route_answers(settings: Settings) -> None:
    world = taken_world(settings)
    tool: Mapping[str, object] = loop_summaries(world, KEY, ask())
    assert tool == loop_summary_answer(world, KEY, ask())
