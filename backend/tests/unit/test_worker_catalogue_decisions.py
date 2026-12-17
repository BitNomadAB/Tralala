"""Rule 4: no tool reaches a rule-11a decision, but through its two named exceptions and what
they reach by design."""

from __future__ import annotations

import textwrap
from collections.abc import Mapping

import pytest

from app.services import agent_tools_identity
from tests.unit.worker_surface.catalogue import AGENTS_MD, CATALOGUE
from tests.unit.worker_surface.fixture_services import (
    DEEP_QA,
    EDITOR_REVIEW,
    FIXTURE_CLOSING,
    FIXTURE_DECISIONS,
    FIXTURE_DOCUMENTS,
    FIXTURE_STEPS,
    HANDING_QA,
    _entry,
    _fixture_code,
    _human,
)
from tests.unit.worker_surface.lists import (
    EDITOR_DECISIONS,
    FASTTRACK_DECISIONS,
    GATED,
    HUMAN_DECISIONS,
    REACHED_BY_DESIGN,
    HumanDecision,
)
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.openings import (
    _enforces_fasttrack_board_gate,
    _opens_with_editor_check,
    _opens_with_fasttrack_check,
    _opens_with_require_human,
    opens_with_fasttrack_branch,
)
from tests.unit.worker_surface.reach import reach
from tests.unit.worker_surface.rules import human_problems, rule_11a_decisions
from tests.unit.worker_surface.syntax import Function, module_functions


def test_no_tool_takes_a_human_decision(code: Code) -> None:
    assert human_problems(CATALOGUE, code) == []


def test_the_human_decisions_are_rule_11a() -> None:
    listed = rule_11a_decisions(AGENTS_MD.read_text(encoding="utf-8"))
    assert [text.casefold() for text in listed] == [
        decision.action.casefold() for decision in HUMAN_DECISIONS
    ]


def test_whoami_names_the_rule_11a_decisions() -> None:
    assert tuple(
        decision.action for decision in HUMAN_DECISIONS
    ) == agent_tools_identity.HUMAN_DECISIONS


def test_a_human_decision_by_name_fails() -> None:
    assert _human(_entry("approve_analysis", "_read", "cards:read")) == [
        "approve_analysis: the name says 'approv', which is approving analysis or a RoadMap "
        "(AGENTS.md rule 11a)"
    ]


def test_a_handler_reaching_a_human_decision_fails() -> None:
    assert _human(
        _entry("plan_loop", "_approve", "loops:write"),
        _entry("stop_loop", "_cancel", "loops:write"),
    ) == [
        "plan_loop reaches LoopDocumentService.review: approving analysis or a RoadMap is a "
        "person's decision (AGENTS.md rule 11a)",
        "stop_loop reaches LoopService.cancel, which opens with require_human",
    ]


def test_a_gated_method_is_allowed_only_while_it_refuses_a_token() -> None:
    catalogue = (
        _entry("write_info", "_write_info", "loops:write"),
        _entry("assign_card", "_assign", "cards:write"),
    )
    assert _human(*catalogue) == []
    refusal = 'raise Forbidden("Info is a person\'s decision", code="human_action_required")'
    assert refusal in FIXTURE_DOCUMENTS
    ungated = _fixture_code(documents=FIXTURE_DOCUMENTS.replace(refusal, "return None"))
    assert _human(*catalogue, code=ungated) == [
        "write_info reaches LoopDocumentService.save_info, which no longer refuses a token for "
        "editing Info (AGENTS.md rule 11a)"
    ]


def test_a_stale_rule_11a_list_fails() -> None:
    renamed = (HumanDecision("resetting a scope", ("reset",), ("LoopDocumentService.clear",)),)
    editor = {"ask_person": frozenset({"LoopQaService.close"})}
    assert human_problems(
        [], _fixture_code(), renamed, {"CardService.finish": "x"}, editor, {}, {}
    ) == [
        "the rule-11a list names LoopDocumentService.clear, which the services no longer define",
        "the rule-11a list names CardService.finish, which the services no longer define",
        "the rule-11a list names LoopQaService.close, which the services no longer define",
    ]


def test_rule_11a_is_read_from_the_rule_itself() -> None:
    text = (
        "11a. **Planning decisions are human decisions.** Approving a plan,\n"
        "    resetting a scope, and deleting a board reject agent tokens regardless of scope."
    )
    assert rule_11a_decisions(text) == ["Approving a plan", "resetting a scope", "deleting a board"]
    assert rule_11a_decisions("no such rule") == []


def test_ask_person_may_reach_the_editor_decisions_through_the_explicit_check() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW)
    assert _human(_entry("ask_person", "_ask_person", "loops:read"), code=code) == []
    assert reach(code, "_ask_person").methods == {
        "LoopDocumentService.review",
        "LoopQaService.accept_implementation",
    }


