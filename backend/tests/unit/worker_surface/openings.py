"""The checks a body opens with, and the refusals and board gates of a decision method."""

from __future__ import annotations

import ast
from collections.abc import Sequence

from tests.unit.worker_surface.bodies import _all_parameters, _body, _calls, _literal
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.syntax import Function

__all__ = [
    "EDITOR_CHECK",
    "FASTTRACK_CHECK",
    "_enforces_fasttrack_board_gate",
    "_opening_scopes",
    "_opens_with_editor_check",
    "_opens_with_fasttrack_check",
    "_opens_with_require_human",
    "_required",
    "opens_with_fasttrack_branch",
    "refuses_a_token",
]


EDITOR_CHECK = "require_person_or_editor_decision"
FASTTRACK_CHECK = "require_person_or_fasttrack_decision"
BOARD_GATE_CHECK = "require_decision_board"
CHECKS = frozenset({"require", "require_human", EDITOR_CHECK, FASTTRACK_CHECK})
HUMAN_CODE = "human_action_required"


def opening_checks(function: Function) -> list[tuple[str, str, str | None]]:
    """The checks that open the body: (parameter, "require" or "require_human", literal scope)."""
    parameters = _all_parameters(function)
    checks: list[tuple[str, str, str | None]] = []
    for statement in _body(function):
        call = statement.value if isinstance(statement, ast.Expr) else None
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id in parameters
            and call.func.attr in CHECKS
        ):
            break
        checks.append((call.func.value.id, call.func.attr, _literal(call)))
    return checks


def _opening_scopes(function: Function, actor: str) -> set[str]:
    return {
        scope
        for receiver, check, scope in opening_checks(function)
        if receiver == actor and check == "require" and scope is not None
    }


def _required(function: Function, actor: str, where: str) -> tuple[set[str], list[str]]:
    """Every scope an `actor.require(...)` in the body names, and the calls that compute one."""
    scopes: set[str] = set()
    problems: list[str] = []
    for call in _calls(function):
        if (
            isinstance(call.func, ast.Attribute)
            and call.func.attr == "require"
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == actor
        ):
            scope = _literal(call)
            if scope is None:
                problems.append(f"{where}:{call.lineno} checks a scope the guard cannot read")
            else:
                scopes.add(scope)
    return scopes, problems


def refuses_a_token(code: Code, method: str) -> bool:
    """The method, or a method of its class it calls on `self`, refuses a non-person."""
    owner = method.split(".", 1)[0]
    pending = [method]
    seen: set[str] = set()
    while pending:
        key = pending.pop()
        function = code.methods.get(key)
        if key in seen or function is None:
            continue
        seen.add(key)
        for call in _calls(function):
            if isinstance(call.func, ast.Attribute) and call.func.attr == "require_human":
                return True
            if any(
                keyword.arg == "code"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value == HUMAN_CODE
                for keyword in call.keywords
            ):
                return True
            if (
                isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "self"
            ):
                pending.append(f"{owner}.{call.func.attr}")
    return False


def _opens_with_require_human(function: Function) -> bool:
    return any(check == "require_human" for _, check, _ in opening_checks(function))


def _opens_with_editor_check(function: Function) -> bool:
    return any(check == EDITOR_CHECK for _, check, _ in opening_checks(function))


def _opens_with_fasttrack_check(function: Function) -> bool:
    return any(check in {EDITOR_CHECK, FASTTRACK_CHECK} for _, check, _ in opening_checks(function))


def _passes_workflow_mode(call: ast.Call) -> bool:
    return any(
        keyword.arg == "workflow_mode"
        and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is None)
        for keyword in call.keywords
    )


def _is_board_gate(call: ast.Call) -> bool:
    """``require_decision_board``, or ``require_person_or_fasttrack_decision`` given the board's
    ``workflow_mode``: without it that check does not look at the board (``core/context.py``)."""
    if not isinstance(call.func, ast.Attribute):
        return False
    if call.func.attr == BOARD_GATE_CHECK:
        return True
    return call.func.attr == FASTTRACK_CHECK and _passes_workflow_mode(call)


def _opening_call(statements: Sequence[ast.stmt], check: str) -> ast.Call | None:
    """The call ``<name>.<check>(...)`` when it is the first of ``statements``."""
    first = statements[0] if statements else None
    call = first.value if isinstance(first, ast.Expr) else None
    if (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.attr == check
    ):
        return call
    return None


def opens_with_fasttrack_branch(function: Function) -> bool:
    """The body opens with one ``if``: its branch opens with
    ``require_person_or_fasttrack_decision`` given the board's ``workflow_mode`` and its ``else``
    with ``require_human``. Whatever the condition says, a context that came through a key passes
    only as a Fasttrack key on a Fasttrack board; ``require_human`` refuses every other one."""
    body = _body(function)
    first = body[0] if body else None
    if not isinstance(first, ast.If):
        return False
    fasttrack = _opening_call(first.body, FASTTRACK_CHECK)
    return (
        fasttrack is not None
        and _passes_workflow_mode(fasttrack)
        and _opening_call(first.orelse, "require_human") is not None
    )


def _enforces_fasttrack_board_gate(code: Code, method: str) -> bool:
    """The method, or a helper of its class it calls on ``self``, calls
    ``require_decision_board`` or ``require_person_or_fasttrack_decision`` with the board's
    ``workflow_mode`` (``_is_board_gate``)."""
    owner = method.split(".", 1)[0]
    pending = [method]
    seen: set[str] = set()
    while pending:
        key = pending.pop()
        function = code.methods.get(key)
        if key in seen or function is None:
            continue
        seen.add(key)
        for call in _calls(function):
            if _is_board_gate(call):
                return True
            if (
                isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "self"
            ):
                pending.append(f"{owner}.{call.func.attr}")
    return False
