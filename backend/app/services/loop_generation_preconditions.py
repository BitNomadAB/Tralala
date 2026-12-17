"""What a Loop must hold before a generation run for a purpose may start."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.errors import Conflict
from ..db.generated.board import LoopsRow
from .loops_stage import (
    Approvals,
    DocumentSlots,
    StaleReasons,
    analysis_approved,
    analysis_ready_for_autopilot,
    roadmap_approved,
)


@dataclass(frozen=True, slots=True)
class LoopState:
    """The Loop as a precondition reads it: its documents, approvals, what is stale and the
    execution policy in force."""

    loop: LoopsRow
    documents: DocumentSlots
    approvals: Approvals
    stale: StaleReasons
    execution_policy: str = "gated"


def require_precondition(purpose: str, state: LoopState) -> None:
    loop, documents, approvals, stale = state.loop, state.documents, state.approvals, state.stale
    execution_policy = state.execution_policy
    if purpose == "analysis":
        if documents["info"].current is None:
            raise Conflict(
                "Analysis needs a current Info revision written by a human",
                code="document_stale",
                details={"missing": "info"},
            )
        return
    if purpose == "analysis_human":
        technical = documents["analysis_ai"].current
        if technical is None or not technical.payload_json:
            raise Conflict(
                "There is no technical analysis to write for people",
                code="document_empty",
                details={"kind": "analysis_ai"},
            )
        if analysis_approved(documents, approvals, stale):
            # Rewriting what a person approved would withdraw the approval behind their back.
            raise Conflict(
                "The analysis is approved; request changes or reset it before it is rewritten",
                code="approval_exists",
                details={"scope": "analysis"},
            )
        return
    if purpose == "roadmap_human":
        technical = documents["roadmap_ai"].current
        if technical is None or not technical.payload_json:
            raise Conflict(
                "There is no technical RoadMap to write for people",
                code="document_empty",
                details={"kind": "roadmap_ai"},
            )
        if roadmap_approved(documents, approvals, stale):
            raise Conflict(
                "The RoadMap is approved; request changes or reset it before it is rewritten",
                code="approval_exists",
                details={"scope": "roadmap"},
            )
        return
    if purpose == "roadmap":
        if execution_policy == "autopilot":
            if not (
                analysis_approved(documents, approvals, stale)
                or analysis_ready_for_autopilot(documents, stale)
            ):
                raise Conflict(
                    "RoadMap generation requires a current analysis",
                    code="document_stale",
                    details={"scope": "analysis"},
                )
            return
        if not analysis_approved(documents, approvals, stale):
            raise Conflict(
                "RoadMap generation requires a current approved analysis",
                code="approval_required",
                details={"scope": "analysis"},
            )
        return
    if loop.implementation_approval_id is None and loop.stage != "awaiting_qa":
        raise Conflict(
            "QA instructions are generated after implementation is accepted",
            code="approval_required",
            details={"scope": "implementation"},
        )
