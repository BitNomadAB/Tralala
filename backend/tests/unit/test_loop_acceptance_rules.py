"""What an acceptance of a Loop's implementation may carry through a key (AGENTS.md rule 11a):
``check_key_channel`` on its own, case by case, and the service's use of it.

The rule reads the actor, the board's mode, whether the Loop has a plan and the acceptance. A
person's own session carries anything; the editor form carries only the plain acceptance that hands
a Loop with a plan to its QA; a Fasttrack key on a Fasttrack board carries a close and nothing
else."""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path

import pytest

from app.core.context import ActorContext, EditorDecision
from app.core.errors import Forbidden
from app.schemas.loop_qa import ImplementationAcceptance
from app.services.loop_acceptance_rules import (
    ACCEPTING,
    CLOSING_QA_STATUSES,
    FINALIZING,
    check_key_channel,
)
from tests.unit import test_loop_qa_service as qa
from tests.unit.fakes.board import BOARD_ID

SERVICE = Path(__file__).resolve().parents[2] / "app" / "services" / "loop_qa.py"
MAX_BODY_LINES = 70
# What says which channel an actor came through; the method leaves reading it to the rule.
CHANNEL_READS = frozenset({"editor_decision", "credential_id", "through_fasttrack_key"})

PERSON = ActorContext(actor_id="actor-1", actor_type="user", actor_name="Ada")
FORM = PERSON.__replace__(
    credential_id="key-1", editor_decision=EditorDecision(credential_id="key-1", key_name="Laptop")
)
FASTTRACK = PERSON.__replace__(
    credential_id="key-1",
    editor_decision=EditorDecision(
        credential_id="key-1", key_name="Laptop", channel="fasttrack_key"
    ),
)
# A key with no decision of a person behind it: the opening check of the service refuses it; the
# rule holds it to the editor form's limits all the same.
BARE_KEY = PERSON.__replace__(credential_id="key-1")

PLAIN = ImplementationAcceptance(version=1)
WITH_ISSUES = ImplementationAcceptance(version=1, qa_status="tested_with_issues")
PASSED = ImplementationAcceptance(version=1, qa_status="passed")
VERIFIED = ImplementationAcceptance(version=1, qa_status="fasttrack_verified")
UNFINISHED = ImplementationAcceptance(version=1, accept_unfinished=True, unfinished_ids=[])
POC = ImplementationAcceptance(version=1, accept_open_poc_decisions=True)
EVERY = {
    "plain": PLAIN,
    "with-issues": WITH_ISSUES,
    "passed": PASSED,
    "verified": VERIFIED,
    "unfinished": UNFINISHED,
    "poc": POC,
}


def refusal(
    actor: ActorContext, payload: ImplementationAcceptance, *, mode: str, plan_less: bool
) -> Mapping[str, object] | None:
    """The details of the refusal, or None when the rule lets the acceptance through."""
    try:
        check_key_channel(actor, payload, workflow_mode=mode, plan_less=plan_less)
    except Forbidden as error:
        assert error.code == "human_action_required"
        assert error.details is not None
        return error.details
    return None


# --- a person ------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(EVERY))
@pytest.mark.parametrize("mode", ["strict", "fasttrack"])
@pytest.mark.parametrize("plan_less", [False, True])
def test_a_persons_own_session_carries_every_acceptance(
    name: str, mode: str, plan_less: bool
) -> None:
    assert refusal(PERSON, EVERY[name], mode=mode, plan_less=plan_less) is None


# --- the editor form -----------------------------------------------------------------------------


@pytest.mark.parametrize("actor", [FORM, BARE_KEY], ids=["form", "bare-key"])
@pytest.mark.parametrize("name", ["plain", "with-issues"])
@pytest.mark.parametrize("mode", ["strict", "fasttrack"])
def test_the_editor_form_carries_the_plain_acceptance_of_a_loop_with_a_plan(
    actor: ActorContext, name: str, mode: str
) -> None:
    assert refusal(actor, EVERY[name], mode=mode, plan_less=False) is None


@pytest.mark.parametrize("actor", [FORM, BARE_KEY], ids=["form", "bare-key"])
@pytest.mark.parametrize("name", ["passed", "verified", "unfinished", "poc"])
@pytest.mark.parametrize("mode", ["strict", "fasttrack"])
def test_the_editor_form_is_refused_what_closes_a_loop_or_lets_work_go(
    actor: ActorContext, name: str, mode: str
) -> None:
    assert refusal(actor, EVERY[name], mode=mode, plan_less=False) == {
        "action": FINALIZING,
        "actor_type": "user",
    }


