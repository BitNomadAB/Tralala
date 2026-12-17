"""The reader's naming by module: a function however imported, a class by its module."""

from __future__ import annotations

import pytest

from tests.unit.worker_surface.fixture_paths import (
    REACHES_RESET,
    RESET_DECISION,
    _review,
    _review_code,
)
from tests.unit.worker_surface.fixture_services import (
    FIXTURE_ARCHIVING,
    _closing_with,
    _fixture_code,
)
from tests.unit.worker_surface.walking import walk_through

FIXTURE_GATE = "from .door import close\n"
FIXTURE_DOOR = "from .hall import finish as close\n"
FIXTURE_HALL = """
def finish(host, actor, loop_id):
    return host.history.finalize(None, loop_id, actor)
"""


def test_a_function_is_found_however_it_was_imported() -> None:
    """A module imported under another name inside the method, and a function that reaches the
    method's module through two modules that only pass it on, the last under another name."""
    qa = _closing_with(
        """
        def _close(self, actor, loop_id):
            from . import closing as shut
            from .gate import close as end

            shut.close(self, actor, loop_id)
            return end(self, actor, loop_id)
        """
    )
    code = _fixture_code(
        qa=qa, closing=FIXTURE_ARCHIVING, gate=FIXTURE_GATE, door=FIXTURE_DOOR, hall=FIXTURE_HALL
    )
    walked = walk_through(code, ["LoopQaService.accept_implementation"])
    assert walked.methods == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }
    assert [(body.module, body.name) for body in walked.beside] == [
        ("closing", "close"),
        ("hall", "finish"),
    ]
    assert walked.unread == ()


@pytest.mark.parametrize(
    ("probe", "reported"),
    [
        ("subclass", f"probe_subclass reaches _QuietHistory.reset: {RESET_DECISION}"),
        ("boxes", f"probe_boxes {REACHES_RESET}"),
        ("type", f"probe_type {REACHES_RESET}"),
        ("class", f"probe_class {REACHES_RESET}"),
        ("helper", f"probe_helper {REACHES_RESET}"),
    ],
    ids=["S9-subclass", "R3-same-name", "S11-type", "S2-class", "built-without-a-service"],
)
def test_a_decision_behind_a_class_the_guard_now_tells_apart_is_reported(
    probe: str, reported: str
) -> None:
    assert _review(f"probe_{probe}") == [f"{reported} (AGENTS.md rule 11a)"]


def test_a_class_name_two_modules_give_is_told_apart_by_module() -> None:
    code = _review_code()
    assert code.library.collisions == {"_Box"}
    assert {"_Box@box_one", "_Box@box_two"} <= code.classes.keys()
    assert code.defined["_QuietHistory.reset"] == "LoopDocumentService.reset"
