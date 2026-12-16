"""The Loop rules every Loop service shares: the version check a Loop mutation opens with.

A Loop's ``409 version_conflict`` is answered by one function in ``loops_rules``; the guard below
refuses a second definition of it anywhere in ``app/services``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.core.errors import VersionConflict
from app.services.loops_rules import check_version
from tests.unit.fakes.board import loop_row

SERVICES = Path(__file__).resolve().parents[2] / "app" / "services"
HOME = "loops_rules.py"


def test_a_matching_version_passes() -> None:
    check_version(loop_row("loop-1"), 1)


def test_a_mismatched_version_is_a_version_conflict() -> None:
    with pytest.raises(VersionConflict) as caught:
        check_version(loop_row("loop-1"), 2)
    assert caught.value.code == "version_conflict"
    assert caught.value.details == {"expected_version": 2, "current_version": 1}


def _loop_version_checks(tree: ast.Module) -> list[str]:
    """Every function that takes a ``LoopsRow`` and is named for a version check."""
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or "check_version" not in node.name:
            continue
        annotations = [arg.annotation for arg in node.args.args if arg.annotation is not None]
        if any(isinstance(a, ast.Name) and a.id == "LoopsRow" for a in annotations):
            found.append(node.name)
    return found


def test_the_loop_version_check_is_defined_only_in_the_loop_rules() -> None:
    offenders = [
        f"{path.name}::{name}"
        for path in sorted(SERVICES.glob("*.py"))
        if path.name != HOME
        for name in _loop_version_checks(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert offenders == []


def test_the_guard_finds_a_copy() -> None:
    copy = ast.parse(
        "def _check_version(loop: LoopsRow, expected: int) -> None:\n    pass\n"
    )
    assert _loop_version_checks(copy) == ["_check_version"]
    home = ast.parse((SERVICES / HOME).read_text(encoding="utf-8"))
    assert _loop_version_checks(home) == ["check_version"]
