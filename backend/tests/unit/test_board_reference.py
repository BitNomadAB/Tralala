"""A board's reference material on the fakes: a person's text is current at once, a key's only a
proposal, and only a person approves or rejects one, bound to the exact proposal it names."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from app.core.context import SCOPES, ActorContext
from app.core.errors import ApiError, Conflict, Forbidden, NotFound, ValidationFailure
from app.services.board_reference import (
    PROPOSAL_CLOSED,
    REFERENCE_CHANGED,
    REFERENCE_MAX_CHARACTERS,
    REFERENCE_TOO_LONG,
    BoardReferenceService,
    current_material,
    material_block,
)
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardRepositories,
    FakeBoardUnitOfWork,
)

NOW = "2026-12-14T10:00:00Z"
ADA = ActorContext(
    actor_id="actor-ada", actor_type="user", actor_name="Ada", scopes=frozenset(SCOPES)
)
# A person's own key: a user identity, but it came through a key.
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
    service: BoardReferenceService
    state: BoardState


def world() -> World:
    state = BoardState()
    service = BoardReferenceService(
        FakeBoardChecks(), FakeBoardUnitOfWork(state), clock=clock_at(NOW), new_id=Ids()
    )
    return World(service, state)


def statuses(w: World) -> list[tuple[int, str]]:
    return [(row.revision_number, row.status) for row in w.state.reference]


def test_a_persons_write_is_current_at_once() -> None:
    w = world()
    written = w.service.write(ADA, BOARD_ID, "Use British spelling.")
    assert written["written"]["status"] == "current"
    assert written["written"]["author_name"] == "Ada"
    assert written["current"] is not None
    assert written["current"]["content"] == "Use British spelling."
    assert written["pending"] is None
    assert written["max_characters"] == REFERENCE_MAX_CHARACTERS


def test_a_persons_second_write_supersedes_the_first() -> None:
    w = world()
    first = w.service.write(ADA, BOARD_ID, "One.")["written"]
    second = w.service.write(ADA, BOARD_ID, "Two.", first["id"])
    assert second["current"] is not None and second["current"]["content"] == "Two."
    assert statuses(w) == [(1, "superseded"), (2, "current")]


def test_a_keys_write_is_a_proposal_and_leaves_the_current_text() -> None:
    w = world()
    first = w.service.write(ADA, BOARD_ID, "Current text.")["written"]
    proposed = w.service.write(WORKER, BOARD_ID, "Proposed text.")
    assert proposed["written"]["status"] == "proposed"
    assert proposed["current"] is not None and proposed["current"]["id"] == first["id"]
    assert proposed["pending"] is not None and proposed["pending"]["content"] == "Proposed text."
    assert statuses(w) == [(1, "current"), (2, "proposed")]


@pytest.mark.parametrize("key", [WORKER, ADMIN_KEY, ADA_KEY], ids=["worker", "admin", "own-key"])
def test_every_key_only_proposes_also_with_boards_admin(key: ActorContext) -> None:
    w = world()
    written = w.service.write(key, BOARD_ID, "From a key.")
    assert written["written"]["status"] == "proposed"
    assert written["current"] is None


def test_a_second_key_proposal_supersedes_the_first() -> None:
    w = world()
    w.service.write(WORKER, BOARD_ID, "First idea.")
    second = w.service.write(ADMIN_KEY, BOARD_ID, "Second idea.")
    assert second["pending"] is not None and second["pending"]["content"] == "Second idea."
    assert statuses(w) == [(1, "superseded"), (2, "proposed")]


def test_the_same_text_again_stores_nothing_new() -> None:
    w = world()
    first = w.service.write(ADA, BOARD_ID, "Same.")["written"]
    again = w.service.write(ADA, BOARD_ID, "Same.", first["id"])
    assert again["written"]["id"] == first["id"]
    w.service.write(WORKER, BOARD_ID, "Idea.")
    w.service.write(WORKER, BOARD_ID, "Idea.")
    assert statuses(w) == [(1, "current"), (2, "proposed")]


def test_a_stale_expected_revision_is_refused_as_document_stale() -> None:
    w = world()
    first = w.service.write(ADA, BOARD_ID, "One.")["written"]
    w.service.write(ADA, BOARD_ID, "Two.", first["id"])
    with pytest.raises(Conflict) as stale:
        w.service.write(ADA, BOARD_ID, "Three.", first["id"])
    assert stale.value.code == "document_stale"
    assert stale.value.status_code == 409
    with pytest.raises(Conflict) as key_stale:
        w.service.write(WORKER, BOARD_ID, "Idea.", first["id"])
    assert key_stale.value.code == "document_stale"


def test_a_person_names_the_revision_once_there_is_one_and_a_key_need_not() -> None:
    w = world()
    w.service.write(ADA, BOARD_ID, "One.")
    with pytest.raises(Conflict) as unnamed:
        w.service.write(ADA, BOARD_ID, "Two.")
    assert unnamed.value.code == "document_stale"
    assert w.service.write(WORKER, BOARD_ID, "Idea.")["written"]["status"] == "proposed"


def test_text_over_the_limit_is_refused_with_422() -> None:
    w = world()
    w.service.write(ADA, BOARD_ID, "x" * REFERENCE_MAX_CHARACTERS)
    with pytest.raises(ValidationFailure) as too_long:
        w.service.write(WORKER, BOARD_ID, "x" * (REFERENCE_MAX_CHARACTERS + 1))
    assert too_long.value.status_code == 422
    assert too_long.value.code == REFERENCE_TOO_LONG


def test_writing_needs_boards_write_and_reading_boards_read() -> None:
    w = world()
    with pytest.raises(Forbidden):
        w.service.write(READER, BOARD_ID, "Idea.")
    assert w.service.read(READER, BOARD_ID)["current"] is None


def test_a_person_approves_the_open_proposal_and_it_becomes_current() -> None:
    w = world()
    w.service.write(ADA, BOARD_ID, "Old.")
    proposal = w.service.write(WORKER, BOARD_ID, "New.")["written"]
    approved = w.service.approve(ADA, BOARD_ID, revision_id=proposal["id"])
    assert approved["current"] is not None
    assert approved["current"]["id"] == proposal["id"]
    assert approved["current"]["decided_by_name"] == "Ada"
    assert approved["current"]["decided_at"] == NOW
    assert approved["pending"] is None
    assert statuses(w) == [(1, "superseded"), (2, "current")]


def test_a_person_rejects_the_open_proposal_and_the_current_text_stays() -> None:
    w = world()
    current = w.service.write(ADA, BOARD_ID, "Old.")["written"]
    proposal = w.service.write(WORKER, BOARD_ID, "New.")["written"]
    rejected = w.service.reject(ADA, BOARD_ID, revision_id=proposal["id"])
    assert rejected["current"] is not None and rejected["current"]["id"] == current["id"]
    assert rejected["pending"] is None
    assert statuses(w) == [(1, "current"), (2, "rejected")]
    row = w.state.reference[1]
    assert row.decided_by_name == "Ada" and row.decided_at == NOW


@pytest.mark.parametrize(
    "key", [WORKER, ADMIN_KEY, ADA_KEY], ids=["worker", "boards-admin", "own-key"]
)
def test_approve_and_reject_refuse_every_key_as_human_action_required(key: ActorContext) -> None:
    w = world()
    proposal = w.service.write(WORKER, BOARD_ID, "New.")["written"]
    for decide in (w.service.approve, w.service.reject):
        with pytest.raises(Forbidden) as refused:
            decide(key, BOARD_ID, revision_id=proposal["id"])
        assert refused.value.code == "human_action_required"
    assert statuses(w) == [(1, "proposed")]


def test_approving_a_proposal_that_was_replaced_is_refused() -> None:
    w = world()
    first = w.service.write(WORKER, BOARD_ID, "First idea.")["written"]
    w.service.write(WORKER, BOARD_ID, "Second idea.")
    for decide in (w.service.approve, w.service.reject):
        with pytest.raises(Conflict) as closed:
            decide(ADA, BOARD_ID, revision_id=first["id"])
        assert closed.value.code == PROPOSAL_CLOSED
        assert closed.value.status_code == 409


def test_a_proposal_names_the_current_text_it_was_written_over() -> None:
    w = world()
    assert w.service.write(WORKER, BOARD_ID, "Over nothing.")["written"]["base_revision_id"] is None
    current = w.service.write(ADA, BOARD_ID, "Current text.")["written"]
    assert current["base_revision_id"] is None
    proposal = w.service.write(WORKER, BOARD_ID, "Proposed text.")["written"]
    assert proposal["base_revision_id"] == current["id"]


def test_approving_a_proposal_after_a_persons_edit_is_refused_as_reference_changed() -> None:
    w = world()
    first = w.service.write(ADA, BOARD_ID, "Old.")["written"]
    proposal = w.service.write(WORKER, BOARD_ID, "New from a key.")["written"]
    edited = w.service.write(ADA, BOARD_ID, "A person's newer text.", first["id"])["written"]
    with pytest.raises(Conflict) as changed:
        w.service.approve(ADA, BOARD_ID, revision_id=proposal["id"])
    assert changed.value.status_code == 409
    assert changed.value.code == REFERENCE_CHANGED
    assert changed.value.details == {
        "revision_id": proposal["id"],
        "base_revision_id": first["id"],
        "current_revision_id": edited["id"],
    }
    # Nothing moved: the person's text stays current and the proposal stays open to reject.
    assert statuses(w) == [(1, "superseded"), (2, "proposed"), (3, "current")]
    rejected = w.service.reject(ADA, BOARD_ID, revision_id=proposal["id"])
    assert rejected["current"] is not None and rejected["current"]["id"] == edited["id"]


def test_a_proposal_written_over_no_material_is_refused_once_a_person_wrote_some() -> None:
    w = world()
    proposal = w.service.write(WORKER, BOARD_ID, "New from a key.")["written"]
    w.service.write(ADA, BOARD_ID, "A person's text.")
    with pytest.raises(Conflict) as changed:
        w.service.approve(ADA, BOARD_ID, revision_id=proposal["id"])
    assert changed.value.code == REFERENCE_CHANGED


def test_an_unchanged_base_still_approves() -> None:
    w = world()
    w.service.write(ADA, BOARD_ID, "Old.")
    proposal = w.service.write(WORKER, BOARD_ID, "New.")["written"]
    # The same text again changes nothing, so the base is still current.
    current = w.service.read(ADA, BOARD_ID)["current"]
    assert current is not None
    w.service.write(ADA, BOARD_ID, "Old.", current["id"])
    approved = w.service.approve(ADA, BOARD_ID, revision_id=proposal["id"])
    assert approved["current"] is not None and approved["current"]["id"] == proposal["id"]


def test_a_proposal_stored_before_its_base_was_recorded_approves_as_before() -> None:
    w = world()
    w.service.write(ADA, BOARD_ID, "Old.")
    proposal = w.service.write(WORKER, BOARD_ID, "New.")["written"]
    # As a row written before revision 0033: no base, written after the current text.
    w.state.reference[1] = w.state.reference[1].__replace__(base_revision_id=None)
    approved = w.service.approve(ADA, BOARD_ID, revision_id=proposal["id"])
    assert approved["current"] is not None and approved["current"]["id"] == proposal["id"]


def test_a_decided_proposal_cannot_be_decided_again_and_a_current_text_is_no_proposal() -> None:
    w = world()
    current = w.service.write(ADA, BOARD_ID, "Old.")["written"]
    proposal = w.service.write(WORKER, BOARD_ID, "New.")["written"]
    w.service.reject(ADA, BOARD_ID, revision_id=proposal["id"])
    with pytest.raises(Conflict):
        w.service.approve(ADA, BOARD_ID, revision_id=proposal["id"])
    with pytest.raises(Conflict):
        w.service.approve(ADA, BOARD_ID, revision_id=current["id"])
    with pytest.raises(NotFound):
        w.service.approve(ADA, BOARD_ID, revision_id="no-such-revision")


def test_approving_writes_an_activity_entry_naming_the_person() -> None:
    w = world()
    proposal = w.service.write(WORKER, BOARD_ID, "New.")["written"]
    w.service.approve(ADA, BOARD_ID, revision_id=proposal["id"])
    entry = w.state.activity[-1]
    assert entry.action == "board.reference_approved"
    assert entry.actor_id == "actor-ada" and entry.actor_type == "user"
    assert entry.entity_type == "board_reference" and entry.entity_id == proposal["id"]
    changes = json.loads(entry.changes_json)
    assert changes["actor_name"] == "Ada"
    assert "content" not in changes
    actions = [row.action for row in w.state.activity]
    assert actions == ["board.reference_proposed", "board.reference_approved"]


def test_an_archived_board_takes_no_write() -> None:
    state = BoardState()
    service = BoardReferenceService(
        FakeBoardChecks(archived=frozenset({BOARD_ID})), FakeBoardUnitOfWork(state)
    )
    with pytest.raises(ApiError):
        service.write(ADA, BOARD_ID, "Text.")


def test_the_prompt_material_is_the_current_revision_and_none_for_an_empty_text() -> None:
    w = world()
    repos = FakeBoardRepositories(w.state)
    assert current_material(repos) is None
    first = w.service.write(ADA, BOARD_ID, "Keep tests on fakes.")["written"]
    w.service.write(WORKER, BOARD_ID, "A proposal is never sent.")
    material = current_material(repos)
    assert material == {
        "revision_id": first["id"],
        "revision_number": 1,
        "content_hash": first["content_hash"],
        "content": "Keep tests on fakes.",
    }
    block = material_block(material)
    assert block is not None and "Keep tests on fakes." in block
    assert "never overrides" in block
    w.service.write(ADA, BOARD_ID, "   ", first["id"])
    assert current_material(repos) is None
    assert material_block(None) is None
