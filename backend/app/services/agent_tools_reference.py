"""The worker tool for a board's reference material: ``propose_reference_material``.

A key's text never becomes the material: ``BoardReferenceService.write`` stores whatever a key
writes, whatever its scopes, as the board's open proposal, and only a signed-in person approves or
rejects it (AGENTS.md rule 11a), which no tool does. The handler is typed on ``ReferenceProposing``,
the one attribute of the composition root it uses, so a unit test runs it with the real service on
the typed fakes. ``reference_summary`` is what ``read_board`` says of the material.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from ..core.context import ActorContext
from ..core.errors import ValidationFailure
from .agent_tools_args import required_text, text_or_none
from .agent_tools_read import ToolArguments, ToolResult
from .agent_tools_schema import AgentTool, ArgumentSchema, object_schema, string_argument

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from .board_reference import BoardReferenceService, ReferenceMaterial, ReferenceRevision

PROPOSE_REFERENCE_MATERIAL = "propose_reference_material"
REFERENCE_SHARING_RULE = (
    "The text is sent to every agent connected to the board, hosted services included, so it "
    "must never hold a password, a key, a token or other secret."
)


class ReferenceProposing(Protocol):
    """What ``propose_reference_material`` uses of the composition root."""

    @property
    def board_reference(self) -> BoardReferenceService: ...


def _revision(revision: ReferenceRevision | None) -> ToolResult | None:
    if revision is None:
        return None
    return {
        "id": revision["id"],
        "revision_number": revision["revision_number"],
        "status": revision["status"],
        "author_name": revision["author_name"],
        "created_at": revision["created_at"],
    }


def reference_summary(material: ReferenceMaterial) -> ToolResult:
    """The material as a board's overview names it: the revision the agents get and the proposal
    waiting for a person, each without its text (``read_instructions`` gives the current text)."""
    return {
        "current": _revision(material["current"]),
        "pending_proposal": _revision(material["pending"]),
    }


def propose_reference_material(
    services: ReferenceProposing, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("boards:write")
    board_id = required_text(args, "board_id")
    content = args.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValidationFailure("content is required", details={"argument": "content"})
    written = services.board_reference.write(
        actor, board_id, content, text_or_none(args.get("expected_revision_id"))
    )
    return {
        "proposal": _revision(written["written"]),
        **reference_summary(written),
        "next_step": (
            "A person approves or rejects the proposal on the board's Reference material page in "
            "Tralala. Until then every "
            "agent keeps the current text; a later proposal replaces this one."
        ),
    }


def reference_tools(board_id: ArgumentSchema) -> tuple[AgentTool]:
    """The catalogue entry of ``propose_reference_material``."""
    return (
        AgentTool(
            name=PROPOSE_REFERENCE_MATERIAL,
            description=(
                "Propose a new text for the board's reference material: the board's own "
                "guidance that every agent on the board gets with an analysis, a RoadMap or a "
                "discussion. Your text is only a proposal and replaces an open one; it applies "
                "once a signed-in person approves it, which no key can do. "
                + REFERENCE_SHARING_RULE
            ),
            scopes=("boards:write",),
            input_schema=object_schema(
                {
                    "board_id": board_id,
                    "content": string_argument(
                        "Markdown, the whole text, at most 20,000 characters"
                    ),
                    "expected_revision_id": string_argument(
                        "Optional: the current revision you wrote over (read_board names it); "
                        "a mismatch returns document_stale"
                    ),
                },
                required=["board_id", "content"],
            ),
            handler=propose_reference_material,
        ),
    )


__all__ = [
    "PROPOSE_REFERENCE_MATERIAL",
    "REFERENCE_SHARING_RULE",
    "ReferenceProposing",
    "propose_reference_material",
    "reference_summary",
    "reference_tools",
]
