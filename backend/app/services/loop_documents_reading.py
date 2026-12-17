"""What a Loop's documents read as: the documents route's slots with their approvals, and the
bounded, versioned context a generation run or an external agent reads."""

from __future__ import annotations

from pydantic import JsonValue

from ..db.generated.board import LoopApprovalsRow, LoopsRow
from ..repositories.board import BoardRepositories
from ..schemas.briefs import HumanBriefWriter, RoadmapBrief
from ..schemas.loop_documents import AnalysisPayload, PlanPayload
from ..schemas.loop_qa import QaInstructions
from .decision_requests import approval_marks
from .loop_documents_views import (
    ApprovalEntry,
    ContextDocument,
    DocumentsView,
    LoopContext,
    approval_entry,
    document_payload,
    document_view,
)
from .loop_plans import LoopPlanService
from .loops import DOCUMENT_KINDS, document_slots, latest_approvals, stale_reasons


def _marked(repos: BoardRepositories, approval: LoopApprovalsRow) -> ApprovalEntry:
    """The decision as the documents route shows it, with how it was asked for and taken."""
    entry = approval_entry(approval)
    marks = approval_marks(repos, approval)
    if "asked_through" in marks:
        entry["asked_through"] = marks["asked_through"]
    if "taken_through" in marks:
        entry["taken_through"] = marks["taken_through"]
    return entry


def documents_view(repos: BoardRepositories, loop: LoopsRow) -> DocumentsView:
    """Each document slot of the Loop with its revisions and staleness, and the decisions."""
    loop_id = loop.id
    documents = document_slots(repos.documents.current_or_approved(loop_id))
    approvals = latest_approvals(repos.approvals.newest_first(loop_id))
    stale = stale_reasons(documents, approvals)
    return {
        "loop_id": loop_id,
        "loop_version": loop.version,
        "documents": {
            kind: document_view(
                loop_id,
                kind,
                documents,
                approvals,
                stale,
                repos.documents.page(loop_id, kind, limit=20, offset=0),
            )
            for kind in DOCUMENT_KINDS
        },
        "approvals": {
            scope: _marked(repos, approval) for scope, approval in approvals.items()
        },
    }


def collect_loop_context(
    repos: BoardRepositories, loop: LoopsRow, plans: LoopPlanService
) -> LoopContext:
    """Bounded, versioned context for a generation run or an external agent."""
    documents = document_slots(repos.documents.current_or_approved(loop.id))
    context_documents: dict[str, ContextDocument | None] = {}
    for kind in DOCUMENT_KINDS:
        current = documents[kind].current
        context_documents[kind] = (
            {
                "revision_id": current.id,
                "revision_number": current.revision_number,
                "content": current.content,
                "payload": document_payload(current),
            }
            if current
            else None
        )
    plan = plans.plan_view(repos, loop)
    return {
        "loop_id": loop.id,
        "loop_key": loop.key,
        "loop_name": loop.name,
        "goal": loop.goal,
        "stage": loop.stage,
        "documents": context_documents,
        "plan": {
            "plan_id": plan["plan_id"],
            "revision_number": plan["revision_number"],
            "phases": [
                {
                    "id": phase["id"],
                    "number": phase["number"],
                    "name": phase["name"],
                    "objective": phase["objective"],
                    "state": phase["state"],
                    "tickets": [
                        {
                            "id": ticket["id"],
                            "key": ticket["key"],
                            "title": ticket["title"],
                            "completed_at": ticket["completed_at"],
                            "ready": ticket["ready"],
                            "human_action_required": ticket["human_action_required"],
                        }
                        for ticket in phase["tickets"]
                    ],
                }
                for phase in plan["phases"]
            ],
        },
        "labels": [label.name for label in repos.labels.all()],
    }


def context_schemas() -> dict[str, JsonValue]:
    """The JSON schemas an external agent writes the Loop's documents in."""
    return {
        "analysis": AnalysisPayload.model_json_schema(),
        "roadmap": PlanPayload.model_json_schema(),
        "qa": QaInstructions.model_json_schema(),
        "analysis_brief": HumanBriefWriter.model_json_schema(),
        "roadmap_brief": RoadmapBrief.model_json_schema(),
    }