def test_the_exception_holds_only_while_each_method_opens_with_the_explicit_check() -> None:
    # The fixture's review still opens with require_human: the exception no longer matches it.
    assert _human(_entry("ask_person", "_ask_person", "loops:read")) == [
        "ask_person reaches LoopDocumentService.review, which no longer opens with "
        "require_person_or_editor_decision (the exception for deciding in the editor)"
    ]


def test_the_exception_is_ask_persons_alone() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW)
    assert _human(_entry("ask_agents", "_ask_person", "loops:read"), code=code) == [
        "ask_agents reaches LoopDocumentService.review: approving analysis or a RoadMap is a "
        "person's decision (AGENTS.md rule 11a)",
        "ask_agents reaches LoopQaService.accept_implementation: accepting implementation or QA "
        "is a person's decision (AGENTS.md rule 11a)",
    ]


def test_a_cancel_qas_decision_and_finalizing_stay_refused_also_to_ask_person() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW)
    assert _human(_entry("ask_person", "_ask_too_much", "loops:read"), code=code) == [
        "ask_person reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)",
        "ask_person reaches LoopQaService.decide: accepting implementation or QA is a person's "
        "decision (AGENTS.md rule 11a)",
        "ask_person reaches LoopService.cancel, which opens with require_human",
    ]


def test_the_exception_lists_exactly_the_four_methods_of_the_five_decisions(code: Code) -> None:
    assert dict(EDITOR_DECISIONS) == {
        "ask_person": {
            "LoopDocumentService.review",
            "TicketWorkService.clear_wait",
            "LoopService.confirm_human_ticket",
            "LoopQaService.accept_implementation",
        }
    }
    assert reach(code, "ask_person").methods >= EDITOR_DECISIONS["ask_person"]
    for method in ("LoopDocumentService.reset", "LoopQaService.decide", "LoopService.cancel"):
        assert _opens_with_require_human(code.methods[method])
    assert not _opens_with_editor_check(code.methods["LoopDocumentService.reset"])


def test_fasttrack_exception_lists_exact_methods_and_blocks_sensitive_ones(code: Code) -> None:
    assert dict(FASTTRACK_DECISIONS) == {
        "fasttrack_decide": {
            "LoopDocumentService.review",
            "TicketWorkService.clear_wait",
            "LoopService.confirm_human_ticket",
            "LoopService.confirm_all_ready_human_tickets",
            "PocDecisionService.answer",
            "PocDecisionService.answer_all_open",
            "LoopQaService.accept_implementation",
        }
    }
    reached = reach(code, "fasttrack_decide").methods
    assert reached >= FASTTRACK_DECISIONS["fasttrack_decide"]
    for method in FASTTRACK_DECISIONS["fasttrack_decide"]:
        assert _opens_with_fasttrack_check(code.methods[method]), method
        assert _enforces_fasttrack_board_gate(code, method), method
    for forbidden in (
        "LoopDocumentService.reset",
        "LoopService.cancel",
        "LoopStopService.write",
        "LoopWorkInstructionService.write",
        "BoardService.update",
        "LoopQaService.decide",
    ):
        assert forbidden not in reached
    # A close is final: finalize is reached through accept_implementation, by design, and only
    # while it opens with its Fasttrack branch.
    finalize = "LoopHistoryService.finalize"
    assert dict(REACHED_BY_DESIGN["fasttrack_decide"]).keys() == {finalize}
    assert finalize in reached
    assert opens_with_fasttrack_branch(code.methods[finalize])
    # Negative fixture: if fasttrack_decide reached reset, cancel or QA decide, the guard fails.
    fixture = _fixture_code(documents=EDITOR_REVIEW)
    problems = human_problems(
        [_entry("fasttrack_decide", "_ask_too_much", "loops:decide")],
        fixture,
        decisions=FIXTURE_DECISIONS,
        gated=GATED,
        editor={},
        fasttrack={"fasttrack_decide": frozenset({"LoopDocumentService.review"})},
        by_design={},
    )
    assert problems == [
        "fasttrack_decide reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)",
        "fasttrack_decide reaches LoopQaService.decide: accepting implementation or QA is a "
        "person's decision (AGENTS.md rule 11a)",
        "fasttrack_decide reaches LoopService.cancel, which opens with require_human",
    ]


def test_ask_person_reaches_finalize_only_through_its_fasttrack_branch(code: Code) -> None:
    finalize = "LoopHistoryService.finalize"
    assert dict(REACHED_BY_DESIGN["ask_person"]).keys() == {finalize}
    assert finalize in reach(code, "ask_person").methods
    assert opens_with_fasttrack_branch(code.methods[finalize])


