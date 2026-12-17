"""Service functions take their ids by name.

A function or method in ``app/services`` may not have two adjacent positional parameters that are
both annotated ``str`` and both named ``*_id``: the ids after the first take a bare ``*`` before
them, so every call names them and a swapped pair cannot be written silently. One leading id that is
the function's subject (a ``board_id`` followed by keyword-only values) may stay positional.
"""

from __future__ import annotations

import ast
import itertools
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
SERVICES = BACKEND_ROOT / "app" / "services"


def _is_id(parameter: ast.arg) -> bool:
    annotation = parameter.annotation
    return (
        parameter.arg.endswith("_id")
        and annotation is not None
        and ast.unparse(annotation) == "str"
    )


def _takes_adjacent_ids(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    positional = [*function.args.posonlyargs, *function.args.args]
    return any(_is_id(left) and _is_id(right) for left, right in itertools.pairwise(positional))


def positional_ids(source: str) -> list[str]:
    """The qualified names (``Class.method``, ``outer.inner``) of the functions in ``source`` that
    take two adjacent positional ids."""
    found: list[str] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                name = f"{prefix}{child.name}"
                if _takes_adjacent_ids(child):
                    found.append(name)
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(ast.parse(source), "")
    return found


def test_no_service_function_takes_adjacent_positional_ids() -> None:
    found = [
        f"{path.relative_to(BACKEND_ROOT).as_posix()}::{name}"
        for path in sorted(SERVICES.rglob("*.py"))
        if "__pycache__" not in path.parts
        for name in positional_ids(path.read_text(encoding="utf-8"))
    ]
    assert found == [], "take the ids after a bare * and name them"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f(board_id: str, loop_id: str) -> None: ...\n", ["f"]),
        ("def f(board_id: str, *, loop_id: str) -> None: ...\n", []),
        ("def f(repos: R, loop_id: str, /, card_id: str) -> None: ...\n", ["f"]),
        ("def f(board_id: str, name: str, loop_id: str) -> None: ...\n", []),
        ("def f(board_id: str, loop_id: str | None) -> None: ...\n", []),
        ("def f(board_id: str, loop_ids: str) -> None: ...\n", []),
        (
            "class C:\n    def m(self, board_id: str, card_id: str) -> None:\n"
            "        def inner(a_id: str, b_id: str) -> None: ...\n",
            ["C.m", "C.m.inner"],
        ),
    ],
)
def test_adjacent_positional_ids_are_found(source: str, expected: list[str]) -> None:
    assert positional_ids(source) == expected
