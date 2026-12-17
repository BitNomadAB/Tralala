"""The discussion service keeps each kind of work in one place.

A thread row is built once, by the builder every way of opening a thread calls, so a change to a
thread's fields is made once (``discussion_rows.new_thread_row``). A message row is built in that
module too, whoever writes the message (a person, an agent's answer, an agent that could not
answer), so a message's fields are set in one place, and so is a participant row with its role
snapshot, whoever joins (``discussion_rows.participant_row``).

``DiscussionService`` is the facade: its message methods check the actor's scope and hand the work
to ``discussion_messages`` in one call, so the work on a message is read and changed there; the
reader's marker is ``discussion_reading``'s and a review, a route and an edit of a thread are
``discussion_thread_changes``'s, handed over the same way.

Each guard is a function over source text, with fixtures that prove it fails.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
APP = BACKEND_ROOT / "app"
FACADE = APP / "services" / "discussions.py"
# The module the facade hands each method's work to -> those methods, each a function of the same
# name in that module.
DELEGATED: dict[str, tuple[str, ...]] = {
    "discussion_messages": ("add_message", "edit_message", "delete_message"),
    "discussion_reading": ("mark_read", "handed_over"),
    "discussion_thread_changes": ("review", "set_route", "edit"),
}


def _modules() -> list[Path]:
    return sorted(path for path in APP.rglob("*.py") if "generated" not in path.parts)


def constructions(source: str, row: str) -> int:
    """How many times ``source`` calls ``row(...)``."""
    return sum(
        1
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == row
    )


def built_in(row: str) -> dict[str, int]:
    """``app/`` module -> how many times it builds ``row``, for every module that does."""
    found: dict[str, int] = {}
    for path in _modules():
        count = constructions(path.read_text(encoding="utf-8"), row)
        if count:
            found[path.relative_to(BACKEND_ROOT).as_posix()] = count
    return found


def test_a_thread_row_is_built_once_in_one_module() -> None:
    assert built_in("DiscussionThreadsRow") == {"app/services/discussion_rows.py": 1}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("row = DiscussionThreadsRow(id='a')\n", 1),
        ("a = DiscussionThreadsRow(id='a')\nb = DiscussionThreadsRow(id='b')\n", 2),
        ("def f():\n    return [DiscussionThreadsRow(id=x) for x in xs]\n", 1),
        ("from x import DiscussionThreadsRow\nrows: list[DiscussionThreadsRow] = []\n", 0),
        ("row = thread.__replace__(title='a')\n", 0),
    ],
)
def test_the_construction_count_reads_calls_only(source: str, expected: int) -> None:
    assert constructions(source, "DiscussionThreadsRow") == expected


def test_a_message_row_is_built_in_one_module() -> None:
    assert set(built_in("DiscussionMessagesRow")) == {"app/services/discussion_rows.py"}


def test_a_participant_row_is_built_once_in_one_module() -> None:
    assert built_in("DiscussionParticipantsRow") == {"app/services/discussion_rows.py": 1}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("row = DiscussionParticipantsRow(id='a')\n", 1),
        ("repos.participants.add(\n    DiscussionParticipantsRow(id='a', joined_at=now)\n)\n", 1),
        ("def f():\n    return [DiscussionParticipantsRow(id=x) for x in xs]\n", 1),
        ("from x import DiscussionParticipantsRow\nrows: list[DiscussionParticipantsRow] = []", 0),
        ("def f(row: DiscussionParticipantsRow) -> str:\n    return row.id\n", 0),
        ("row = agent_participant_row(snapshot, 'd', row_id='r', now=now)\n", 0),
    ],
)
def test_the_participant_count_reads_calls_only(source: str, expected: int) -> None:
    assert constructions(source, "DiscussionParticipantsRow") == expected


def _is_docstring(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )


def _is_scope_check(statement: ast.stmt) -> bool:
    """``actor.require("<scope>")``, the opening check the worker catalogue reads."""
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "require"
    )


def delegates(function: ast.FunctionDef, module: str) -> bool:
    """Whether the body, after its docstring and its opening scope checks, is one ``return
    <module>.<the method's name>(...)``."""
    body = list(function.body)
    if body and _is_docstring(body[0]):
        body = body[1:]
    while body and _is_scope_check(body[0]):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    call = body[0].value
    return (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == module
        and call.func.attr == function.name
    )


def not_delegating(source: str, owner: str, methods: tuple[str, ...], module: str) -> list[str]:
    """The ``methods`` of the class ``owner`` in ``source`` that do more than hand the work to
    ``module``, or that the class lacks."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef) and node.name == owner:
            found = {
                item.name: item for item in node.body if isinstance(item, ast.FunctionDef)
            }
            return [
                name
                for name in methods
                if name not in found or not delegates(found[name], module)
            ]
    return list(methods)


@pytest.mark.parametrize("module", sorted(DELEGATED))
def test_the_facade_hands_the_work_to_its_module(module: str) -> None:
    source = FACADE.read_text(encoding="utf-8")
    assert not_delegating(source, "DiscussionService", DELEGATED[module], module) == []


_DELEGATING = (
    "class S:\n"
    "    def add_message(self, actor, payload):\n"
    "        \"\"\"Post a message.\"\"\"\n"
    "        actor.require(\"discussions:write\")\n"
    "        return discussion_messages.add_message(self, actor, payload)\n"
)


def test_the_delegation_guard_accepts_a_single_handing_call() -> None:
    assert not_delegating(_DELEGATING, "S", ("add_message",), "discussion_messages") == []


@pytest.mark.parametrize(
    "source",
    [
        _DELEGATING.replace("discussion_messages.add_message", "discussion_messages.post"),
        _DELEGATING.replace("return discussion_messages", "return other"),
        _DELEGATING.replace(
            "        return", "        self.board_service.ensure_active(board_id)\n        return"
        ),
        _DELEGATING.replace("return discussion_messages.", "discussion_messages."),
        _DELEGATING.replace("add_message", "edit_message"),
        "class T:\n" + _DELEGATING.split("\n", 1)[1],
    ],
)
def test_the_delegation_guard_flags_a_method_that_does_the_work(source: str) -> None:
    assert not_delegating(source, "S", ("add_message",), "discussion_messages") == ["add_message"]
