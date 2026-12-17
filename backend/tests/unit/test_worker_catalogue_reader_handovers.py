"""The reader's hand-overs: a service handed to a body is followed there, or reported."""

from __future__ import annotations

import pytest

from tests.unit.worker_surface.catalogue import CATALOGUE
from tests.unit.worker_surface.fixture_members import _changed
from tests.unit.worker_surface.fixture_paths import (
    REACHES_RESET,
    REVIEW_DOCUMENTS,
    REVIEW_GENERATION,
    _review,
    _review_code,
)
from tests.unit.worker_surface.fixture_services import (
    DEEP_QA,
    EDITOR_REVIEW,
    FIXTURE_ARCHIVING,
    FIXTURE_CARDS,
    FIXTURE_CLOSING,
    FIXTURE_DOCUMENTS,
    FIXTURE_FINISHING,
    FIXTURE_HANDLERS,
    FIXTURE_LOOPS,
    FIXTURE_PARTS,
    FIXTURE_ROOT,
    FIXTURE_STEPS,
    HANDING_QA,
    INHERITING_QA,
    _closing_with,
    _entry,
    _fixture_code,
    _human,
)
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.reach import reach
from tests.unit.worker_surface.reading import build_code
from tests.unit.worker_surface.rules import scope_problems
from tests.unit.worker_surface.walking import reached_through, walk_through


def test_the_guard_follows_a_method_into_the_function_it_hands_its_self_to() -> None:
    """By module attribute and by an imported name under another name, positionally and by
    keyword, one function handing it on to the next: the parameter stands for ``self``."""
    code = _fixture_code(qa=HANDING_QA, closing=FIXTURE_CLOSING, steps=FIXTURE_STEPS)
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._finish",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }


def test_a_function_that_is_not_handed_the_service_is_not_read_as_it() -> None:
    """What stands for ``self`` in a function is the parameter the service was passed to, and
    nothing else: a function called with other things holds no service."""
    handed, other = "closing.close(self, actor, loop_id)", "closing.close(actor, 0, 0)"
    without = HANDING_QA.replace(handed, other)
    assert without != HANDING_QA
    code = _fixture_code(qa=without, closing=FIXTURE_CLOSING, steps=FIXTURE_STEPS)
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
    }


def test_a_function_the_guard_cannot_read_ends_the_walk_there_and_is_named() -> None:
    code = _fixture_code(qa=HANDING_QA, closing=FIXTURE_CLOSING)  # no module `steps`
    walked = walk_through(code, ["LoopQaService.accept_implementation"])
    assert walked.methods == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._finish",
        "LoopHistoryService.finalize",
    }
    assert walked.unread == ("close:6",)


def test_a_service_handed_to_a_call_the_guard_cannot_read_is_a_problem() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW, qa=HANDING_QA)  # no module `closing`
    (problem,) = _human(_entry("ask_person", "_ask_person", "loops:read"), code=code)
    assert problem.startswith("ask_person reaches LoopQaService._close:")
    assert problem.endswith("which hands the service to a call the guard cannot read")


def test_a_bound_method_passed_on_as_a_value_is_reached() -> None:
    """Whoever takes ``self._finish`` or ``self.archive.purge`` as a value runs it."""
    qa = _closing_with(
        """
        def _close(self, actor, loop_id):
            later(self.archive.purge)
            return carry(target=self._finish)

        def _finish(self, actor, loop_id):
            return self.history.finalize(None, loop_id, actor)
        """
    )
    walked = walk_through(_fixture_code(qa=qa), ["LoopQaService.accept_implementation"])
    assert walked.methods == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._finish",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }
    assert walked.unread == ()


FIXTURE_SWEEPING = """
def sweep(actor, loop_id, *, archive, history):
    archive.purge(actor, loop_id)
    return _end(history, loop_id, actor)


def _end(history, loop_id, actor):
    return history.finalize(None, loop_id, actor)
"""


def test_a_held_service_handed_to_a_function_is_followed_there() -> None:
    """The parameter that received ``self.archive`` stands for the archive service, and the
    function hands the history service on to the next one."""
    qa = "from . import closing\n" + _closing_with(
        """
        def _close(self, actor, loop_id):
            return closing.sweep(actor, loop_id, archive=self.archive, history=self.history)
        """
    )
    walked = walk_through(
        _fixture_code(qa=qa, closing=FIXTURE_SWEEPING), ["LoopQaService.accept_implementation"]
    )
    assert walked.methods == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }
    assert [(body.name, body.owner, body.host) for body in walked.beside] == [
        ("_end", "LoopHistoryService", "history"),
        ("sweep", "LoopArchiveService", "archive"),
        ("sweep", "LoopHistoryService", "history"),
    ]


def test_a_held_service_handed_to_a_method_is_followed_there() -> None:
    qa = _closing_with(
        """
        def _close(self, actor, loop_id):
            return self._end(loop_id, actor, self.history)

        def _end(self, loop_id, actor, kept):
            return kept.finalize(None, loop_id, actor)
        """
    )
    assert reached_through(_fixture_code(qa=qa), ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._end",
        "LoopHistoryService.finalize",
    }


def test_a_call_to_a_replaced_base_method_is_named_as_unread() -> None:
    """``super()._sweep(...)`` runs the base's body, which purges; the guard holds that body
    under no name, so it says where the walk ended."""
    qa = INHERITING_QA.replace(
        "    def _sweep(self, actor, loop_id):\n        return None\n",
        "    def _sweep(self, actor, loop_id):\n        return super()._sweep(actor, loop_id)\n",
    )
    assert qa != INHERITING_QA
    code = _fixture_code(qa=qa, parts=FIXTURE_PARTS, closing=FIXTURE_FINISHING)
    walked = walk_through(code, ["LoopQaService.accept_implementation"])
    assert "LoopArchiveService.purge" not in walked.methods
    assert [where.split(":")[0] for where in walked.unread] == ["LoopQaService._sweep"]


