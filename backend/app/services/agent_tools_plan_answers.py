"""What the plan tools answer about a document handed in: its revisions and states, its brief, and
where a person reviews it (``decision_link``), also on a refusal over an approval."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import JsonValue

from ..core.errors import ApiError
from .agent_tools_args import ToolResult
from .agent_tools_decision_links import refused_at, tool_decision_link
from .agent_tools_loop_next import review_step
from .loops import DOCUMENT_KINDS

if TYPE_CHECKING:
    from .loop_documents_views import DocumentsView


def documents_answer(view: DocumentsView, kinds: tuple[str, ...]) -> ToolResult:
    documents = view["documents"]
    return {
        "loop_version": view["loop_version"],
        "documents": {
            kind: {
                "state": documents[kind]["state"],
                "revision_id": documents[kind]["current_revision_id"],
                "revision_number": documents[kind]["current_revision_number"],
            }
            for kind in kinds
        },
        "stale_reasons": {
            kind: documents[kind]["stale_reasons"]
            for kind in DOCUMENT_KINDS
            if documents[kind]["stale_reasons"]
        },
    }


def plan_id(view: DocumentsView) -> str | None:
    payload: JsonValue = view["documents"]["roadmap_ai"]["current_payload"]
    if isinstance(payload, dict):
        plan_id = payload.get("plan_id")
        if isinstance(plan_id, str):
            return plan_id
    return None


def brief_answer(view: DocumentsView, kind: str) -> ToolResult:
    """Whether the human view is a brief, and who wrote it."""
    provenance = view["documents"][kind]["current_provenance"]
    return {"written": provenance.get("written") is True, "through": provenance.get("through")}


def over_approval(
    refusal: ApiError, kind: str, *, board_id: str, loop_id: str, public_url: str | None
) -> ApiError:
    """A token's analysis, RoadMap or brief over one a person approved (``403
    human_action_required``), with ``decision_link``: that document in the Loop's Plan tab, where
    the person requests changes or resets it. The service refuses only after it found the Loop's
    row by ``loop_id``, so the id is the row's own and no key reaches the address."""
    link = tool_decision_link(
        "analysis" if kind == "analysis" else "roadmap",
        board_id=board_id,
        loop_id=loop_id,
        public_url=public_url,
    )
    return refused_at(refusal, link, "The person does that in the Loop's Plan tab")


def review_link(
    view: DocumentsView,
    scope: Literal["analysis", "roadmap"],
    *,
    board_id: str,
    loop_id: str,
    public_url: str | None,
) -> str | None:
    """``decision_link`` of a hand-in: the document of ``scope`` (``analysis`` or ``roadmap``) in
    the Loop's Plan tab while it waits for a person's review, as ``loop_summaries`` reads its
    states (``review_step``); None when it waits for another hand-in. The service stored it after
    it found the Loop's row by ``loop_id``, so the id is the row's own and no key reaches the
    address."""
    documents = view["documents"]
    name = "analysis" if scope == "analysis" else "RoadMap"
    states = [documents[f"{scope}_ai"]["state"], documents[scope]["state"]]
    if review_step(name, states)[1] != "person":
        return None
    return tool_decision_link(scope, board_id=board_id, loop_id=loop_id, public_url=public_url)


__all__ = [
    "brief_answer",
    "documents_answer",
    "over_approval",
    "plan_id",
    "review_link",
]
