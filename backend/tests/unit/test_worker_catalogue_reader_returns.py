"""The reader's values: what a call returns, what a body is handed, and which name wins."""

from __future__ import annotations

import pytest

from tests.unit.worker_surface.fixture_bodies import _round3
from tests.unit.worker_surface.fixture_paths import REACHES_RESET


@pytest.mark.parametrize(
    "probe",
    [
        "failure",
        "harm",
        "harm_typed",
        "holder",
        "harm_docs",
        "method_return",
        "function_return",
        "protocol_return",
        "class_method",
        "match",
        "lambda_default",
        "def_default",
        "fallback",
        "annotated_param",
        "super_init",
        "module_value",
    ],
)
def test_a_decision_behind_what_a_body_is_handed_or_a_call_returns_is_reported(
    probe: str,
) -> None:
    """B1: what a class's ``__init__`` is handed, and what ``__enter__`` returns; B2: what a
    method or function returns read from its ``return``, whatever its annotation, a ``match``
    capture, a default, and what ``__getattr__`` gives; a parameter by its annotation, the
    ``__init__`` that ``super().__init__`` runs, and a module-level value."""
    assert _round3(f"probe_{probe}") == [f"probe_{probe} {REACHES_RESET} (AGENTS.md rule 11a)"]


@pytest.mark.parametrize("probe", ["shadow_function", "shadow_class"])
def test_a_local_name_wins_over_the_modules_name(probe: str) -> None:
    """M1: the callee is the local closure, which the guard does not read whole, so the object
    handed to it is reported."""
    (problem,) = _round3(f"probe_{probe}")
    assert problem.startswith(f"probe_{probe} reaches GenerationService.probe_{probe}:")
    assert problem.endswith("which hands the service to a call the guard cannot read")


def test_a_handler_that_builds_a_service_itself_is_reported() -> None:
    assert _round3("builds_service", "_builds_service") == [
        f"builds_service {REACHES_RESET} (AGENTS.md rule 11a)"
    ]


@pytest.mark.parametrize("probe", ["plain_member", "closure_handed", "class_attribute"])
def test_what_holds_no_service_or_is_read_in_place_is_not_reported(probe: str) -> None:
    """A class a service only holds a value of is no service; a closure is read where it is
    written; a class attribute holds what its body binds."""
    assert _round3(f"probe_{probe}") == []


def test_an_attribute_no_code_stores_on_a_service_is_reported_where_called() -> None:
    """B2: what comes out of a place of a class that holds a service is lost to the guard."""
    assert _round3("probe_missing_attribute") == [
        "probe_missing_attribute reaches GenerationService.probe_missing_attribute: "
        "self.documents.missing.reset(...), which hands a held service to a call the guard "
        "cannot read"
    ]
