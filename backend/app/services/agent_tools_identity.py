"""``whoami``: what the calling key is and what it may do, in one call.

``tools/list`` already offers only the tools a key's scopes cover. ``whoami`` says the rest a worker
needs before it starts: which key it is and when that key expires, which scopes it holds and which
tools they open, which scopes a person's key could also hold and what each would open, which
decisions no key can make, and whether deciding in the editor could apply: the installation's
setting and the key's right, both of which it needs. The tool list comes from the same filter as
``tools/list``, so the two never disagree.

The handler is public and typed on the attribute of the composition root it uses, so a unit test
runs it with the real ``AuthService`` on the registry fakes. Its catalogue entry is built here too
(``identity_tools``) and placed first by ``agent_tools.tool_catalog``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from ..core.context import DECIDE_SCOPE, MEMBER_TOKEN_SCOPES, ActorContext
from .agent_tools_decide import FORM_RULE
from .agent_tools_fasttrack import FASTTRACK_DECIDE, FASTTRACK_DECIDE_RULE
from .agent_tools_read import DECISION_LINK_RULE, ToolArguments, ToolResult
from .agent_tools_schema import AgentTool, missing_scopes, object_schema

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from .auth import AuthService

HUMAN_DECISIONS: tuple[str, ...] = (
    "approving analysis or a RoadMap",
    "resetting a scope",
    "editing Info",
    "confirming a human-only Ticket",
    "clearing a Ticket's wait",
    "accepting implementation or QA",
    "answering a POC decision",
    "writing a Loop's stop list",
    "writing a Loop's work instruction",
    "finalizing a Loop",
)
"""The decisions AGENTS.md rule 11a keeps for a signed-in person, in the rule's words; the
catalogue guard holds this tuple to its own list of them."""

_HUMAN_NOTE = (
    "A signed-in person makes these decisions; a key is refused with human_action_required "
    "whatever its scopes. Info stays yours to write while the Loop is draft or under analysis "
    "review; once planning has started, editing it is a person's. "
    "A Loop without a plan leaves draft with its first Ticket, so its Info is a person's from "
    "then on, and accepting its implementation is what closes it. The one exception: where the "
    "installation allows it and the person gave this key the right, they may approve the "
    "analysis or the RoadMap, clear a wait, confirm their task or accept the implementation in "
    "their editor, as a form ask_person brings them; a reset, QA and closing a Loop never. "
    "You record POC decisions and what is missing (record_poc_decision, report_missing) and read "
    "the answers (list_poc_decisions); a person answers them and writes the Loop's stop list and "
    "its work instruction. "
    + DECISION_LINK_RULE
)


_EDITOR_DECISIONS_NOTE = (
    "Deciding in the editor needs both switches: the installation's setting, which its operator "
    "turns on, and the right on this key, which only the signed-in person who owns the key can "
    "give when issuing it or, as administrator, when editing their own key. "
    + FORM_RULE
    + " On a Fasttrack board, the same two switches also open fasttrack_decide for permitted "
    "daily decisions in the conversation. "
    + FASTTRACK_DECIDE_RULE
    + " With either switch missing (or on any Strict board for fasttrack_decide), every decision "
    "in human_only is refused with human_action_required."
)


class IdentityReading(Protocol):
    """What ``whoami`` uses of the composition root."""

    @property
    def auth(self) -> AuthService: ...


def _first_sentence(text: str) -> str:
    head, _, _ = text.partition(". ")
    return head.rstrip(".") + "."


def tools_and_gaps(
    actor: ActorContext, tools: list[AgentTool], *, editor_decisions: bool = False
) -> tuple[ToolResult, ToolResult]:
    """The tools the actor may call, and for every member scope it lacks, the tools that scope
    would open (a tool that also needs another missing scope is not counted)."""
    offered = [
        tool
        for tool in tools
        if not missing_scopes(tool, actor)
        and (editor_decisions or tool.name != FASTTRACK_DECIDE)
    ]
    available: ToolResult = {tool.name: _first_sentence(tool.description) for tool in offered}
    gaps: ToolResult = {}
    for scope in MEMBER_TOKEN_SCOPES:
        # The right to decide in the editor is reported on its own under editor_decisions.
        if actor.has_scope(scope) or scope == DECIDE_SCOPE:
            continue
        opened = [
            tool.name
            for tool in tools
            if tool not in offered
            and (editor_decisions or tool.name != FASTTRACK_DECIDE)
            and set(missing_scopes(tool, actor)) == {scope}
        ]
        gaps[scope] = opened
    return available, gaps


def whoami(services: IdentityReading, actor: ActorContext, args: ToolArguments) -> ToolResult:
    actor.require("boards:read")
    del args  # whoami takes no arguments
    # Imported here: agent_tools builds its catalogue from this module's entry.
    from .agent_tools import tool_catalog

    decisions = services.auth.editor_decisions(actor)
    available, gaps = tools_and_gaps(
        actor,
        list(tool_catalog().values()),
        editor_decisions=decisions["installation_allows"],
    )
    return {
        "actor": {"id": actor.actor_id, "name": actor.actor_name, "type": actor.actor_type},
        "key": services.auth.current_key(actor),
        "scopes": sorted(actor.scopes),
        "tools": available,
        "missing_scopes": gaps,
        "human_only": {"decisions": list(HUMAN_DECISIONS), "note": _HUMAN_NOTE},
        "editor_decisions": {
            **decisions,
            "note": _EDITOR_DECISIONS_NOTE,
        },
        "next_step": (
            "Call list_boards to find a board, then loop_summaries for where its Loops stand "
            "and list_tickets (with assignee me, a column, state or needs_person) for the Tickets "
            "to choose from. Ask an administrator to review missing permissions in Settings. "
            "Only the owner can grant decision rights."
        ),
    }


def identity_tools() -> list[AgentTool]:
    """The catalogue entry of ``whoami``."""
    return [
        AgentTool(
            name="whoami",
            description=(
                "Say which key you are using and what it may do: the key's name, who issued it "
                "and when it expires, your scopes and the tools they open, the scopes you lack "
                "and what each would open, the decisions only a person can make, and whether "
                "this installation and key allow deciding in the editor. Call it first."
            ),
            scopes=("boards:read",),
            input_schema=object_schema({}),
            handler=whoami,
        )
    ]


__all__ = ["HUMAN_DECISIONS", "IdentityReading", "identity_tools", "tools_and_gaps", "whoami"]
