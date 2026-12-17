"""The reader's binding: what a member, a field or a local name holds, read from what hands it."""

from __future__ import annotations

import ast

import pytest

from tests.unit.worker_surface.fixture_members import (
    HOLDING_ROOT,
    HOLDING_WORK,
    PATHS,
    _changed,
    _holding_code,
    _holding_problems,
)
from tests.unit.worker_surface.fixture_services import (
    DEEP_QA,
    FIXTURE_FINISHING,
    FIXTURE_PARTS,
    INHERITING_QA,
    _fixture_code,
)
from tests.unit.worker_surface.held import NOTHING, Held
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.syntax import _annotated
from tests.unit.worker_surface.walking import reached_through, walk_through


def test_the_composition_root_is_read_from_its_assignments() -> None:
    code = _fixture_code()
    assert dict(code.services) == {
        "card": "CardService",
        "loop_document": "LoopDocumentService",
        "loop": "LoopService",
        "loop_qa": "LoopQaService",
        "loop_history": "LoopHistoryService",
    }
    assert "CardService._complete" in code.methods


def test_the_guard_reads_the_services_a_class_holds_from_its_init() -> None:
    code = _fixture_code(qa=DEEP_QA)
    # An unannotated parameter holds nothing the guard can name, so it is not followed.
    assert dict(code.members["LoopQaService"]) == {
        "history": "LoopHistoryService",
        "archive": "LoopArchiveService",
    }
    # The composition root does not build LoopArchiveService: it is read because a service holds it.
    assert "LoopArchiveService" not in code.services.values()
    assert "LoopArchiveService.purge" in code.methods
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }


def test_a_class_has_the_methods_and_the_services_it_inherits() -> None:
    """The inherited ``__init__`` says what the class holds, an inherited method is read in the
    module that defines it (only ``parts`` imports ``closing``), and the nearest definition of a
    method is the one that runs: the base's ``_sweep``, which purges, is replaced."""
    code = _fixture_code(qa=INHERITING_QA, parts=FIXTURE_PARTS, closing=FIXTURE_FINISHING)
    assert dict(code.members["LoopQaService"]) == {
        "history": "LoopHistoryService",
        "archive": "LoopArchiveService",
    }
    assert (code.homes["LoopQaService._close"], code.homes["LoopQaService._sweep"]) == (
        "parts",
        "qa",
    )
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._sweep",
        "LoopQaService._finish",
        "LoopHistoryService.finalize",
    }


def test_a_class_holds_what_every_init_up_its_line_stores() -> None:
    """The class has an ``__init__`` of its own that stores one service and leaves the other to
    the base's: both are held, so the close the base stores the history service for is found."""
    qa = INHERITING_QA.replace(
        "    def _sweep(self, actor, loop_id):\n        return None\n",
        "    def __init__(self, history, archive: LoopArchiveService):\n"
        "        super().__init__(history)\n"
        "        self.archive = archive\n",
    )
    parts = FIXTURE_PARTS.replace(
        "    def __init__(self, history: LoopHistoryService, archive: LoopArchiveService):\n"
        "        self.history = history\n"
        "        self.archive = archive\n",
        "    def __init__(self, history: LoopHistoryService):\n        self.history = history\n",
    )
    assert qa != INHERITING_QA
    assert parts != FIXTURE_PARTS
    code = _fixture_code(qa=qa, parts=parts, closing=FIXTURE_FINISHING)
    assert dict(code.members["LoopQaService"]) == {
        "archive": "LoopArchiveService",
        "history": "LoopHistoryService",
    }
    walked = walk_through(code, ["LoopQaService.accept_implementation"])
    assert {"LoopArchiveService.purge", "LoopHistoryService.finalize"} <= walked.methods
    assert walked.unread == ()


