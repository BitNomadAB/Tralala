"""The reader's decorators: a modelled one binds as written, any other is reported."""

from __future__ import annotations

import pytest

from tests.unit.worker_surface.fixture_bodies import _round3
from tests.unit.worker_surface.fixture_services import _closing_with, _fixture_code
from tests.unit.worker_surface.walking import walk_through


def test_a_static_method_is_bound_from_its_first_parameter() -> None:
    qa = _closing_with(
        """
        def _close(self, actor, loop_id):
            return self._end(self.history, loop_id, actor)

        @staticmethod
        def _end(kept, loop_id, actor):
            return kept.finalize(None, loop_id, actor)
        """
    )
    walked = walk_through(_fixture_code(qa=qa), ["LoopQaService.accept_implementation"])
    assert "LoopHistoryService.finalize" in walked.methods
    assert walked.unread == ()


@pytest.mark.parametrize(
    ("probe", "where"),
    [
        ("swapped_function", "_harmless (@_swap)"),
        ("swapped_method", "GenerationService._harmless_m (@_swap)"),
    ],
)
def test_a_body_under_a_decorator_the_guard_does_not_model_is_reported(
    probe: str, where: str
) -> None:
    """M2."""
    assert _round3(f"probe_{probe}") == [
        f"probe_{probe} reaches {where}, a decorator the guard does not model, which may put "
        "something else in place of the body it reads"
    ]
