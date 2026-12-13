"""Chat-driven Fasttrack decisions: one narrow worker tool guarded by the server's three-way gate.

On a Fasttrack board, when the installation's ``TRALALA_EDITOR_DECISIONS`` setting is on and the
calling key holds ``loops:decide`` from an active owner, the person in the conversation may ask
their coding session to carry out permitted daily decisions without switching to the browser:

- ``approve_analysis`` / ``approve_roadmap`` (``LoopDocumentService.review``)
- ``confirm_ticket`` / ``confirm_all_tickets`` (``LoopService.confirm_human_ticket`` /
  ``LoopService.confirm_all_ready_human_tickets``)
- ``clear_wait`` (``TicketWorkService.clear_wait``)
- ``approve_poc_decisions`` (``PocDecisionService.answer`` with ``ok`` /
  ``PocDecisionService.answer_all_open``)
- ``close_loop`` (``LoopQaService.accept_implementation`` with ``fasttrack_verified`` or
  ``without_plan`` and optional ``accept_open_poc_decisions``)

Every call re-verifies all three gates through ``AuthService.fasttrack_decision_actor``, stamps
every history entry with ``taken_through`` (key name and ``via: "fasttrack_key"``), and refuses
Strict boards with ``403 human_action_required``. Sensitive actions (reset, cancel, stop list,
work instruction, board mode changes, formal QA, key management) are never reachable here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Final, Protocol, TypeIs

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.errors import ValidationFailure
from ..schemas.cards import TicketWaitClear
from ..schemas.loops import (
    ApprovalRequest,
    BulkHumanConfirmation,
    HumanConfirmation,
    ImplementationAcceptance,
)
from ..schemas.poc_decisions import PocDecisionAnswerCreate
from .agent_tools_listing import loop_id_of
from .agent_tools_read import ToolArguments, ToolResult, _require, _text
from .agent_tools_schema import AgentTool, ArgumentSchema, object_schema, string_argument
from .decision_requests import VIA_FASTTRACK

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from .auth import AuthService
    from .cards import CardService
    from .loop_documents import LoopDocumentService
    from .loop_qa import LoopQaService
    from .loops import LoopService
    from .poc_decisions import PocDecisionService
    from .ticket_work import TicketWorkService

FASTTRACK_DECIDE: Final = "fasttrack_decide"
FASTTRACK_DECIDE_ACTIONS: Final[tuple[str, ...]] = (
    "approve_analysis",
    "approve_roadmap",
    "confirm_ticket",
    "confirm_all_tickets",
    "clear_wait",
    "approve_poc_decisions",
    "close_loop",
)
PLANNING_RULE: Final = (
    "Check read_loop for board.workflow_mode and loop.execution_policy. Strict always enforces "
    "gated review of both analysis and RoadMap. Fasttrack supports gated too. With analysis_gate, "
    "analysis approval is required and a valid RoadMap publishes automatically. With "
    "autopilot, a current complete analysis can go straight to RoadMap planning and is approved "
    "when the valid RoadMap publishes."
)
FASTTRACK_DECIDE_RULE: Final = (
    "Only call fasttrack_decide on a Fasttrack board after the person in the conversation "
    "explicitly asked for or approved that decision. Never infer consent from autopilot. "
    "It requires TRALALA_EDITOR_DECISIONS on and an active owner's key with loops:decide, "
    "loops:read and cards:read. Strict boards refuse it even if tools/list shows it. "
    "Resets, cancellation, stop lists, work instructions, board mode changes, formal QA and "
    "key management stay in Tralala."
)
FASTTRACK_ACTION_RULE: Final = (
    "For approve_poc_decisions pass decision_id for one OK. Omitting it approves all open "
    "POC decisions, excluding missing items unless include_missing is true. Get explicit "
    "consent for bulk actions. Use close_loop only for an approved close after verification "
    "(fasttrack_verified with a plan, no QA without a plan). Closing leaves POC decisions "
    "alone unless accept_open_poc_decisions is true, which still excludes missing items."
)


_ANALYSIS_KINDS: Final = ("info", "analysis_ai", "analysis")
_ROADMAP_KINDS: Final = ("info", "analysis_ai", "analysis", "roadmap_ai", "roadmap")


class FasttrackDeciding(Protocol):
    """What ``fasttrack_decide`` uses of the composition root."""

    @property
    def auth(self) -> AuthService: ...

    @property
    def card(self) -> CardService: ...

    @property
    def loop(self) -> LoopService: ...

    @property
    def loop_document(self) -> LoopDocumentService: ...

    @property
    def loop_qa(self) -> LoopQaService: ...

    @property
    def poc_decisions(self) -> PocDecisionService: ...

    @property
    def ticket_work(self) -> TicketWorkService: ...


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _bool(value: JsonValue, *, name: str, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise ValidationFailure(f"{name} must be a boolean", details={"argument": name})


def _string_list(value: JsonValue, *, name: str) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValidationFailure(
            f"{name} must be a list of strings", details={"argument": name}
        )
    return [item for item in value if isinstance(item, str)]


def _current_revisions(
    documents: object, kinds: tuple[str, ...]
) -> dict[str, str]:
    if not _is_mapping(documents):
        return {}
    revisions: dict[str, str] = {}
    for kind in kinds:
        slot = documents.get(kind)
        if not _is_mapping(slot):
            continue
        rev_id = slot.get("current_revision_id")
        if isinstance(rev_id, str) and rev_id:
            revisions[kind] = rev_id
    return revisions


def _run_action(
    services: FasttrackDeciding,
    person: ActorContext,
    board_id: str,
    loop_id: str,
    action: str,
    args: ToolArguments,
) -> Mapping[str, object]:
    """Execute one validated Fasttrack decision as ``person`` through the canonical service."""
    note = _text(args.get("note")) or ""
    if action in ("approve_analysis", "approve_roadmap"):
        scope = "analysis" if action == "approve_analysis" else "roadmap"
        kinds = _ANALYSIS_KINDS if scope == "analysis" else _ROADMAP_KINDS
        docs_view = services.loop_document.documents(board_id, loop_id)
        revisions = _current_revisions(docs_view["documents"], kinds)
        payload = ApprovalRequest(
            decision="approved",
            version=docs_view["loop_version"],
            revisions=revisions,
            feedback=note,
        )
        return services.loop_document.review(person, board_id, loop_id, scope, payload)
    if action == "confirm_ticket":
        card_id = _require(args, "card_id")
        card = services.card.get(board_id, loop_id, card_id)
        return services.loop.confirm_human_ticket(
            person,
            board_id,
            loop_id,
            card_id,
            HumanConfirmation(version=card["version"], note=note),
        )
    if action == "confirm_all_tickets":
        return services.loop.confirm_all_ready_human_tickets(
            person, board_id, loop_id, BulkHumanConfirmation(note=note)
        )
    if action == "clear_wait":
        card_id = _require(args, "card_id")
        card = services.card.get(board_id, loop_id, card_id)
        return services.ticket_work.clear_wait(
            person, board_id, loop_id, card_id, TicketWaitClear(version=card["version"])
        )
    if action == "approve_poc_decisions":
        decision_id = _text(args.get("decision_id"))
        if decision_id is not None:
            return services.poc_decisions.answer(
                person, board_id, loop_id, decision_id, PocDecisionAnswerCreate(answer="ok")
            )
        include_missing = _bool(args.get("include_missing"), name="include_missing")
        return services.poc_decisions.answer_all_open(
            person, board_id, loop_id, include_missing=include_missing
        )
    if action == "close_loop":
        loop = services.loop.get(board_id, loop_id)
        accept_open_poc = _bool(
            args.get("accept_open_poc_decisions"), name="accept_open_poc_decisions"
        )
        accept_unfinished = _bool(args.get("accept_unfinished"), name="accept_unfinished")
        unfinished_ids = (
            _string_list(args.get("unfinished_ids"), name="unfinished_ids")
            if accept_unfinished
            else None
        )
        if accept_unfinished and unfinished_ids is None:
            raise ValidationFailure(
                "accept_unfinished requires unfinished_ids naming the open Tickets seen",
                details={"argument": "unfinished_ids"},
            )
        acceptance = ImplementationAcceptance(
            version=loop["version"],
            qa_status="fasttrack_verified",
            note=note,
            accept_open_poc_decisions=accept_open_poc,
            accept_unfinished=accept_unfinished,
            unfinished_ids=unfinished_ids,
        )
        return services.loop_qa.accept_implementation(person, board_id, loop_id, acceptance)
    raise ValidationFailure(
        f"Unknown action: {action}",
        details={"argument": "action", "allowed": list(FASTTRACK_DECIDE_ACTIONS)},
    )


def fasttrack_decide(
    services: FasttrackDeciding, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    """Carry out one permitted daily decision on a Fasttrack board as the key's owner after the
    person explicitly requested or approved it in the conversation."""
    actor.require("loops:decide")
    actor.require("loops:read")
    actor.require("cards:read")
    board_id = _require(args, "board_id")
    action = _require(args, "action")
    if action not in FASTTRACK_DECIDE_ACTIONS:
        raise ValidationFailure(
            f"Unknown action: {action}",
            details={"argument": "action", "allowed": list(FASTTRACK_DECIDE_ACTIONS)},
        )
    workflow_mode, _ = services.loop.board_policy(board_id)
    person = services.auth.fasttrack_decision_actor(actor, workflow_mode=workflow_mode)
    loop_id = loop_id_of(services, args)
    outcome = _run_action(services, person, board_id, loop_id, action, args)
    granted = person.editor_decision
    return {
        "action": action,
        "board_id": board_id,
        "loop_id": loop_id,
        "decided_by": person.actor_name,
        "taken_through": (
            None
            if granted is None
            else {
                "credential_id": granted.credential_id,
                "key_name": granted.key_name,
                "via": VIA_FASTTRACK,
            }
        ),
        "result": dict(outcome),
    }


def fasttrack_tools(board_id: ArgumentSchema) -> list[AgentTool]:
    """The catalogue entry for chat-driven Fasttrack decisions."""
    return [
        AgentTool(
            name=FASTTRACK_DECIDE,
            description=(
                "Carry out a permitted daily decision on a Fasttrack board as your key's owner: "
                + ", ".join(FASTTRACK_DECIDE_ACTIONS)
                + ". "
                + FASTTRACK_DECIDE_RULE
                + " "
                + FASTTRACK_ACTION_RULE
            ),
            scopes=("loops:decide", "loops:read", "cards:read"),
            input_schema=object_schema(
                {
                    "board_id": board_id,
                    "loop_id": string_argument("Loop id or key (FA027) from loop_summaries"),
                    "action": {
                        "type": "string",
                        "enum": list(FASTTRACK_DECIDE_ACTIONS),
                        "description": "Decision to perform. Choose one of the listed actions.",
                    },
                    "card_id": string_argument(
                        "Ticket id; required for confirm_ticket and clear_wait"
                    ),
                    "decision_id": string_argument(
                        "Optional single POC decision id for approve_poc_decisions; omit to "
                        "approve all open POC decisions in the Loop"
                    ),
                    "include_missing": {
                        "type": "boolean",
                        "description": (
                            "With approve_poc_decisions: also mark open missing-from-person "
                            "records as OK; defaults to false"
                        ),
                    },
                    "accept_open_poc_decisions": {
                        "type": "boolean",
                        "description": (
                            "With close_loop: atomically mark all open POC decisions (not "
                            "missing records) as OK before closing; defaults to false"
                        ),
                    },
                    "accept_unfinished": {
                        "type": "boolean",
                        "description": (
                            "With close_loop: close even when delivery Tickets are still open; "
                            "requires unfinished_ids"
                        ),
                    },
                    "unfinished_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "With close_loop and accept_unfinished: exact ids of the open "
                            "Tickets the person explicitly accepted leaving unfinished"
                        ),
                    },
                    "note": string_argument(
                        "Optional short note recorded with the approval, confirmation or close"
                    ),
                },
                required=["board_id", "loop_id", "action"],
            ),
            handler=fasttrack_decide,
        )
    ]


__all__ = [
    "FASTTRACK_ACTION_RULE",
    "FASTTRACK_DECIDE",
    "FASTTRACK_DECIDE_ACTIONS",
    "FASTTRACK_DECIDE_RULE",
    "PLANNING_RULE",
    "FasttrackDeciding",
    "fasttrack_decide",
    "fasttrack_tools",
]