def test_the_real_services_are_read_through_what_they_inherit_and_hand_on(code: Code) -> None:
    """The comment service inherits its activity entry, the run service passes its worker on as
    a value, and the document service hands the plan service to the functions that publish."""
    assert "boards" in code.members["LabelService"]
    assert {"boards", "mentions"} <= set(code.members["CommentService"])
    assert "CommentService._log" in reached_through(code, ["CommentService.create"])
    assert "RunService._worker" in reached_through(code, ["RunService.start"])
    assert "LoopPlanService.publish" in reached_through(code, ["LoopDocumentService.review"])


@pytest.mark.parametrize("path", PATHS)
def test_a_decision_behind_what_a_member_is_handed_is_reported(path: str) -> None:
    assert _holding_problems(path) == [
        f"work_{path} reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)"
    ]


def test_a_protocol_member_stands_for_the_class_the_root_hands_it() -> None:
    """Gap 1: the walk follows the protocol to the object the root passed, and only to it."""
    code = _holding_code()
    assert code.members["WorkService"]["history"] == "Closer"
    assert "Closer" in code.protocols
    assert code.held["WorkService"]["history"] == Held(frozenset({"LoopHistoryService"}))
    assert reached_through(code, ["WorkService.through_protocol"]) == {
        "WorkService.through_protocol",
        "Closer.finalize",
        "LoopHistoryService.finalize",
    }
    passed = "        self.work = WorkService(\n            self.loop_history,\n"
    reading = _changed(HOLDING_ROOT, passed, passed.replace("self.loop_history", "self.reader"))
    code = _holding_code(root=reading)
    assert code.held["WorkService"]["history"] == Held(frozenset({"LoopReader"}))
    assert _holding_problems("protocol", code) == []


def test_a_member_handed_a_method_reaches_it() -> None:
    """Gap 2: a bound method passed to ``__init__`` or to ``bind(...)``; a plain function
    holds no service."""
    code = _holding_code()
    finalize = Held(methods=frozenset({"LoopHistoryService.finalize"}))
    assert code.held["WorkService"]["standing"] == finalize
    assert code.held["Links"]["_close"] == finalize
    plain = _changed(HOLDING_ROOT, "standing=self.loop_history.finalize", "standing=len")
    code = _holding_code(root=plain)
    assert code.held["WorkService"]["standing"] == NOTHING
    assert _holding_problems("value", code) == []


def test_an_attribute_another_object_stores_holds_what_it_stores() -> None:
    code = _holding_code()
    assert code.held["Links"]["later"] == Held(frozenset({"LoopHistoryService"}))


def test_a_class_built_with_a_service_is_read_and_one_built_without_is_not() -> None:
    """Gap 3: the context a method builds with the history service is read with its field
    standing for that service; built with nothing of a service, it is not read at all."""
    code = _holding_code()
    assert code.classes["Context"] == "work"
    assert code.held["Context"]["history"] == Held(frozenset({"LoopHistoryService"}))
    assert "Context.finish" in reached_through(code, ["WorkService.through_context"])
    plain = _changed(HOLDING_WORK, "Context(history=self.direct)", "Context(history=loop_id)")
    code = _holding_code(work=plain)
    assert "Context" not in code.classes
    assert _holding_problems("context", code) == []


def test_a_function_called_in_the_services_holds_what_it_is_handed() -> None:
    """``start`` is declared to take a protocol; its only caller hands it the history service,
    so the job it builds holds that service."""
    code = _holding_code()
    assert code.entries["work:start"] is not None
    assert code.held["Job"]["history"] == Held(frozenset({"LoopHistoryService"}))
    taken = HOLDING_WORK + "\n\nKEPT = start\n"
    code = _holding_code(work=taken)
    assert code.entries["work:start"] is None
    assert not code.held["Job"]["history"].named


def test_a_local_name_holds_what_it_is_given() -> None:
    """Gap 4: ``kept = self.direct`` stands for the history service; a name given a plain value
    stands for nothing."""
    plain = _changed(HOLDING_WORK, "kept = self.direct", "kept = loop_id")
    assert _holding_problems("local", _holding_code(work=plain)) == []


