"""The discussion service keeps each kind of work in one place.

A thread row is built once, by the builder every way of opening a thread calls, so a change to a
thread's fields is made once (``discussion_rows.new_thread_row``).

Each guard is a function over source text, with fixtures that prove it fails.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
APP = BACKEND_ROOT / "app"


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
