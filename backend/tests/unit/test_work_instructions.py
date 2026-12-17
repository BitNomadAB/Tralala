"""A person's saved work instructions (``WorkInstructionService`` on the registry fakes): their own
rows only, a name once per person, at most twenty, never through a key; and a Loop that took one
keeps its copy when the saved row changes."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import count

import pytest
from pydantic import ValidationError

from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailure
from app.schemas.work_instructions import SavedWorkInstructionCreate, SavedWorkInstructionUpdate
from app.services.loop_work_instruction import (
    DEFAULT_WORK_INSTRUCTION,
    LoopWorkInstructionService,
)
from app.services.work_instructions import SAVED_WORK_INSTRUCTIONS_MAX, WorkInstructionService
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    loop_row,
)
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState, actor_row

NOW = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
STAMP = "2026-12-03T09:00:00Z"
LATER = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
MERGE = "Merge to main when every gate passes, and push; never deploy."
ADA = ActorContext(
    actor_id="user-ada", actor_type="user", actor_name="Ada", scopes=frozenset(), role="member"
)
BOB = ActorContext(actor_id="user-bob", actor_type="user", actor_name="Bob", scopes=frozenset())
ADA_KEY = ADA.__replace__(scopes=frozenset({"loops:read", "loops:write"}), credential_id="k1")
AGENT = ActorContext(
    actor_id="agent-1",
    actor_type="agent",
    actor_name="Worker",
    scopes=frozenset(),
    credential_id="k2",
)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def world() -> tuple[WorkInstructionService, FakeRegistryUnitOfWork, Clock]:
    state = RegistryState()
    for actor in ("user-ada", "user-bob", "agent-1"):
        state.actors[actor] = actor_row(actor)
    store = FakeRegistryUnitOfWork(state)
    ids = count(1)
    clock = Clock()
    service = WorkInstructionService(store, clock=clock, new_id=lambda: f"wi-{next(ids)}")
    return service, store, clock


def test_a_person_saves_lists_edits_and_deletes_their_own() -> None:
    service, store, clock = world()
    saved = service.create(ADA, "  Merge ", f"{MERGE}\n")
    assert saved == {
        "id": "wi-1",
        "name": "Merge",
        "text": MERGE,
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    service.create(ADA, "branch only", "Stay on the branch.")
    assert [entry["name"] for entry in service.list(ADA)] == ["branch only", "Merge"]
    clock.now = LATER
    renamed = service.update(ADA, "wi-1", name="Merge and push")
    assert (renamed["name"], renamed["text"], renamed["updated_at"]) == (
        "Merge and push",
        MERGE,
        "2026-12-03T10:00:00Z",
    )
    retexted = service.update(ADA, "wi-1", text="Merge only.")
    assert (retexted["name"], retexted["text"]) == ("Merge and push", "Merge only.")
    assert service.delete(ADA, "wi-1") == {"id": "wi-1", "deleted": True}
    assert [entry["id"] for entry in service.list(ADA)] == ["wi-2"]
    assert store.state.work_instructions["wi-2"].actor_id == "user-ada"


def test_an_unchanged_edit_writes_nothing() -> None:
    service, store, clock = world()
    service.create(ADA, "Merge", MERGE)
    clock.now = LATER
    same = service.update(ADA, "wi-1", name=" Merge ", text=MERGE)
    assert same["updated_at"] == STAMP
    assert store.state.work_instructions["wi-1"].updated_at == STAMP


def test_another_persons_instruction_is_not_found_and_not_listed() -> None:
    service, store, _ = world()
    service.create(ADA, "Merge", MERGE)
    assert service.list(BOB) == []
    for attempt in (
        lambda: service.update(BOB, "wi-1", name="Mine now"),
        lambda: service.delete(BOB, "wi-1"),
        lambda: service.update(ADA, "wi-404", name="Nothing"),
    ):
        with pytest.raises(NotFound) as missing:
            attempt()
        assert (missing.value.status_code, missing.value.code) == (
            404,
            "work_instruction_not_found",
        )
    assert store.state.work_instructions["wi-1"].name == "Merge"


def test_a_name_is_a_persons_once_whatever_its_case() -> None:
    service, store, _ = world()
    service.create(ADA, "Merge", MERGE)
    with pytest.raises(Conflict) as taken:
        service.create(ADA, "MERGE", "Something else.")
    assert (taken.value.status_code, taken.value.code) == (409, "work_instruction_name_taken")
    assert taken.value.details == {"name": "MERGE"}
    service.create(ADA, "Branch", "Stay on the branch.")
    with pytest.raises(Conflict) as renamed:
        service.update(ADA, "wi-3", name="merge")
    assert renamed.value.code == "work_instruction_name_taken"
    # Another person may use the same name.
    assert service.create(BOB, "Merge", MERGE)["name"] == "Merge"
    assert len(store.state.work_instructions) == 3


def test_a_person_keeps_at_most_twenty() -> None:
    service, store, _ = world()
    assert SAVED_WORK_INSTRUCTIONS_MAX == 20
    for number in range(SAVED_WORK_INSTRUCTIONS_MAX):
        service.create(ADA, f"Instruction {number}", "Stay on the branch.")
    with pytest.raises(Conflict) as full:
        service.create(ADA, "One more", "Stay on the branch.")
    assert (full.value.status_code, full.value.code) == (409, "work_instruction_limit")
    assert full.value.details == {"limit": 20, "count": 20}
    assert store.rollbacks == 1
    assert len(service.list(ADA)) == 20
    # The limit is per person.
    assert service.create(BOB, "One more", "Stay on the branch.")["name"] == "One more"


def test_a_breach_of_a_limit_names_each_field_and_rule() -> None:
    service, store, _ = world()
    with pytest.raises(ValidationFailure) as refused:
        service.create(ADA, "n" * 61, " ")
    assert (refused.value.status_code, refused.value.code) == (422, "work_instruction_invalid")
    assert refused.value.details is not None
    assert refused.value.details["fields"] == [
        {"field": "name", "rule": "chars"},
        {"field": "text", "rule": "missing"},
    ]
    service.create(ADA, "Merge", MERGE)
    with pytest.raises(ValidationFailure) as edited:
        service.update(ADA, "wi-1", name="two\nlines", text="t" * 1001)
    assert edited.value.code == "work_instruction_invalid"
    assert store.state.work_instructions["wi-1"].name == "Merge"


def test_a_key_never_reaches_the_list_whoever_owns_it() -> None:
    service, store, _ = world()
    service.create(ADA, "Merge", MERGE)
    for actor in (ADA_KEY, AGENT):
        with pytest.raises(Forbidden) as listed:
            service.list(actor)
        with pytest.raises(Forbidden) as created:
            service.create(actor, "Push", "Push the branch.")
        with pytest.raises(Forbidden) as updated:
            service.update(actor, "wi-1", name="Push")
        with pytest.raises(Forbidden) as deleted:
            service.delete(actor, "wi-1")
        for refused in (listed, created, updated, deleted):
            assert refused.value.code == "human_action_required"
    assert list(store.state.work_instructions) == ["wi-1"]


def test_a_loop_keeps_its_copy_when_the_saved_instruction_changes_or_goes() -> None:
    service, _, _ = world()
    saved = service.create(ADA, "Merge", MERGE)
    board = BoardState()
    board.loops = {"loop-a": loop_row("loop-a", stage="in_progress")}
    loops = LoopWorkInstructionService(
        FakeBoardChecks(), FakeBoardUnitOfWork(board), clock=lambda: NOW
    )
    person = ADA.__replace__(scopes=frozenset({"loops:read", "loops:write"}))
    loops.write(
        person, BOARD_ID, loop_id="loop-a", mode="custom", name=saved["name"], text=saved["text"]
    )
    service.update(ADA, saved["id"], name="Renamed", text="Deploy at once.")
    service.delete(ADA, saved["id"])
    assert loops.read(
        BOB.__replace__(scopes=frozenset({"loops:read"})), BOARD_ID, loop_id="loop-a"
    ) == {
        "mode": "custom",
        "name": "Merge",
        "text": MERGE,
        "is_default": False,
        "default_text": DEFAULT_WORK_INSTRUCTION,
    }


def test_the_request_models_bound_the_fields_and_reject_unknown_ones() -> None:
    assert SavedWorkInstructionCreate.model_validate({"name": "M", "text": "T"}).name == "M"
    assert SavedWorkInstructionUpdate.model_validate({"text": "T"}).name is None
    for body in ({"name": "M"}, {"name": "M", "text": "T", "id": "x"}):
        with pytest.raises(ValidationError):
            SavedWorkInstructionCreate.model_validate(body)
    for body in ({}, {"name": "M", "mode": "custom"}, {"text": "t" * 4001}):
        with pytest.raises(ValidationError):
            SavedWorkInstructionUpdate.model_validate(body)
