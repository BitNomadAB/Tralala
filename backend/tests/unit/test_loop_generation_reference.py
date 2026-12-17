"""An analysis or RoadMap run gets the board's description and its current reference material, and
keeps them with the run; QA, a brief for people and a mention get neither."""

from __future__ import annotations

import json
from pathlib import Path

from app.core.context import ActorContext
from app.services.board_reference import MATERIAL_HEADER, BoardReferenceService
from tests.unit.fakes.board import BOARD_ID, FakeBoardChecks, FakeBoardUnitOfWork, loop_row
from tests.unit.test_loop_generation_service import (
    LOOP,
    QA,
    VALID,
    WRITTEN,
    World,
    answer,
    approve_analysis,
    make,
    roadmap,
    start,
    with_technical_analysis,
)
from tests.unit.test_mention_service import ADA as MENTION_ADA
from tests.unit.test_mention_service import CARD, comment, ok
from tests.unit.test_mention_service import world as mention_world

DESCRIPTION = "Payments for the shop."
GUIDANCE = "Keep money in integer cents."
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
    scopes=frozenset({"boards:read", "boards:write"}),
)


def reference(w: World) -> BoardReferenceService:
    """The board's reference material over the run's own board state."""
    return BoardReferenceService(FakeBoardChecks(), w.store, new_id=Ids())


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"ref-{self.issued}"


def message(w: World, call: int = 0) -> str:
    return w.provider.calls[call].messages[0]["content"]


def captured(w: World, run_id: str) -> dict[str, object]:
    loaded: dict[str, object] = json.loads(w.state.generation_runs[run_id].input_json)
    return loaded


def test_an_analysis_run_gets_and_keeps_the_description_and_the_current_material() -> None:
    w = make(board_description=DESCRIPTION)
    written = reference(w).write(PERSON, BOARD_ID, GUIDANCE)["written"]
    start(w)
    kept = captured(w, "id-1")
    assert kept["board_description"] == DESCRIPTION
    assert kept["reference_material"] == {
        "revision_id": written["id"],
        "revision_number": 1,
        "content_hash": written["content_hash"],
        "content": GUIDANCE,
    }
    text = message(w)
    context_at = text.index("Context (JSON):")
    assert text.index(f"Board description:\n{DESCRIPTION}") < context_at
    assert text.index(MATERIAL_HEADER) < context_at
    assert text.index(GUIDANCE) < context_at
    assert text.index("Board: Delivery") < text.index("Board description:")


def test_a_roadmap_run_gets_and_keeps_them_too() -> None:
    w = make(answers=[answer(json.dumps(roadmap()))], board_description=DESCRIPTION)
    approve_analysis(w)
    written = reference(w).write(PERSON, BOARD_ID, GUIDANCE)["written"]
    start(w, "roadmap")
    run_id = next(iter(w.state.generation_runs))
    kept = captured(w, run_id)
    assert kept["board_description"] == DESCRIPTION
    material = kept["reference_material"]
    assert isinstance(material, dict) and material["revision_id"] == written["id"]
    text = message(w)
    assert text.index(GUIDANCE) < text.index("Context (JSON):")


def test_a_later_approval_never_rewrites_what_an_earlier_run_was_given() -> None:
    w = make(answers=[VALID], board_description=DESCRIPTION)
    service = reference(w)
    first = service.write(PERSON, BOARD_ID, GUIDANCE)["written"]
    start(w)
    proposal = service.write(KEY, BOARD_ID, "Use decimals.")["written"]
    service.approve(PERSON, BOARD_ID, revision_id=proposal["id"])
    kept = captured(w, "id-1")
    material = kept["reference_material"]
    assert isinstance(material, dict)
    assert (material["revision_id"], material["content"]) == (first["id"], GUIDANCE)


def test_a_pending_proposal_is_never_sent() -> None:
    w = make(board_description=DESCRIPTION)
    reference(w).write(KEY, BOARD_ID, "Only a proposal.")
    start(w)
    assert captured(w, "id-1")["reference_material"] is None
    assert "Only a proposal." not in message(w)
    assert MATERIAL_HEADER not in message(w)


def test_a_board_without_material_or_description_gets_no_block_and_the_run_starts() -> None:
    w = make()
    start(w)
    assert w.state.generation_runs["id-1"].status == "completed"
    kept = captured(w, "id-1")
    assert (kept["board_description"], kept["reference_material"]) == ("", None)
    text = message(w)
    assert MATERIAL_HEADER not in text
    assert "Board description:" not in text


def test_a_qa_run_gets_no_material() -> None:
    loop = loop_row(LOOP, stage="awaiting_qa").__replace__(implementation_approval_id="appr-1")
    w = make(answers=[answer(json.dumps(QA))], loop=loop, board_description=DESCRIPTION)
    reference(w).write(PERSON, BOARD_ID, GUIDANCE)
    start(w, "qa")
    kept = captured(w, "id-1")
    assert "reference_material" not in kept and "board_description" not in kept
    assert GUIDANCE not in message(w)
    assert MATERIAL_HEADER not in message(w)


def test_a_brief_for_people_gets_no_material() -> None:
    w = make(answers=[answer(WRITTEN)], board_description=DESCRIPTION)
    with_technical_analysis(w)
    reference(w).write(PERSON, BOARD_ID, GUIDANCE)
    start(w, "analysis_human")
    run_id = next(iter(w.state.generation_runs))
    assert "reference_material" not in captured(w, run_id)
    assert all(GUIDANCE not in m["content"] for m in w.provider.calls[0].messages)


def test_a_mention_prompt_holds_no_material(tmp_path: Path) -> None:
    w = mention_world(tmp_path)
    BoardReferenceService(FakeBoardChecks(), FakeBoardUnitOfWork(w.state)).write(
        PERSON, BOARD_ID, GUIDANCE
    )
    comment(w, "c-1", "@Alpha what now?")
    w.calls.answers = [ok("Next.")]
    w.service.queue(
        MENTION_ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha what now?"
    )
    (prompt,) = w.calls.prompts
    assert GUIDANCE not in prompt
    assert MATERIAL_HEADER not in prompt