FASTTRACK_FINALIZE = """
    def finalize(self, repos, loop_id, actor, workflow_mode):
        if actor.editor_decision is not None:
            actor.require_person_or_fasttrack_decision(
                "Finalizing a Loop", workflow_mode=workflow_mode
            )
        else:
            actor.require_human("Finalizing a Loop")
"""
PLAIN_FINALIZE = """
    def finalize(self, repos, loop_id, actor):
        actor.require_human("Finalizing a Loop")
"""
FAST_CLOSE = {"fasttrack_decide": frozenset({"LoopQaService.accept_implementation"})}
FINAL = {"fasttrack_decide": {"LoopHistoryService.finalize": "a close is final"}}


def _fast(qa: str, by_design: Mapping[str, Mapping[str, str]]) -> list[str]:
    """The rule-4 problems of a ``fasttrack_decide`` that closes through ``accept_implementation``
    of the QA module ``qa``."""
    return human_problems(
        [_entry("fasttrack_decide", "_close_fast", "loops:decide")],
        _fixture_code(qa=qa),
        FIXTURE_DECISIONS,
        GATED,
        {},
        FAST_CLOSE,
        by_design,
    )


def _method(source: str) -> Function:
    (function,) = module_functions(textwrap.dedent(source)).values()
    return function


def test_a_decision_below_a_function_beside_the_class_is_reported() -> None:
    code = _fixture_code(
        documents=EDITOR_REVIEW, qa=HANDING_QA, closing=FIXTURE_CLOSING, steps=FIXTURE_STEPS
    )
    assert _human(_entry("ask_person", "_ask_person", "loops:read"), code=code) == [
        "ask_person reaches LoopArchiveService.purge, which opens with require_human",
        "ask_person reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)",
    ]


REQUIRING_CLOSING = """
def close(host, actor, loop_id):
    actor.require_human("Closing a Loop")
    return None
"""


def test_a_function_beside_a_class_that_opens_with_require_human_is_reported() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW, qa=HANDING_QA, closing=REQUIRING_CLOSING)
    assert _human(_entry("ask_person", "_ask_person", "loops:read"), code=code) == [
        "ask_person reaches closing.close, which opens with require_human"
    ]


def test_a_decision_two_levels_below_an_exception_is_reported() -> None:
    """``ask_person`` may reach ``accept_implementation``; what that method's helper hands to
    another service is held to rule 4 as well, however deep."""
    code = _fixture_code(documents=EDITOR_REVIEW, qa=DEEP_QA)
    assert _human(_entry("ask_person", "_ask_person", "loops:read"), code=code) == [
        "ask_person reaches LoopArchiveService.purge, which opens with require_human",
        "ask_person reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)",
    ]


def test_a_method_reached_by_design_holds_only_while_it_opens_with_its_fasttrack_branch() -> None:
    closing = DEEP_QA.replace("        self.archive.purge(actor, loop_id)\n", "")
    branched = closing.replace(PLAIN_FINALIZE, FASTTRACK_FINALIZE)
    assert PLAIN_FINALIZE in closing and branched != closing
    assert _fast(branched, FINAL) == []
    assert _fast(closing, FINAL) == [
        "fasttrack_decide reaches LoopHistoryService.finalize, which no longer opens with its "
        "Fasttrack branch (require_person_or_fasttrack_decision with workflow_mode, else "
        "require_human)"
    ]
    # Not named as reached by design, it is the decision rule 11a reserves for a person.
    assert _fast(branched, {}) == [
        "fasttrack_decide reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)"
    ]


def test_the_fasttrack_branch_names_the_board_and_refuses_everyone_else() -> None:
    assert opens_with_fasttrack_branch(_method(FASTTRACK_FINALIZE))
    for broken in (
        FASTTRACK_FINALIZE.replace(", workflow_mode=workflow_mode", ""),
        FASTTRACK_FINALIZE.replace('actor.require_human("Finalizing a Loop")', "pass"),
        PLAIN_FINALIZE,
    ):
        assert not opens_with_fasttrack_branch(_method(broken)), broken


@pytest.mark.parametrize(
    ("opening", "gate"),
    [
        ('actor.require_person_or_fasttrack_decision("Closing", workflow_mode=mode)', True),
        ('actor.require_person_or_fasttrack_decision("Closing")', False),
        ('actor.require_person_or_fasttrack_decision("Closing", workflow_mode=None)', False),
        ('actor.require_decision_board("Closing", workflow_mode=mode)', True),
    ],
    ids=["fasttrack-with-board", "fasttrack-without-board", "fasttrack-board-none", "board"],
)
def test_a_board_gate_counts_only_when_it_looks_at_the_board(opening: str, gate: bool) -> None:
    qa = DEEP_QA.replace(
        'actor.require_decision_board("Accepting implementation", workflow_mode="fasttrack")',
        opening,
    )
    code = _fixture_code(qa=qa)
    assert _enforces_fasttrack_board_gate(code, "LoopQaService.accept_implementation") is gate
