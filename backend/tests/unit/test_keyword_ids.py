"""Service functions take their ids by name.

A function or method in ``app/services`` may not have two adjacent positional parameters that are
both annotated ``str`` and both named ``*_id``: the ids after the first take a bare ``*`` before
them, so every call names them and a swapped pair cannot be written silently. One leading id that is
the function's subject (a ``board_id`` followed by keyword-only values) may stay positional.

``POSITIONAL_IDS`` names, as ``<module>::<qualified name>``, the functions that broke the rule when
it came; the list only shrinks, and an entry that no longer breaks it fails until it is removed.
"""

from __future__ import annotations

import ast
import itertools
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
SERVICES = BACKEND_ROOT / "app" / "services"
# ``<module>::<qualified name>`` of the functions that took adjacent positional ids when the rule
# came; the list only shrinks.
POSITIONAL_IDS: frozenset[str] = frozenset(
    {
        "app/services/agent_tools_attachments.py::download_path",
        "app/services/agent_tools_discussions.py::seen",
        "app/services/agent_tools_documents.py::loop_overview",
        "app/services/agent_tools_listing.py::_write_one",
        "app/services/agent_tools_plan.py::Instructions.instructions",
        "app/services/agent_tools_plan.py::Instructions.require_instructions",
        "app/services/agent_tools_read.py::_loop_lists",
        "app/services/agent_tools_read.py::_ticket_location",
        "app/services/agent_tools_read.py::_ticket_records",
        "app/services/agent_tools_tickets.py::_loop_columns",
        "app/services/agent_tools_tickets.py::_note_follow_up",
        "app/services/agent_tools_tickets.py::_recent",
        "app/services/agent_tools_write.py::_resolve_list",
        "app/services/attachments.py::AttachmentService._insert_upload",
        "app/services/attachments.py::AttachmentService.delete",
        "app/services/attachments.py::AttachmentService.for_ticket",
        "app/services/attachments.py::AttachmentService.get",
        "app/services/attachments.py::AttachmentService.read_bytes",
        "app/services/attachments.py::AttachmentService.read_text",
        "app/services/board_reference.py::BoardReferenceService.approve",
        "app/services/board_reference.py::BoardReferenceService.reject",
        "app/services/board_work.py::BoardWorkService.record",
        "app/services/checklists.py::ChecklistService.add_item",
        "app/services/checklists.py::ChecklistService.create",
        "app/services/checklists.py::ChecklistService.delete",
        "app/services/checklists.py::ChecklistService.delete_item",
        "app/services/checklists.py::ChecklistService.list",
        "app/services/checklists.py::ChecklistService.update",
        "app/services/checklists.py::ChecklistService.update_item",
        "app/services/comments.py::CommentService.create",
        "app/services/comments.py::CommentService.create_once",
        "app/services/comments.py::CommentService.delete",
        "app/services/comments.py::CommentService.list",
        "app/services/comments.py::CommentService.update",
        "app/services/comments.py::MentionQueue.queue",
        "app/services/decision_outcomes.py::DecisionOutcomeService.taken",
        "app/services/decision_requests.py::DecisionRequestService.asked",
        "app/services/decision_requests.py::DecisionRequestService.withdrawn",
        "app/services/discussion_creation.py::_start_roles",
        "app/services/discussion_editing.py::delete_message",
        "app/services/discussion_editing.py::edit_message",
        "app/services/discussion_editing.py::rewrite_message_events",
        "app/services/discussion_messages.py::_auto_run",
        "app/services/discussion_messages.py::add_message",
        "app/services/discussion_messages.py::delete_message",
        "app/services/discussion_messages.py::edit_message",
        "app/services/discussion_parts.py::DiscussionHost.get",
        "app/services/discussion_parts.py::RoundStarts.start",
        "app/services/discussion_reading.py::handed_over",
        "app/services/discussion_reading.py::mark_read",
        "app/services/discussion_thread_changes.py::edit",
        "app/services/discussion_thread_changes.py::review",
        "app/services/discussion_thread_changes.py::set_route",
        "app/services/discussions.py::DiscussionService.add_message",
        "app/services/discussions.py::DiscussionService.close",
        "app/services/discussions.py::DiscussionService.delete",
        "app/services/discussions.py::DiscussionService.delete_message",
        "app/services/discussions.py::DiscussionService.edit",
        "app/services/discussions.py::DiscussionService.edit_message",
        "app/services/discussions.py::DiscussionService.get",
        "app/services/discussions.py::DiscussionService.handed_over",
        "app/services/discussions.py::DiscussionService.mark_read",
        "app/services/discussions.py::DiscussionService.private_threads",
        "app/services/discussions.py::DiscussionService.reopen",
        "app/services/discussions.py::DiscussionService.review",
        "app/services/discussions.py::DiscussionService.set_route",
        "app/services/events.py::EventService.ensure_card",
        "app/services/events.py::EventService.ensure_discussion",
        "app/services/events.py::EventService.replay",
        "app/services/events.py::EventService.replay_card",
        "app/services/events.py::EventService.subscribe",
        "app/services/events.py::EventService.subscribe_card",
        "app/services/events.py::EventService.subscriber_count",
        "app/services/events.py::EventService.unsubscribe",
        "app/services/events.py::EventService.unsubscribe_card",
        "app/services/labels.py::LabelService.delete",
        "app/services/labels.py::LabelService.update",
        "app/services/loop_agents.py::LoopAgentService.get",
        "app/services/loop_agents.py::LoopAgentService.resolve",
        "app/services/loop_agents.py::LoopAgentService.set",
        "app/services/loop_documents.py::LoopDocumentService.after_technical",
        "app/services/loop_documents.py::LoopDocumentService.context",
        "app/services/loop_documents.py::LoopDocumentService.documents",
        "app/services/loop_documents.py::LoopDocumentService.reset",
        "app/services/loop_documents.py::LoopDocumentService.review",
        "app/services/loop_documents.py::LoopDocumentService.revision_history",
        "app/services/loop_documents.py::LoopDocumentService.save_info",
        "app/services/loop_documents.py::LoopDocumentService.submit_candidate",
        "app/services/loop_documents.py::LoopDocumentService.write_brief",
        "app/services/loop_generation.py::LoopGenerationService._resolve_agent",
        "app/services/loop_generation.py::LoopGenerationService._run",
        "app/services/loop_generation.py::LoopGenerationService._run_row",
        "app/services/loop_generation.py::LoopGenerationService._start",
        "app/services/loop_generation.py::LoopGenerationService._submit",
        "app/services/loop_generation.py::LoopGenerationService.cancel",
        "app/services/loop_generation.py::LoopGenerationService.get",
        "app/services/loop_generation.py::LoopGenerationService.instructions",
        "app/services/loop_generation.py::LoopGenerationService.list_runs",
        "app/services/loop_generation.py::LoopGenerationService.require_instructions",
        "app/services/loop_generation.py::LoopGenerationService.retry",
        "app/services/loop_generation.py::LoopGenerationService.start",
        "app/services/loop_generation.py::LoopGenerationService.start_human_view",
        "app/services/loop_generation_agents.py::PreferredAgents.resolve",
        "app/services/loop_generation_agents.py::agent_row",
        "app/services/loop_generation_agents.py::preferred_agent",
        "app/services/loop_generation_agents.py::resolve_agent",
        "app/services/loop_generation_execute.py::execute_run",
        "app/services/loop_generation_runs.py::_promote_run",
        "app/services/loop_generation_runs.py::attach_repositories",
        "app/services/loop_generation_runs.py::finish",
        "app/services/loop_generation_runs.py::promote",
        "app/services/loop_generation_runs.py::record_phase",
        "app/services/loop_generation_runs.py::record_trace",
        "app/services/loop_generation_runs.py::write_input",
        "app/services/loop_generation_tools.py::attach_workspace",
        "app/services/loop_history.py::LoopHistoryService._artifacts",
        "app/services/loop_history.py::LoopHistoryService.detail",
        "app/services/loop_history.py::LoopHistoryService.existing",
        "app/services/loop_links.py::LoopWorkflowLinks.start_human_view",
        "app/services/loop_links.py::StartGeneration.__call__",
        "app/services/loop_links.py::StartHumanView.__call__",
        "app/services/loop_notes.py::LoopNoteService.add",
        "app/services/loop_notes.py::LoopNoteService.list",
        "app/services/loop_plans.py::LoopPlanService._project",
        "app/services/loop_qa.py::LoopQaService._request_instructions",
        "app/services/loop_qa.py::LoopQaService.accept_implementation",
        "app/services/loop_qa.py::LoopQaService.cycle",
        "app/services/loop_qa.py::LoopQaService.decide",
        "app/services/loop_qa.py::LoopQaService.submit_instructions",
        "app/services/loop_qa.py::LoopQaService.submit_results",
        "app/services/loop_stops.py::LoopStopService.read",
        "app/services/loop_stops.py::LoopStopService.write",
        "app/services/loop_work_instruction.py::LoopWorkInstructionService.read",
        "app/services/loop_work_instruction.py::LoopWorkInstructionService.write",
        "app/services/loops.py::LoopService.archive",
        "app/services/loops.py::LoopService.cancel",
        "app/services/loops.py::LoopService.confirm_all_ready_human_tickets",
        "app/services/loops.py::LoopService.confirm_human_ticket",
        "app/services/loops.py::LoopService.get",
        "app/services/loops.py::LoopService.plan",
        "app/services/loops.py::LoopService.read_only",
        "app/services/loops.py::LoopService.readiness",
        "app/services/loops.py::LoopService.update",
        "app/services/mentions.py::MentionService._claim",
        "app/services/mentions.py::MentionService._execute",
        "app/services/mentions.py::MentionService._fail",
        "app/services/mentions.py::MentionService._read",
        "app/services/mentions.py::MentionService._submit",
        "app/services/mentions.py::MentionService._worker",
        "app/services/mentions.py::MentionService.list",
        "app/services/mentions.py::MentionService.queue",
        "app/services/mentions.py::MentionService.retry",
        "app/services/orchestrator.py::Orchestrator._read_run",
        "app/services/orchestrator.py::Orchestrator._run_state",
        "app/services/orchestrator.py::Orchestrator.run_round",
        "app/services/poc_decisions.py::PocDecisionService.answer",
        "app/services/poc_decisions.py::PocDecisionService.answer_all_open",
        "app/services/poc_decisions.py::PocDecisionService.list",
        "app/services/poc_decisions.py::PocDecisionService.record",
        "app/services/runs.py::RoundEngine.run_round",
        "app/services/runs.py::RunService._access_ended",
        "app/services/runs.py::RunService._execute",
        "app/services/runs.py::RunService._fail",
        "app/services/runs.py::RunService._finish",
        "app/services/runs.py::RunService._hand_over",
        "app/services/runs.py::RunService._prepare",
        "app/services/runs.py::RunService._read_run",
        "app/services/runs.py::RunService._record_round",
        "app/services/runs.py::RunService._run_loop",
        "app/services/runs.py::RunService._submit",
        "app/services/runs.py::RunService._summary",
        "app/services/runs.py::RunService._worker",
        "app/services/runs.py::RunService.get",
        "app/services/runs.py::RunService.list",
        "app/services/runs.py::RunService.pause",
        "app/services/runs.py::RunService.resume",
        "app/services/runs.py::RunService.start",
        "app/services/runs.py::RunService.stop",
        "app/services/runs_rounds.py::finish_run",
        "app/services/runs_views.py::require_run",
        "app/services/runs_views.py::run_summary",
        "app/services/search.py::SearchService.board",
        "app/services/templates.py::TemplateService.create_from_loop",
    }
)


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


def _service_functions() -> set[str]:
    return {
        f"{path.relative_to(BACKEND_ROOT).as_posix()}::{name}"
        for path in sorted(SERVICES.rglob("*.py"))
        if "__pycache__" not in path.parts
        for name in positional_ids(path.read_text(encoding="utf-8"))
    }


def test_no_service_function_takes_adjacent_positional_ids() -> None:
    found = _service_functions()
    assert sorted(found - POSITIONAL_IDS) == [], "take the ids after a bare * and name them"
    named = sorted(POSITIONAL_IDS - found)
    assert named == [], "takes its ids by name now: remove it from POSITIONAL_IDS"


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