@pytest.mark.parametrize(
    ("call", "unread"),
    [
        ("closing.close(*[self, actor, loop_id])", True),
        ("closing.close(**{'host': self})", True),
        ("isinstance(self, object)", False),
        ("print(actor, self.links)", False),
    ],
)
def test_an_unpacked_hand_over_is_named_and_a_look_at_the_object_is_not(
    call: str, unread: bool
) -> None:
    qa = "from . import closing\n" + _closing_with(
        f"""
        def _close(self, actor, loop_id):
            return {call}
        """
    )
    walked = walk_through(
        _fixture_code(qa=qa, closing=FIXTURE_ARCHIVING), ["LoopQaService.accept_implementation"]
    )
    assert bool(walked.unread) is unread
    assert "LoopArchiveService.purge" not in walked.methods


@pytest.mark.parametrize(
    "body",
    [
        "return services.loop_qa.history.finalize(None, args, actor)",
        "accept = services.loop_qa.accept_implementation\n    return accept(actor, 1, 2)",
        "return _run(services.loop_qa, actor, args)",
        "qa = services.loop_qa\n    return qa.decide(actor, 1, 2)",
    ],
    ids=["reached-into", "method-as-a-value", "handed-to-a-helper", "kept-under-a-name"],
)
def test_a_handler_that_takes_a_service_other_than_to_call_it_is_a_problem(body: str) -> None:
    """Each of these reaches a decision the guard would not see: it says so."""
    handlers = (
        FIXTURE_HANDLERS
        + f"\n\ndef _sly(services, actor, args):\n    {body}\n"
        + "\n\ndef _run(qa, actor, args):\n    return qa.decide(actor, 1, 2)\n"
    )
    modules = {
        "cards": FIXTURE_CARDS,
        "documents": FIXTURE_DOCUMENTS,
        "loops": FIXTURE_LOOPS,
        "qa": DEEP_QA,
    }
    code = build_code([handlers], FIXTURE_ROOT, modules.__getitem__)
    (problem,) = reach(code, "_sly").problems
    assert problem.startswith("_sly:")
    assert problem.endswith(
        "takes services.loop_qa other than to call a method on it, which the guard cannot follow"
    )
    assert scope_problems([_entry("sly", "_sly")], code) == [f"sly: {problem}"]


def test_no_real_handler_takes_a_service_other_than_to_call_it(code: Code) -> None:
    for entry in CATALOGUE:
        problems = reach(code, entry.handler).problems
        assert [problem for problem in problems if "takes services." in problem] == []


def test_no_real_service_is_handed_to_a_call_the_guard_cannot_read(code: Code) -> None:
    assert walk_through(code, code.methods).unread == ()


def test_the_discussion_service_is_followed_into_the_modules_that_hold_its_bodies(
    code: Code,
) -> None:
    """The discussion service keeps its bodies in functions beside it and starts runs from
    there; the walk has to arrive at the run service through them."""
    reached = reached_through(code, ["DiscussionService.add_message", "DiscussionService.create"])
    assert {"RunService.start", "DiscussionService.get"} <= reached


@pytest.mark.parametrize(
    ("probe", "where"),
    [
        ("caller", "GenerationService.probe_caller: __import__('operator').methodcaller("
         "'reset', actor, None, None)(self.documents)"),
        ("nested", "GenerationService.probe_nested: inner(self.documents)"),
        ("iterated", "GenerationService.probe_iterated: part.reset(...)"),
    ],
    ids=["S7-methodcaller", "nested-function", "container-iterated"],
)
def test_a_held_service_handed_where_the_guard_cannot_follow_is_reported(
    probe: str, where: str
) -> None:
    assert _review(f"probe_{probe}") == [
        f"probe_{probe} reaches {where}, which hands a held service to a call the guard cannot "
        "read"
    ]


def test_a_hand_over_that_may_go_where_the_guard_cannot_read_is_reported() -> None:
    """R1: the callee is a method the guard reads or a closure it cannot; the service object
    handed to it counts as followed only when every alternative is read."""
    (problem,) = _review("probe_either")
    assert problem.startswith("probe_either reaches GenerationService.probe_either:")
    assert problem.endswith("which hands the service to a call the guard cannot read")
    (problem,) = _review("probe_container")
    assert problem.startswith("probe_container reaches GenerationService.probe_container:")
    assert problem.endswith("which hands the service to a call the guard cannot read")


@pytest.mark.parametrize(
    ("tool", "handler"),
    [
        ("write_note", "_write_note"),
        ("alias_services", "_alias_services"),
        ("side_effect", "_side_effect"),
    ],
    ids=["R8-helper-of-its-own-module", "S3-alias", "S4-service-module-function"],
)
def test_a_handler_that_reaches_a_decision_through_services_is_reported(
    tool: str, handler: str
) -> None:
    assert _review(tool, handler) == [f"{tool} {REACHES_RESET} (AGENTS.md rule 11a)"]


def test_a_builtin_runs_the_method_of_what_it_is_handed() -> None:
    """``len(service)`` runs the service's ``__len__``, which the walk reads; nothing is
    handed off."""
    documents = REVIEW_DOCUMENTS + "\n    def __len__(self):\n        return self.reset(1, 2, 3)\n"
    sized = _changed(REVIEW_GENERATION, "return relay([self])", "return len(self.documents)")
    code = _review_code(documents=documents, generation=sized)
    walked = walk_through(code, ["GenerationService.probe_container"])
    assert "LoopDocumentService.__len__" in walked.methods
    assert walked.handed_off == ()
    assert walked.unread == ()
