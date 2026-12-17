"""A Loop's work instruction (``LoopWorkInstructionService`` and its pure rules on the board fakes),
the request model that bounds it, and the words the worker surface gives an agent about it."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from itertools import count

import pytest
from pydantic import ValidationError

from app.api.llms_documents import rest_md, workflow_md
from app.api.mcp import INSTRUCTIONS
from app.core.config import Settings
from app.core.context import DECIDE_SCOPE, ActorContext, EditorDecision
from app.core.errors import Conflict, Forbidden, ValidationFailure
from app.db.generated.board import LoopsRow
from app.schemas.work_instructions import LoopWorkInstructionUpdate
from app.services.agent_tools import OBSTACLE_RULE
from app.services.agent_tools_identity import HUMAN_DECISIONS
from app.services.loop_work_instruction import (
    DEFAULT_WORK_INSTRUCTION,
    WORK_INSTRUCTION_NAME_MAX_CHARS,
    WORK_INSTRUCTION_RULE,
    WORK_INSTRUCTION_TEXT_MAX_CHARS,
    LoopWorkInstructionService,
    WorkInstruction,
    WorkInstructionView,
    checked_work_instruction,
    name_problems,
    parse_work_instruction,
    stored_work_instruction,
    text_problems,
    work_instruction_problems,
)
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    loop_row,
)

NOW = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
STAMP = "2026-12-03T09:00:00Z"
LOOP = "loop-a"
SCOPES = frozenset({"loops:read", "loops:write"})
ADA = ActorContext(actor_id="user-ada", actor_type="user", actor_name="Ada", scopes=SCOPES)
KEY = ActorContext(
    actor_id="agent-1", actor_type="agent", actor_name="Worker", scopes=SCOPES, credential_id="k1"
)
EDITOR = ActorContext(
    actor_id="user-ada",
    actor_type="user",
    actor_name="Ada",
    scopes=SCOPES | {DECIDE_SCOPE},
    credential_id="key-9",
    editor_decision=EditorDecision(credential_id="key-9", key_name="Editor"),
)
DEFAULT: WorkInstruction = {
    "mode": "default",
    "name": None,
    "text": DEFAULT_WORK_INSTRUCTION,
    "is_default": True,
}
DEFAULT_VIEW: WorkInstructionView = {**DEFAULT, "default_text": DEFAULT_WORK_INSTRUCTION}
MERGE = "Merge to main when every gate passes, and push; never deploy."


def world(loop: LoopsRow | None = None) -> tuple[LoopWorkInstructionService, BoardState]:
    state = BoardState()
    state.loops = {LOOP: loop or loop_row(LOOP, stage="in_progress")}
    ids = count(1)
    service = LoopWorkInstructionService(
        FakeBoardChecks(),
        FakeBoardUnitOfWork(state),
        clock=lambda: NOW,
        new_id=lambda: f"e{next(ids)}",
    )
    return service, state


def fields(error: ValidationFailure) -> object:
    assert error.details is not None
    return error.details["fields"]


# --- the pure rules ------------------------------------------------------------------------------


def test_the_default_is_one_text_and_null_or_a_broken_value_reads_as_it() -> None:
    assert DEFAULT_WORK_INSTRUCTION == (
        "Work on a branch of this Loop's own: build and commit there as far as you can, and do "
        "not merge it, push it or deploy it. Then go on with the other Loops that have Tickets "
        "assigned to you, each on a branch of its own."
    )
    assert parse_work_instruction(None) == DEFAULT
    broken = (
        "not json",
        "[]",
        '"text"',
        '{"mode": "custom", "text": "x"}',
        '{"mode": "temporary"}',
        '{"mode": "temporary", "text": 3}',
        '{"mode": "other", "text": "x"}',
        '{"mode": "default", "text": "x"}',
    )
    for raw in broken:
        assert parse_work_instruction(raw) == DEFAULT, raw


def test_the_two_stored_shapes_read_back_as_they_were_written() -> None:
    custom: WorkInstruction = {
        "mode": "custom",
        "name": "Merge",
        "text": MERGE,
        "is_default": False,
    }
    temporary: WorkInstruction = {
        "mode": "temporary",
        "name": None,
        "text": "Only a spike.",
        "is_default": False,
    }
    assert stored_work_instruction(DEFAULT) is None
    for instruction in (custom, temporary):
        stored = stored_work_instruction(instruction)
        assert stored is not None
        assert parse_work_instruction(stored) == instruction
    assert json.loads(stored_work_instruction(temporary) or "") == {
        "mode": "temporary",
        "text": "Only a spike.",
    }


def test_a_name_is_one_line_of_1_to_60_characters_once_trimmed() -> None:
    assert name_problems("  " + "n" * WORK_INSTRUCTION_NAME_MAX_CHARS + "  ") == []
    rules = [
        (problem.field, problem.rule)
        for value in ("   ", "a\nb", "n" * (WORK_INSTRUCTION_NAME_MAX_CHARS + 1))
        for problem in name_problems(value)
    ]
    assert rules == [("name", "missing"), ("name", "lines"), ("name", "chars")]
    (too_long,) = name_problems("n" * 61)
    assert too_long.message == "name: 61 characters, at most 60."


def test_a_text_is_1_to_1000_characters_once_trimmed_on_any_number_of_lines() -> None:
    assert WORK_INSTRUCTION_TEXT_MAX_CHARS == 1000
    assert text_problems(" " + "t" * WORK_INSTRUCTION_TEXT_MAX_CHARS + "\n") == []
    # The text is for an agent: paths, code and more lines are fine.
    assert text_problems("Use `git switch -c` in backend/app.\nThen commit.") == []
    assert [problem.rule for problem in text_problems(" \n ")] == ["missing"]
    (too_long,) = text_problems("t" * 1001)
    assert (too_long.rule, too_long.message) == ("chars", "text: 1001 characters, at most 1000.")


def test_each_mode_takes_its_own_fields_and_nothing_else() -> None:
    def rules(mode: str, name: str | None, text: str | None) -> list[tuple[str, str]]:
        return [(p.field, p.rule) for p in work_instruction_problems(mode, name, text)]

    assert rules("default", None, None) == []
    assert rules("custom", "Merge", MERGE) == []
    assert rules("temporary", None, MERGE) == []
    assert rules("default", "Merge", MERGE) == [("name", "not_allowed"), ("text", "not_allowed")]
    assert rules("temporary", "Merge", MERGE) == [("name", "not_allowed")]
    assert rules("custom", None, None) == [("name", "missing"), ("text", "missing")]
    assert rules("custom", "", " ") == [("name", "missing"), ("text", "missing")]
    assert rules("temporary", None, None) == [("text", "missing")]
    assert rules("later", None, None) == [("mode", "unknown")]


def test_a_checked_instruction_is_trimmed_and_a_breach_names_each_field_and_rule() -> None:
    assert checked_work_instruction("custom", "  Merge ", f" {MERGE}\n") == {
        "mode": "custom",
        "name": "Merge",
        "text": MERGE,
        "is_default": False,
    }
    assert checked_work_instruction("default", None, None) == DEFAULT
    with pytest.raises(ValidationFailure) as refused:
        checked_work_instruction("custom", "a\nb", "t" * 1001)
    assert (refused.value.status_code, refused.value.code) == (422, "work_instruction_invalid")
    assert refused.value.details == {
        "errors": ["name: more than one line.", "text: 1001 characters, at most 1000."],
        "error_count": 2,
        "fields": [{"field": "name", "rule": "lines"}, {"field": "text", "rule": "chars"}],
    }


# --- reading and writing a Loop's instruction ----------------------------------------------------


def test_a_loop_nobody_chose_for_reads_the_default_with_loops_read() -> None:
    service, _ = world()
    assert service.read(KEY, BOARD_ID, loop_id=LOOP) == DEFAULT_VIEW
    with pytest.raises(Forbidden):
        service.read(KEY.__replace__(scopes=frozenset()), BOARD_ID, loop_id=LOOP)


def test_a_person_chooses_each_mode_and_the_loop_holds_a_copy() -> None:
    service, state = world()
    custom = service.write(ADA, BOARD_ID, loop_id=LOOP, mode="custom", name=" Merge ", text=MERGE)
    assert custom == {
        "mode": "custom",
        "name": "Merge",
        "text": MERGE,
        "is_default": False,
        "default_text": DEFAULT_WORK_INSTRUCTION,
    }
    stored = state.loops[LOOP].work_instruction_json
    assert stored is not None
    assert json.loads(stored) == {"mode": "custom", "name": "Merge", "text": MERGE}
    assert (state.loops[LOOP].version, state.loops[LOOP].updated_at) == (1, STAMP)
    # Another reader, a key among them, reads the text the Loop holds.
    assert service.read(KEY, BOARD_ID, loop_id=LOOP) == custom
    temporary = service.write(ADA, BOARD_ID, loop_id=LOOP, mode="temporary", text="Only a spike.")
    assert temporary == {
        "mode": "temporary",
        "name": None,
        "text": "Only a spike.",
        "is_default": False,
        "default_text": DEFAULT_WORK_INSTRUCTION,
    }
    assert service.write(ADA, BOARD_ID, loop_id=LOOP, mode="default") == DEFAULT_VIEW
    assert state.loops[LOOP].work_instruction_json is None


@pytest.mark.parametrize(
    ("mode", "name", "text"),
    [("default", None, None), ("custom", "Merge", MERGE), ("temporary", None, "Only a spike.")],
)
def test_the_answer_carries_the_default_text_whatever_the_loop_holds(
    mode: str, name: str | None, text: str | None
) -> None:
    service, _ = world()
    written = service.write(ADA, BOARD_ID, loop_id=LOOP, mode=mode, name=name, text=text)
    read = service.read(KEY, BOARD_ID, loop_id=LOOP)
    assert written["default_text"] == read["default_text"] == DEFAULT_WORK_INSTRUCTION
    assert (written["mode"], read["mode"]) == (mode, mode)
    # Choosing what the Loop already holds answers the same view.
    assert service.write(
        ADA, BOARD_ID, loop_id=LOOP, mode=mode, name=name, text=text
    ) == written == read


def test_the_activity_entry_names_the_mode_and_never_the_text() -> None:
    service, state = world()
    service.write(ADA, BOARD_ID, loop_id=LOOP, mode="custom", name="Merge", text=MERGE)
    (entry,) = state.activity
    assert (entry.action, entry.entity_type, entry.entity_id, entry.actor_id) == (
        "loop.work_instruction_changed",
        "loop",
        LOOP,
        "user-ada",
    )
    assert json.loads(entry.changes_json) == {"mode": "custom", "before_mode": "default"}
    assert MERGE not in entry.changes_json
    assert "Merge" not in entry.changes_json
    # The same choice again changes nothing, and neither does the default on a default Loop.
    service.write(ADA, BOARD_ID, loop_id=LOOP, mode="custom", name="Merge", text=MERGE)
    assert len(state.activity) == 1
    fresh, fresh_state = world()
    fresh.write(ADA, BOARD_ID, loop_id=LOOP, mode="default")
    assert fresh_state.activity == []


@pytest.mark.parametrize("stage", ["draft", "planning", "in_progress", "awaiting_qa"])
def test_a_person_chooses_at_every_stage_and_a_key_never_does(stage: str) -> None:
    service, state = world(loop_row(LOOP, stage=stage))
    for actor in (KEY, EDITOR):
        with pytest.raises(Forbidden) as refused:
            service.write(actor, BOARD_ID, loop_id=LOOP, mode="temporary", text="Push it.")
        assert refused.value.code == "human_action_required"
    assert state.loops[LOOP].work_instruction_json is None
    assert service.write(ADA, BOARD_ID, loop_id=LOOP, mode="temporary", text="Push it.")[
        "mode"
    ] == "temporary"


def test_writing_needs_loops_write_a_writable_loop_and_a_valid_choice() -> None:
    service, state = world()
    with pytest.raises(Forbidden):
        service.write(
            ADA.__replace__(scopes=frozenset({"loops:read"})),
            BOARD_ID,
            loop_id=LOOP,
            mode="default",
        )
    with pytest.raises(ValidationFailure) as invalid:
        service.write(ADA, BOARD_ID, loop_id=LOOP, mode="temporary", name="Merge", text="")
    assert invalid.value.code == "work_instruction_invalid"
    assert fields(invalid.value) == [
        {"field": "name", "rule": "not_allowed"},
        {"field": "text", "rule": "missing"},
    ]
    assert state.loops[LOOP].work_instruction_json is None
    for loop in (
        loop_row(LOOP, stage="completed", completed_at=STAMP),
        loop_row(LOOP, stage="cancelled", cancelled_at=STAMP),
        loop_row(LOOP, archived_at=STAMP),
    ):
        closed, closed_state = world(loop)
        with pytest.raises(Conflict) as read_only:
            closed.write(ADA, BOARD_ID, loop_id=LOOP, mode="temporary", text="Push it.")
        assert read_only.value.code == "loop_read_only"
        assert closed_state.loops[LOOP].work_instruction_json is None


def test_the_update_schema_takes_a_mode_and_rejects_unknown_fields() -> None:
    assert LoopWorkInstructionUpdate.model_validate({"mode": "default"}).name is None
    update = LoopWorkInstructionUpdate.model_validate({"mode": "custom", "name": "M", "text": "T"})
    assert (update.mode, update.name, update.text) == ("custom", "M", "T")
    for body in (
        {},
        {"mode": "later"},
        {"mode": "default", "stop": "x"},
        {"mode": "temporary", "text": "t" * 4001},
    ):
        with pytest.raises(ValidationError):
            LoopWorkInstructionUpdate.model_validate(body)


# --- what an agent is told -----------------------------------------------------------------------


def test_the_instructions_give_the_work_instruction_after_the_obstacle_rule() -> None:
    flat = " ".join(INSTRUCTIONS.split())
    assert WORK_INSTRUCTION_RULE in flat
    assert flat.index(OBSTACLE_RULE) < flat.index(WORK_INSTRUCTION_RULE)
    assert "read_loop gives the Loop's work instruction" in WORK_INSTRUCTION_RULE
    assert "the default holds" in WORK_INSTRUCTION_RULE
    assert "The stop list still stops what it names" in WORK_INSTRUCTION_RULE
    assert DEFAULT_WORK_INSTRUCTION not in flat


def test_the_workflow_document_gives_the_work_instruction_where_the_stop_list_is_explained(
    settings: Settings,
) -> None:
    working = workflow_md(settings).split("### Working a Ticket", 1)[1]
    working = " ".join(working.split("### Follow-ups", 1)[0].split())
    assert working.index("`422 not_a_stop`") < working.index("`work_instruction`")
    assert "Keep within it." in working
    assert "The stop list still stops what it names, whatever the work instruction says." in (
        working
    )
    assert "/work-instruction" in rest_md(settings)


def test_whoami_names_writing_the_work_instruction_as_a_persons() -> None:
    assert "writing a Loop's work instruction" in HUMAN_DECISIONS
    assert HUMAN_DECISIONS.index("writing a Loop's stop list") + 1 == HUMAN_DECISIONS.index(
        "writing a Loop's work instruction"
    )
