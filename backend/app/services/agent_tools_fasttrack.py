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

Every action names what the person was shown, and the service refuses the call when that is no
longer what holds: the revisions of the documents (``409 document_stale``), the version of the
Ticket or the Loop (``409 version_conflict``), the ids of the Tickets or POC decisions a bulk
action or a close covers (``409 tickets_changed``, ``409 poc_decisions_changed``,
``409 unfinished_changed``) and the stop-list line a cleared wait names (``409 stop_not_named``).
The server cannot see the conversation, so this is what ties the record to what the person saw;
it cannot prove that a person saw it (``public_docs/Security_defaults.md``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.errors import ValidationFailure
from ..schemas.cards import TicketWaitClear
from ..schemas.loop_documents import ApprovalRequest
from ..schemas.loop_plans import BulkHumanConfirmation, HumanConfirmation
from ..schemas.loop_qa import ImplementationAcceptance
from ..schemas.poc_decisions import PocDecisionAnswerCreate
from .agent_tools_args import required_text, text_or_none
from .agent_tools_discussions import validated
from .agent_tools_listing import loop_id_of
from .agent_tools_read import ToolArguments, ToolResult
from .agent_tools_schema import AgentTool, ArgumentSchema, object_schema, string_argument
from .decision_requests import VIA_FASTTRACK
from .loop_documents_review import ROADMAP_SCOPE_KINDS

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from .auth import AuthService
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
FASTTRACK_SHOWN_RULE: Final = (
    "Every decision names what you showed the person, read before you asked them and passed "
    "unchanged: revisions for an approval (read_loop, documents), version for confirm_ticket "
    "and clear_wait (read_ticket) and for close_loop (read_loop, loop.version), card_versions "
    "for confirm_all_tickets (each Ticket's id with its version), decision_ids for a bulk "
    "approve_poc_decisions and for close_loop with accept_open_poc_decisions, unfinished_ids "
    "for close_loop with accept_unfinished (every open Ticket, those outside the plan too), and "
    "stop for clear_wait when the wait names a line of the stop list. Never read them again "
    "after the person answered: a 409 means something changed since, so show the person what "
    "holds now and ask again."
)
FASTTRACK_ACTION_RULE: Final = (
    "For approve_poc_decisions pass decision_id for one OK, or decision_ids for the ones the "
    "person saw; open records you do not name are left, and missing items are excluded unless "
    "include_missing is true. Get explicit consent for bulk actions. Use close_loop only for an "
    "approved close after verification (fasttrack_verified with a plan, no QA without a plan); "
    "a close is final. Closing leaves POC decisions alone unless accept_open_poc_decisions is "
    "true with decision_ids naming exactly the open ones, which still excludes missing items."
)


# A field of a service's payload that a tool argument of another name fills: a refusal names the
# argument the caller sent (``agent_tools_discussions.validated``).
_ARGUMENTS: Final[Mapping[str, str]] = {
    "feedback": "note",
    "poc_decision_ids": "decision_ids",
    "card_ids": "card_versions",
    "versions": "card_versions",
}


class FasttrackDeciding(Protocol):
    """What ``fasttrack_decide`` uses of the composition root."""

    @property
    def auth(self) -> AuthService: ...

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


def _shown_revisions(value: JsonValue) -> dict[str, str]:
    """``revisions``: the revision of each document the person was shown, by its kind. The review
    refuses a kind that is left out and a revision that is no longer the current one, so the
    approval is of the text the person read and never of one written after they said yes."""
    if not isinstance(value, dict) or not value:
        raise ValidationFailure(
            "revisions is required: the revision id of every document the person was shown, by "
            "its kind, as read_loop gives them under documents",
            details={"argument": "revisions"},
        )
    revisions: dict[str, str] = {}
    for kind, revision_id in value.items():
        if not isinstance(revision_id, str) or not revision_id:
            raise ValidationFailure(
                "revisions maps a document kind to its revision id",
                details={"argument": "revisions", "kind": kind},
            )
        revisions[kind] = revision_id
    return revisions


def _shown_version(args: ToolArguments, *, of: str) -> int:
    """``version``: the version of the Ticket or the Loop the person was shown. The server checks
    it (``409 version_conflict``), so a change made after the person looked refuses the call."""
    value = args.get("version")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValidationFailure(
            f"version is required: the version of the {of} the person was shown",
            details={"argument": "version"},
        )
    return value


def _shown_ids(args: ToolArguments, name: str, *, what: str) -> list[str]:
    """A required list of the ids the person was shown: the decision applies to these only."""
    ids = _string_list(args.get(name), name=name)
    if ids is None:
        raise ValidationFailure(
            f"{name} is required: the ids of the {what} the person was shown",
            details={"argument": name},
        )
    return ids


def _shown_tickets(value: JsonValue) -> dict[str, int]:
    """``card_versions``: each Ticket the person was shown, by its id, with the version shown.
    Only these are confirmed, and one whose version is another now refuses the call."""
    if not isinstance(value, dict) or not value:
        raise ValidationFailure(
            "card_versions is required: the version of each Ticket the person was shown, by "
            "its id, as list_tickets and read_ticket give them",
            details={"argument": "card_versions"},
        )
    shown: dict[str, int] = {}
    for card_id, version in value.items():
        if isinstance(version, float) and version.is_integer():
            version = int(version)
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValidationFailure(
                f"card_versions.{card_id} must be the Ticket's version, a whole number from 1",
                details={"argument": "card_versions"},
            )
        shown[card_id] = version
    return shown


@dataclass(frozen=True, slots=True)
class _Decision:
    """Which decision is taken, on which Loop, and the person it is taken as."""

    person: ActorContext
    board_id: str
    loop_id: str
    action: str


def _run_action(
    services: FasttrackDeciding, decision: _Decision, args: ToolArguments
) -> Mapping[str, object]:
    """Execute one validated Fasttrack decision as ``person`` through the canonical service.

    The server cannot see the conversation the person decided in, so every action carries what
    the person was shown (revisions, a version, the ids, the stop) and the service refuses the
    call when that is no longer what holds. Nothing the decision binds to is read here."""
    person, board_id, loop_id = decision.person, decision.board_id, decision.loop_id
    action = decision.action
    note = text_or_none(args.get("note")) or ""
    if action in ("approve_analysis", "approve_roadmap"):
        scope = "analysis" if action == "approve_analysis" else "roadmap"
        revisions = _shown_revisions(args.get("revisions"))
        # The Loop's version is a concurrency token here, not what the approval binds to: writing
        # a document does not change it. The revisions are the binding.
        docs_view = services.loop_document.documents(board_id, loop_id)
        payload = validated(
            ApprovalRequest,
            {
                "decision": "approved",
                "version": docs_view["loop_version"],
                "revisions": revisions,
                "feedback": note,
            },
            _ARGUMENTS,
        )
        return services.loop_document.review(person, board_id, loop_id, scope, payload)
    if action == "confirm_ticket":
        card_id = required_text(args, "card_id")
        return services.loop.confirm_human_ticket(
            person,
            board_id,
            loop_id,
            card_id,
            validated(
                HumanConfirmation,
                {"version": _shown_version(args, of="Ticket"), "note": note},
                _ARGUMENTS,
            ),
        )
    if action == "confirm_all_tickets":
        shown = _shown_tickets(args.get("card_versions"))
        bulk = validated(
            BulkHumanConfirmation,
            {"note": note, "card_ids": list(shown), "versions": shown},
            _ARGUMENTS,
        )
        return services.loop.confirm_all_ready_human_tickets(person, board_id, loop_id, bulk)
    if action == "clear_wait":
        card_id = required_text(args, "card_id")
        return services.ticket_work.clear_wait(
            person,
            board_id,
            loop_id,
            card_id,
            validated(
                TicketWaitClear,
                {
                    "version": _shown_version(args, of="Ticket"),
                    "stop": text_or_none(args.get("stop")),
                },
                _ARGUMENTS,
            ),
        )
    if action == "approve_poc_decisions":
        decision_id = text_or_none(args.get("decision_id"))
        if decision_id is not None:
            return services.poc_decisions.answer(
                person, board_id, loop_id, decision_id, PocDecisionAnswerCreate(answer="ok")
            )
        include_missing = _bool(args.get("include_missing"), name="include_missing")
        return services.poc_decisions.answer_all_open(
            person,
            board_id,
            loop_id,
            include_missing=include_missing,
            only=_shown_ids(args, "decision_ids", what="POC decisions"),
        )
    if action == "close_loop":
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
        acceptance = validated(
            ImplementationAcceptance,
            {
                "version": _shown_version(args, of="Loop"),
                "qa_status": "fasttrack_verified",
                "note": note,
                "accept_open_poc_decisions": accept_open_poc,
                "poc_decision_ids": (
                    _shown_ids(args, "decision_ids", what="POC decisions")
                    if accept_open_poc
                    else None
                ),
                "accept_unfinished": accept_unfinished,
                "unfinished_ids": unfinished_ids,
            },
            _ARGUMENTS,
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
    board_id = required_text(args, "board_id")
    action = required_text(args, "action")
    if action not in FASTTRACK_DECIDE_ACTIONS:
        raise ValidationFailure(
            f"Unknown action: {action}",
            details={"argument": "action", "allowed": list(FASTTRACK_DECIDE_ACTIONS)},
        )
    workflow_mode, _ = services.loop.board_policy(board_id)
    person = services.auth.fasttrack_decision_actor(actor, workflow_mode=workflow_mode)
    loop_id = loop_id_of(services, args)
    outcome = _run_action(services, _Decision(person, board_id, loop_id, action), args)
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
                + FASTTRACK_SHOWN_RULE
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
                    "revisions": {
                        "type": "object",
                        "properties": {kind: {"type": "string"} for kind in ROADMAP_SCOPE_KINDS},
                        "additionalProperties": False,
                        "description": (
                            "Required for approve_analysis and approve_roadmap: the revision id "
                            "of every document the person was shown, by its kind (info, "
                            "analysis_ai, analysis, and for a RoadMap also roadmap_ai and "
                            "roadmap), as read_loop gives them. A kind left out or a revision "
                            "that is no longer current refuses the approval"
                        ),
                    },
                    "version": {
                        "type": "number",
                        "minimum": 1,
                        "description": (
                            "Required for confirm_ticket and clear_wait (the Ticket's version "
                            "from read_ticket) and for close_loop (the Loop's version from "
                            "read_loop): the version the person was shown"
                        ),
                    },
                    "card_versions": {
                        "type": "object",
                        "additionalProperties": True,
                        "description": (
                            "Required for confirm_all_tickets: each Ticket the person saw and "
                            "confirms, as its id with the version shown (a whole number, from "
                            "list_tickets or read_ticket). Only these are confirmed; the others "
                            "are left and reported under not_named, and one that changed since "
                            "refuses the call with 409 tickets_changed"
                        ),
                    },
                    "stop": string_argument(
                        "For clear_wait, required when the wait names a line of the Loop's stop "
                        "list (read_ticket shows it): that line's text, as the person let it pass"
                    ),
                    "decision_id": string_argument(
                        "Single POC decision id for approve_poc_decisions; without it give "
                        "decision_ids"
                    ),
                    "decision_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "The ids of the open POC decisions the person saw. Required for "
                            "approve_poc_decisions without decision_id (only these are marked "
                            "OK) and for close_loop with accept_open_poc_decisions (they must be "
                            "exactly the open ones)"
                        ),
                    },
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
                            "missing records) as OK before closing; needs decision_ids; "
                            "defaults to false"
                        ),
                    },
                    "accept_unfinished": {
                        "type": "boolean",
                        "description": (
                            "With close_loop: close even when Tickets are still open, those "
                            "outside the plan included; requires unfinished_ids"
                        ),
                    },
                    "unfinished_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "With close_loop and accept_unfinished: exact ids of the open "
                            "Tickets the person explicitly accepted leaving unfinished, the "
                            "plan's and the ones outside it"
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
    "FASTTRACK_SHOWN_RULE",
    "PLANNING_RULE",
    "FasttrackDeciding",
    "fasttrack_decide",
    "fasttrack_tools",
]
