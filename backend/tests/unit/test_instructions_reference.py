"""A worker that writes an analysis or a RoadMap reads the board's current reference material with
its instructions, and the instructions' id follows the material, so a document written before a
newer revision became current is refused; a proposal only waiting for a person changes nothing."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import JsonValue

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Conflict
from app.services.agent_tools import read_instructions, write_analysis
from app.services.board_reference import BoardReferenceService
from app.services.loop_documents import LoopDocumentService
from app.services.loop_generation import LoopGenerationService
from app.services.loop_generation_instructions import INSTRUCTIONS_CHANGED
from tests.unit.fakes.board import BOARD_ID, FakeBoardChecks
from tests.unit.test_agent_tools_plan import ANALYSIS, BRIEF
from tests.unit.test_loop_generation_service import ADA, LOOP, World, make

GUIDANCE = "Name every table you touch."
PERSON = ActorContext(
    actor_id="actor-ada",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"boards:read", "boards:write"}),
)
KEY = ActorContext(
    actor_id="agent-1",
    actor_type="agent",
    actor_name="Worker",
    scopes=frozenset({"boards:read", "boards:write", "loops:generate"}),
)


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"ref-{self.issued}"


@dataclass(frozen=True, slots=True)
class Composition:
    """What read_instructions and write_analysis use of the composition root."""

    loop_generation: LoopGenerationService
    loop_document: LoopDocumentService
    settings: Settings


def composed(w: World) -> Composition:
    return Composition(w.service, w.service.documents, Settings.model_construct(public_url=None))


def reference(w: World) -> BoardReferenceService:
    return BoardReferenceService(FakeBoardChecks(), w.store, new_id=Ids())


def args(purpose: str) -> dict[str, JsonValue]:
    return {"board_id": BOARD_ID, "loop_id": LOOP, "purpose": purpose}


def instructions_id(w: World, purpose: str = "analysis") -> str:
    return w.service.instructions(ADA, BOARD_ID, loop_id=LOOP, purpose=purpose)["instructions_id"]


@pytest.mark.parametrize("purpose", ["analysis", "roadmap"])
def test_read_instructions_answers_the_current_material(purpose: str) -> None:
    w = make()
    service = reference(w)
    written = service.write(PERSON, BOARD_ID, GUIDANCE)["written"]
    service.write(KEY, BOARD_ID, "A proposal is not sent.")
    answer = read_instructions(composed(w), ADA, args(purpose))
    assert answer["reference_material"] == {
        "revision_id": written["id"],
        "revision_number": 1,
        "content_hash": written["content_hash"],
        "content": GUIDANCE,
    }


def test_a_board_without_material_answers_none_and_keeps_its_id() -> None:
    w = make()
    before = instructions_id(w)
    view = w.service.instructions(ADA, BOARD_ID, loop_id=LOOP, purpose="analysis")
    assert view["reference_material"] is None
    reference(w).write(KEY, BOARD_ID, "Only proposed.")
    assert instructions_id(w) == before


def test_a_brief_for_people_gets_no_material_and_its_id_stays() -> None:
    w = make()
    before = instructions_id(w, "analysis_human")
    reference(w).write(PERSON, BOARD_ID, GUIDANCE)
    view = w.service.instructions(ADA, BOARD_ID, loop_id=LOOP, purpose="analysis_human")
    assert view["reference_material"] is None
    assert view["instructions_id"] == before


def test_the_id_changes_when_a_revision_becomes_current_and_not_for_a_proposal() -> None:
    w = make()
    service = reference(w)
    service.write(PERSON, BOARD_ID, GUIDANCE)
    first = instructions_id(w)
    proposal = service.write(KEY, BOARD_ID, "Name every column too.")["written"]
    assert instructions_id(w) == first
    service.approve(PERSON, BOARD_ID, revision_id=proposal["id"])
    approved = instructions_id(w)
    assert approved != first
    current = service.read(PERSON, BOARD_ID)["current"]
    assert current is not None
    service.write(PERSON, BOARD_ID, "Name nothing.", current["id"])
    assert instructions_id(w) not in {first, approved}


def test_write_analysis_with_the_id_read_before_an_approval_is_refused() -> None:
    w = make()
    service = reference(w)
    service.write(PERSON, BOARD_ID, GUIDANCE)
    old = instructions_id(w)
    proposal = service.write(KEY, BOARD_ID, "Name every column too.")["written"]
    service.approve(PERSON, BOARD_ID, revision_id=proposal["id"])
    handed_in: dict[str, JsonValue] = {
        "board_id": BOARD_ID,
        "loop_id": LOOP,
        "analysis": ANALYSIS,
        "brief": BRIEF,
        "instructions_id": old,
    }
    with pytest.raises(Conflict) as refused:
        write_analysis(composed(w), KEY, handed_in)
    assert refused.value.code == INSTRUCTIONS_CHANGED
    assert not any(row.kind == "analysis_ai" for row in w.state.documents)