@pytest.mark.parametrize(
    ("annotation", "named"),
    [
        ("T", "T"),
        ("T | None", "T"),
        ("None | T", "T"),
        ("Optional[T]", "T"),
        ("typing.Optional[T]", "T"),
        ("Union[T, None]", "T"),
        ("'T'", "T"),
        ("Optional['T']", "T"),
        ("'T | None'", "T"),
        ("list[T]", None),
        ("Callable[[], T]", None),
    ],
)
def test_an_annotation_names_its_class(annotation: str, named: str | None) -> None:
    """Gap 4: ``Optional[T]``, ``Union[T, None]`` and a quoted name name ``T`` as ``T | None``
    does; a container or a callable of ``T`` is not a ``T``."""
    assert _annotated(ast.parse(annotation, mode="eval").body) == named


def test_a_method_called_on_its_class_is_handed_its_object() -> None:
    code = _holding_code()
    assert "LoopHistoryService.finalize" in reached_through(code, ["WorkService.through_unbound"])


def test_the_real_protocol_members_hold_what_the_composition_root_hands_them(code: Code) -> None:
    """Gap 1 on the real services: the walk no longer stops at a protocol's empty methods."""
    handed = {
        ("RunService", "engine"): "Orchestrator",
        ("LoopService", "tickets"): "CardService",
        ("CardService", "plans"): "LoopPlanService",
        ("CommentService", "mentions"): "MentionService",
        ("DiscussionService", "agent"): "AgentService",
        ("BoardService", "stats"): "BoardStatsCache",
        ("MirrorService", "_run_git"): "SubprocessGit",
    }
    for (owner, attribute), concrete in handed.items():
        assert code.members[owner][attribute] in code.protocols, (owner, attribute)
        assert code.held[owner][attribute].classes == {concrete}, (owner, attribute)
    assert "Orchestrator.run_round" in reached_through(code, ["RunService.start"])


def test_the_real_members_handed_a_method_reach_it(code: Code) -> None:
    """Gap 2 on the real services: a method passed at the composition root and to ``bind``."""
    handed = {
        ("RunService", "_standing"): "AuthService.still_stands",
        ("Orchestrator", "overview"): "OrganisationOverviewService.read",
        ("Orchestrator", "role_snapshot"): "AgentService.role_snapshot",
        ("DiscussionService", "overview"): "OrganisationOverviewService.read",
        ("LoopDocumentService", "human_view"): "LoopWorkflowLinks.start_human_view",
        ("LoopWorkflowLinks", "_start_generation"): "LoopGenerationService.start",
        ("LoopWorkflowLinks", "_apply_qa_instructions"): "LoopQaService.apply_instructions",
    }
    for (owner, attribute), method in handed.items():
        assert code.held[owner][attribute].methods == {method}, (owner, attribute)
    assert "AuthService.still_stands" in reached_through(code, ["RunService.start"])
    assert "LoopQaService.apply_instructions" in reached_through(
        code, ["LoopGenerationService._run"]
    )


def test_the_real_context_of_a_generation_run_is_read(code: Code) -> None:
    """Gap 3 on the real services: the run context the generation service builds, the run that
    holds it, and the document service the run writes through."""
    assert code.held["_Run"]["context"].classes == {"RunContext"}
    assert code.held["RunContext"]["documents"].classes == {"LoopDocumentService"}
    reached = reached_through(code, ["LoopGenerationService._run"])
    assert {"_Run.execute", "LoopDocumentService.store_generated_analysis"} <= reached


def test_a_real_local_name_and_a_real_class_call_are_followed(code: Code) -> None:
    """Gap 4 on the real services: ``snapshots = self.context.snapshots`` in the run, and
    ``RepositoryService.parse(...)`` called on its class."""
    assert "RepositorySnapshotService.fetch" in reached_through(code, ["_Run.read_repositories"])
    assert "RepositoryService.parse" in reached_through(
        code, ["RepositorySnapshotService._fetch_one"]
    )
