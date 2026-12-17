"""Rule 3: no tool is wider than its handler, nor checks a scope it does not declare."""

from __future__ import annotations

from tests.unit.worker_surface.catalogue import CATALOGUE
from tests.unit.worker_surface.fixture_services import _entry, _fixture_code
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.rules import scope_problems


def test_no_tool_is_wider_than_its_handler(code: Code) -> None:
    assert scope_problems(CATALOGUE, code) == []


def test_scopes_are_covered_by_the_handler_its_helpers_or_its_services() -> None:
    catalogue = [
        _entry("read_card", "_read", "cards:read"),
        _entry("assign_card", "_assign", "cards:write"),
        _entry("write_info", "_write_info", "loops:write"),
    ]
    assert scope_problems(catalogue, _fixture_code()) == []


def test_a_tool_wider_than_its_handler_fails() -> None:
    catalogue = [
        _entry("read_card", "_read", "cards:read", "cards:write"),
        _entry("late_card", "_late", "cards:read"),
        _entry("maybe_card", "_sometimes", "cards:read"),
    ]
    problems = scope_problems(catalogue, _fixture_code())
    assert [problem.split(":", 1)[0] for problem in problems] == [
        "read_card is wider than its handler",
        "late_card is wider than its handler",
        "maybe_card is wider than its handler",
    ]
    assert "it declares `cards:write`" in problems[0]
    assert "it declares `cards:read`" in problems[1]


def test_a_handler_needing_an_undeclared_scope_fails() -> None:
    problems = scope_problems([_entry("touch_card", "_overreach", "cards:read")], _fixture_code())
    assert problems == [
        "touch_card: _overreach checks `cards:write`, which the tool does not declare, so "
        "tools/list offers it to a token that is then refused"
    ]


def test_a_check_or_a_call_the_guard_cannot_read_fails() -> None:
    catalogue = [
        _entry("read_any", "_computed", "cards:read"),
        _entry("read_archive", "_unwired", "boards:read"),
    ]
    problems = scope_problems(catalogue, _fixture_code())
    assert len(problems) == 3
    assert problems[0].startswith("read_any: _computed:")
    assert problems[0].endswith("checks a scope the guard cannot read")
    assert problems[1].startswith("read_any is wider than its handler")
    assert problems[2].startswith("read_archive: _unwired:")
    assert problems[2].endswith(
        "calls services.archive.list, which is not a service method the guard can read"
    )