@pytest.mark.parametrize("actor", [FORM, BARE_KEY], ids=["form", "bare-key"])
@pytest.mark.parametrize("name", sorted(EVERY))
def test_the_editor_form_is_refused_a_loop_without_a_plan(actor: ActorContext, name: str) -> None:
    assert refusal(actor, EVERY[name], mode="strict", plan_less=True) == {
        "action": FINALIZING,
        "actor_type": "user",
    }


# --- a Fasttrack key -----------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(EVERY))
def test_a_fasttrack_key_closes_a_loop_without_a_plan(name: str) -> None:
    assert refusal(FASTTRACK, EVERY[name], mode="fasttrack", plan_less=True) is None


def test_a_fasttrack_key_closes_a_loop_with_a_plan_as_fasttrack_verified() -> None:
    assert refusal(FASTTRACK, VERIFIED, mode="fasttrack", plan_less=False) is None
    leaving = VERIFIED.model_copy(
        update={"accept_unfinished": True, "unfinished_ids": [], "accept_open_poc_decisions": True}
    )
    assert refusal(FASTTRACK, leaving, mode="fasttrack", plan_less=False) is None


@pytest.mark.parametrize("name", ["plain", "with-issues", "passed", "unfinished", "poc"])
def test_a_fasttrack_key_is_refused_formal_qa_and_the_plain_acceptance(name: str) -> None:
    assert refusal(FASTTRACK, EVERY[name], mode="fasttrack", plan_less=False) == {
        "action": ACCEPTING,
        "actor_type": "user",
    }


@pytest.mark.parametrize("name", ["passed", "verified", "unfinished", "poc"])
def test_a_fasttrack_key_on_another_board_is_held_to_the_forms_limits(name: str) -> None:
    """The service's board gate refuses such a context before the rule is asked; the rule does
    not open a close to it either."""
    assert refusal(FASTTRACK, EVERY[name], mode="strict", plan_less=False) == {
        "action": FINALIZING,
        "actor_type": "user",
    }
    assert refusal(FASTTRACK, PLAIN, mode="strict", plan_less=True) == {
        "action": FINALIZING,
        "actor_type": "user",
    }


def test_the_statuses_that_close_a_loop_are_the_two_that_decide_its_qa() -> None:
    assert sorted(CLOSING_QA_STATUSES) == ["fasttrack_verified", "passed"]


# --- the service asks the rule -------------------------------------------------------------------


def _method(source: str, name: str) -> ast.FunctionDef:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"no function {name}")


def _body_lines(function: ast.FunctionDef) -> int:
    """The lines of the body after the docstring."""
    first = function.body[0]
    documented = (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    )
    start = function.body[1] if documented else first
    return (function.end_lineno or start.lineno) - start.lineno + 1


def _problems(source: str) -> list[str]:
    """What keeps ``accept_implementation`` from being a short series of named steps that asks
    the one rule about the key."""
    function = _method(source, "accept_implementation")
    problems: list[str] = []
    asked = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "check_key_channel"
    ]
    if len(asked) != 1:
        problems.append(f"asks check_key_channel {len(asked)} times, not once")
    placed = [
        block.body[:index]
        for block in function.body
        if isinstance(block, ast.With)
        for index, statement in enumerate(block.body)
        if isinstance(statement, ast.Expr) and any(statement.value is call for call in asked)
    ]
    if asked and not placed:
        problems.append("asks check_key_channel under a condition, not as a step of its write")
    if any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "self"
        for before in placed
        for statement in before
        for node in ast.walk(statement)
    ):
        problems.append("runs a step of its own before it asks check_key_channel")
    if any(
        isinstance(node, ast.Attribute) and node.attr in CHANNEL_READS
        for node in ast.walk(function)
    ):
        problems.append("reads the key's channel itself")
    lines = _body_lines(function)
    if lines > MAX_BODY_LINES:
        problems.append(f"body is {lines} lines, more than {MAX_BODY_LINES}")
    return problems


def test_the_service_asks_the_one_rule_and_stays_a_short_series_of_steps() -> None:
    assert _problems(SERVICE.read_text(encoding="utf-8")) == []


INLINE = """
class LoopQaService:
    def accept_implementation(self, actor, board_id, loop_id, payload):
        \"\"\"Accept.\"\"\"
        actor.require_person_or_editor_decision("Accepting")
        if actor.credential_id is not None:
            granted = actor.editor_decision
            if granted is None:
                raise Forbidden("no")
        return {}
"""
TWICE = """
class LoopQaService:
    def accept_implementation(self, actor, board_id, loop_id, payload):
        with self.store.writer(board_id) as repos:
            check_key_channel(actor, payload, workflow_mode="strict", plan_less=False)
            check_key_channel(actor, payload, workflow_mode="strict", plan_less=True)
            return {}
"""


