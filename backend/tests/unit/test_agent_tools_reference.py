"""``propose_reference_material`` on the fakes: a key's text is always the board's proposal and
never the current material, whatever its scopes, and no tool approves or rejects one."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import JsonValue

from app.api.llms_documents import rest_md, workflow_md
from app.api.mcp import tool_list
from app.core.config import Settings
from app.core.context import SCOPES, ActorContext
from app.core.errors import Conflict, Forbidden, ValidationFailure
from app.services.agent_tools import propose_reference_material, tool_catalog
from app.services.agent_tools_reference import (
    PROPOSE_REFERENCE_MATERIAL,
    REFERENCE_SHARING_RULE,
    reference_summary,
)
from app.services.board_reference import BoardReferenceService
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import BOARD_ID, BoardState, FakeBoardChecks, FakeBoardUnitOfWork

NOW = "2026-12-14T10:00:00Z"
PERSON = ActorContext(
    actor_id="actor-ada", actor_type="user", actor_name="Ada", scopes=frozenset(SCOPES)
)
WORKER = ActorContext(
    actor_id="agent-1",
    actor_type="agent",
    actor_name="Worker",
    scopes=frozenset({"boards:read", "boards:write"}),
)
ADMIN_KEY = ActorContext(
    actor_id="agent-2",
    actor_type="agent",
    actor_name="Admin key",
    scopes=frozenset({"boards:read", "boards:write", "boards:admin"}),
)
READER = ActorContext(
    actor_id="agent-3", actor_type="agent", actor_name="Reader", scopes=frozenset({"boards:read"})
)


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"id-{self.issued}"


@dataclass(frozen=True, slots=True)
class World:
    """What the tool declares it uses of the composition root, and the board under it."""

    board_reference: BoardReferenceService
    state: BoardState


def world() -> World:
    state = BoardState()
    service = BoardReferenceService(
        FakeBoardChecks(), FakeBoardUnitOfWork(state), clock=clock_at(NOW), new_id=Ids()
    )
    return World(service, state)


def propose(w: World, actor: ActorContext, content: str, **extra: JsonValue) -> dict[str, object]:
    args: dict[str, JsonValue] = {"board_id": BOARD_ID, "content": content, **extra}
    return propose_reference_material(w, actor, args)


@pytest.mark.parametrize("key", [WORKER, ADMIN_KEY], ids=["boards-write", "boards-admin"])
def test_the_tool_stores_a_proposal_and_the_current_text_stays(key: ActorContext) -> None:
    w = world()
    current = w.board_reference.write(PERSON, BOARD_ID, "Current guidance.")["written"]
    answer = propose(w, key, "Better guidance.", expected_revision_id=current["id"])
    proposal = answer["proposal"]
    assert isinstance(proposal, dict)
    assert (proposal["status"], proposal["revision_number"]) == ("proposed", 2)
    material = w.board_reference.read(PERSON, BOARD_ID)
    assert material["current"] is not None and material["current"]["id"] == current["id"]
    assert material["pending"] is not None and material["pending"]["content"] == "Better guidance."
    assert answer["current"] == reference_summary(material)["current"]
    assert answer["pending_proposal"] == proposal
    assert "approves or rejects" in str(answer["next_step"])
    assert "Reference material page" in str(answer["next_step"])


def test_a_second_proposal_replaces_the_first_and_a_stale_revision_is_refused() -> None:
    w = world()
    current = w.board_reference.write(PERSON, BOARD_ID, "One.")["written"]
    propose(w, WORKER, "Idea one.")
    propose(w, WORKER, "Idea two.")
    assert [row.status for row in w.state.reference] == ["current", "superseded", "proposed"]
    w.board_reference.write(PERSON, BOARD_ID, "Two.", current["id"])
    with pytest.raises(Conflict) as stale:
        propose(w, WORKER, "Idea three.", expected_revision_id=current["id"])
    assert stale.value.code == "document_stale"


def test_the_tool_needs_boards_write_and_some_text() -> None:
    w = world()
    with pytest.raises(Forbidden):
        propose(w, READER, "Idea.")
    with pytest.raises(ValidationFailure) as empty:
        propose(w, WORKER, "   ")
    assert empty.value.details == {"argument": "content"}
    assert w.state.reference == []


def test_the_catalogue_entry_declares_boards_write_and_warns_about_secrets() -> None:
    tool = tool_catalog()[PROPOSE_REFERENCE_MATERIAL]
    assert (tool.scopes, tool.handler) == (("boards:write",), propose_reference_material)
    assert REFERENCE_SHARING_RULE in tool.description
    assert "hosted services" in tool.description
    assert "signed-in person approves" in tool.description
    listed = {entry["name"] for entry in tool_list(WORKER)}
    assert PROPOSE_REFERENCE_MATERIAL in listed


def test_no_catalogue_entry_approves_or_rejects_a_revision() -> None:
    names = list(tool_catalog())
    assert not [name for name in names if "approv" in name or "reject" in name]
    # The service's own decisions refuse every key, so no tool could reach them either.
    w = world()
    propose(w, ADMIN_KEY, "Idea.")
    revision_id = w.state.reference[-1].id
    for decide in (w.board_reference.approve, w.board_reference.reject):
        with pytest.raises(Forbidden) as refused:
            decide(ADMIN_KEY, BOARD_ID, revision_id=revision_id)
        assert refused.value.code == "human_action_required"


def test_the_summary_names_the_current_revision_and_the_waiting_proposal_without_text() -> None:
    w = world()
    assert reference_summary(w.board_reference.read(PERSON, BOARD_ID)) == {
        "current": None,
        "pending_proposal": None,
    }
    w.board_reference.write(PERSON, BOARD_ID, "Guidance.")
    propose(w, WORKER, "Idea.")
    summary = reference_summary(w.board_reference.read(PERSON, BOARD_ID))
    current = summary["current"]
    pending = summary["pending_proposal"]
    assert isinstance(current, dict) and isinstance(pending, dict)
    assert (current["revision_number"], pending["revision_number"]) == (1, 2)
    assert "content" not in current and "content" not in pending


# --- what /llms/workflow.md and /llms/rest.md tell a worker ---------------------------------------


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_workflow_says_where_the_material_goes_how_to_propose_it_and_who_decides(
    settings: Settings,
) -> None:
    workflow = workflow_md(settings)
    section = _flat(
        workflow.split("### The board's reference material", 1)[1].split("\n## ", 1)[0]
    )
    for part in (
        "an analysis or a RoadMap run and with a discussion",
        "keeps the text that was current when the thread was opened",
        "`read_instructions` answers it as `reference_material`",
        "part of the `instructions_id`",
        "`409 instructions_changed`",
        "`propose_reference_material` (`boards:write`)",
        "at most 20,000 characters",
        "until a signed-in person approves it, and no key approves or rejects one",
        REFERENCE_SHARING_RULE,
    ):
        assert part in section, part
    rules = _flat(workflow.split("## Rules that never change", 1)[1].split("\n## ", 1)[0])
    assert "approving or rejecting a board's reference material" in rules
    assert "`GET /api/v1/boards/{board_id}/reference-material`" in rest_md(settings)
