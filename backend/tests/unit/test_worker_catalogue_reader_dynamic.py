"""The reader's dynamic access: a reach into a service by a computed name is reported."""

from __future__ import annotations

import pytest

from tests.unit.worker_surface.catalogue import CATALOGUE
from tests.unit.worker_surface.fixture_members import (
    HOLDING_WORK,
    _changed,
    _holding_code,
    _holding_problems,
)
from tests.unit.worker_surface.fixture_paths import _review
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.reach import reach
from tests.unit.worker_surface.walking import walk_through


def test_a_reach_into_a_service_by_a_computed_name_is_a_problem() -> None:
    """Gap 5: ``getattr`` on a held service; on a plain value it only looks."""
    (problem,) = _holding_problems("getattr")
    assert problem.startswith("work_getattr reaches WorkService.through_getattr:")
    assert problem.endswith(
        "which reaches into a service by a name computed at run time, which the guard cannot "
        "follow"
    )
    plain = _changed(HOLDING_WORK, 'getattr(self.direct, "final"', 'getattr(loop_id, "final"')
    assert _holding_problems("getattr", _holding_code(work=plain)) == []


@pytest.mark.parametrize(
    ("body", "dynamic"),
    [
        ('return getattr(services, "work").through_value(actor, args)', True),
        ("return vars(services)", True),
        ("return services.__dict__", True),
        ('return getattr(args, "loop_id")', False),
    ],
    ids=["getattr", "vars", "dict", "plain"],
)
def test_a_handler_that_reaches_services_by_a_computed_name_is_a_problem(
    body: str, dynamic: bool
) -> None:
    code = _holding_code(handlers=f"\n\ndef _sly(services, actor, args):\n    {body}\n")
    problems = reach(code, "_sly").problems
    assert bool(problems) is dynamic
    ending = "by a name it computes, which the guard cannot follow"
    assert all(problem.endswith(ending) for problem in problems)


def test_no_real_service_or_handler_reaches_a_service_by_a_computed_name(code: Code) -> None:
    """Gap 5 on the real services."""
    assert walk_through(code, code.methods).dynamic == ()
    for entry in CATALOGUE:
        problems = reach(code, entry.handler).problems
        assert [problem for problem in problems if "by a name it computes" in problem] == []


def test_a_computed_reach_on_a_services_class_is_reported() -> None:
    """S1: ``getattr(type(service), name)(service)``: the reach and the hand-over."""
    problems = _review("probe_computed")
    assert len(problems) == 2
    assert problems[0].startswith("probe_computed reaches GenerationService.probe_computed: ")
    assert problems[0].endswith("which hands a held service to a call the guard cannot read")
    assert problems[1].startswith("probe_computed reaches GenerationService.probe_computed:")
    assert problems[1].endswith("by a name computed at run time, which the guard cannot follow")