CONDITIONAL = """
class LoopQaService:
    def accept_implementation(self, actor, board_id, loop_id, payload):
        with self.store.writer(board_id) as repos:
            if payload.accepted:
                check_key_channel(actor, payload, workflow_mode="strict", plan_less=False)
            return {}
"""
LATE = """
class LoopQaService:
    def accept_implementation(self, actor, board_id, loop_id, payload):
        with self.store.writer(board_id) as repos:
            settled = self._settle_with_plan(repos, loop_id, actor, payload)
            check_key_channel(actor, payload, workflow_mode="strict", plan_less=False)
            return settled
"""
ASKING_ITSELF = """
class LoopQaService:
    def accept_implementation(self, actor, board_id, loop_id, payload):
        with self.store.writer(board_id) as repos:
            check_key_channel(actor, payload, workflow_mode="strict", plan_less=False)
            if actor.through_fasttrack_key:
                return {}
            return self._hand_to_qa(repos, loop_id)
"""


def test_the_guard_names_a_rule_asked_under_a_condition_or_after_a_step() -> None:
    assert _problems(CONDITIONAL) == [
        "asks check_key_channel under a condition, not as a step of its write"
    ]
    assert _problems(LATE) == ["runs a step of its own before it asks check_key_channel"]
    assert _problems(ASKING_ITSELF) == ["reads the key's channel itself"]


FASTTRACK_ADA = qa.ADA.__replace__(
    credential_id="key-1",
    editor_decision=EditorDecision(
        credential_id="key-1", key_name="Laptop", channel="fasttrack_key"
    ),
)


@pytest.mark.parametrize(
    "fields", [{}, {"qa_status": "tested_with_issues"}], ids=["plain", "with-issues"]
)
def test_the_service_refuses_a_fasttrack_key_that_hands_a_loop_to_its_qa(
    tmp_path: Path, fields: dict[str, str]
) -> None:
    """On a Fasttrack board only the rule stands in the way here: the board gate lets the key
    through, and nothing is finalized on the way to QA. Nothing is written."""
    service, state, _ = qa.make(tmp_path, workflow_mode="fasttrack")
    payload = ImplementationAcceptance.model_validate({"version": 1, **fields})

    with pytest.raises(Forbidden) as error:
        service.accept_implementation(FASTTRACK_ADA, BOARD_ID, loop_id=qa.LOOP, payload=payload)

    assert error.value.code == "human_action_required"
    assert error.value.details == {"action": ACCEPTING, "actor_type": "user"}
    assert state.approvals == []
    assert state.qa_cycles == {}
    assert state.loops[qa.LOOP].stage == "in_progress"


def test_the_service_gives_the_rule_the_boards_own_mode_and_the_loops_own_plan(
    tmp_path: Path,
) -> None:
    """The same key and acceptance, a Loop without a plan: on a Fasttrack board the close goes
    through, on a strict board the board gate refuses it before the rule is asked."""
    payload = ImplementationAcceptance(version=1)
    service, state, _, _ = qa.make_without_plan(tmp_path, workflow_mode="fasttrack")

    service.accept_implementation(FASTTRACK_ADA, BOARD_ID, loop_id=qa.LOOP, payload=payload)

    assert state.loops[qa.LOOP].completed_at is not None
    strict, strict_state, _, _ = qa.make_without_plan(tmp_path, workflow_mode="strict")
    with pytest.raises(Forbidden):
        strict.accept_implementation(FASTTRACK_ADA, BOARD_ID, loop_id=qa.LOOP, payload=payload)
    assert strict_state.loops[qa.LOOP].completed_at is None


def test_the_guard_names_a_gate_written_into_the_method() -> None:
    assert _problems(INLINE) == [
        "asks check_key_channel 0 times, not once",
        "reads the key's channel itself",
    ]
    assert _problems(TWICE) == ["asks check_key_channel 2 times, not once"]


def test_the_guard_names_a_method_that_grew_long() -> None:
    indent = " " * 12
    padding = "".join(f"{indent}step_{number} = {number}\n" for number in range(MAX_BODY_LINES))
    second = f'{indent}check_key_channel(actor, payload, workflow_mode="strict", plan_less=True)\n'
    assert second in TWICE
    long = TWICE.replace(f"{indent}return {{}}\n", f"{padding}{indent}return {{}}\n")
    long = long.replace(second, "")
    assert _problems(long) == [f"body is {MAX_BODY_LINES + 3} lines, more than {MAX_BODY_LINES}"]
