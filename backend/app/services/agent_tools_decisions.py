"""``ask_person``: a key asks its person for one decision, and later learns what they decided.

The decisions are the ones AGENTS.md rule 11a reserves for a person and that a coding session
waits for: approving the analysis or the RoadMap under review, clearing a Ticket's wait,
confirming a person's task, accepting the implementation and accepting or rejecting QA. The tool
only points at the decision and reports it; it never takes one. The person decides in Tralala,
signed in, on the page the decision's address opens (``decision_links``), exactly as without the
tool.

How the tool answers depends on what the client can be asked:

- the decision does not wait for a person: ``complete`` with ``status`` ``not_pending`` and why;
- it waits, the client declared the elicitation mode ``url`` (MCP 2026-07-28) and the installation
  has its public address (``Settings.public_url``): ``input_required``, with one request under
  ``decision`` (``elicitation/create`` in mode ``url``, an English message naming the Loop, the
  decision and the Ticket, and the absolute address of the decision, which carries only ids) and a
  sealed ``requestState`` (``RequestStateService``);
- it waits and the client cannot be asked so (no ``url`` mode, a client of 2025-06-18, or no public
  address, since a path is no URL for that mode): ``complete`` with ``status``
  ``waiting_for_person``, ``decision_link`` and the advice to call again later;
- it waits, the client declared the mode ``form``, the installation's setting ``editor_decisions``
  is on, the key holds the right ``loops:decide`` and the decision is one of the five the person
  may take in the editor (``agent_tools_decide.offers_form``): ``input_required`` with the form
  instead, whatever else the client declared. The person's answer is taken as their decision on
  the repeated call (``_take_in_form``): as the owner of the key, through the same service methods
  as REST, marked ``taken_through`` the key. QA and every other decision never get a form.

The client repeats the call with ``inputResponses`` and the state. The state is opened first, for
the same key and the same call, once; a state the service refuses ends the call there (the
transport answers JSON-RPC -32602 and nothing about the decision). Then:

- ``decline`` or ``cancel``: ``complete`` with ``status`` ``declined`` or ``cancelled``; the
  decision stays open in Tralala;
- for a question asked as a form, ``_form_retry`` (below);
- ``accept`` (in mode ``url`` it only means the person agreed to open the address), or no answer:
  when the person took the decision the question was about, ``complete`` with ``status``
  ``decided``, the ``outcome``, who decided and when (``DecisionOutcomeService``); while it still
  waits, ``input_required`` again with a new state (the old one is used up). When what the question
  was about has changed under it (another revision under review, another wait), the state is
  refused as ``wrong_call``, so the key asks again without it; when nothing waits any more,
  ``not_pending``.

Each key asks for itself: a person may hold any number of keys, and two keys asking about one
decision each get a state of their own; who decided is the person, whichever key asks.

The handler is public and typed on the attributes of the composition root it uses, so a unit test
runs it with the real services on the typed fakes. ``ask_person`` is the catalogue handler for a
caller that can be asked nothing; ``ask_person_with_input`` is the one the transport of MCP
2026-07-28 runs with the call's ``ToolInput``. The catalogue entry is built here too
(``decision_tools``) and placed by ``agent_tools.tool_catalog``.
"""

from __future__ import annotations

from typing import Final, assert_never

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import ApiError
from ..schemas.cards import TicketWaitClear
from ..schemas.loop_documents import ApprovalRequest
from ..schemas.loop_plans import HumanConfirmation
from ..schemas.loop_qa import ImplementationAcceptance
from .agent_tools_args import ToolArguments, ToolResult
from .agent_tools_ask_answers import (
    CALL_AGAIN,
    NOT_TAKEN,
    REQUEST_KEY,
    STILL_OPEN,
    about_decision,
    answer_action,
    ask_message,
    decided,
    not_pending,
    still_in_force,
)
from .agent_tools_ask_situation import (
    ASK_PERSON,
    AskRequest,
    AskSituation,
    DecisionAsking,
    NotPending,
    Pending,
    pending_call,
    read_request,
    read_situation,
)
from .agent_tools_decide import (
    FORM_RULE,
    NEVER_ANSWER,
    FormDecision,
    answered_content,
    form_decision,
    form_request,
    no_decision,
    offers_form,
    read_answer,
    revision_ids,
)
from .agent_tools_decision_links import tool_decision_link
from .agent_tools_schema import (
    NO_INPUT,
    AgentTool,
    ArgumentSchema,
    InputRequired,
    ToolInput,
    object_schema,
    string_argument,
)
from .decision_requests import VIA_FORM, VIA_LINK
from .request_state import OpenedState, RequestStateRefused

# The tool in one sentence: the MCP instructions give it in these words.
ASK_PERSON_RULE: Final = (
    "ask_person asks your person for such a decision and later says what they decided; the "
    "decision is always the person's, in Tralala or in their editor, never yours. " + FORM_RULE
)


def _link(services: DecisionAsking, request: AskRequest, situation: AskSituation) -> str:
    return tool_decision_link(
        request.decision,
        board_id=request.board_id,
        loop_id=situation.loop_id,
        card_id=situation.card_id,
        public_url=services.settings.public_url,
    )


def _ask(
    services: DecisionAsking,
    actor: ActorContext,
    request: AskRequest,
    situation: Pending,
    given: ToolInput,
) -> ToolResult | InputRequired:
    """The decision waits: ask in mode ``form`` when the person may decide in the editor, in mode
    ``url`` when the client can be asked so and the address is absolute, else answer with the
    address as text."""
    allowed = form_decision(request.decision)
    if allowed is not None and offers_form(
        services.settings,
        actor,
        request.decision,
        declared=given.form,
        without_plan=situation.without_plan,
    ):
        return _ask_in_form(services, actor, request, situation, allowed)
    link = _link(services, request, situation)
    message = ask_message(request.decision, situation.loop_key, situation.ticket_key)
    # The board records the question once while it is open (decision_requests), so the decision
    # that answers it names this key.
    services.decision_request.asked(
        actor,
        request.board_id,
        loop_id=situation.loop_id,
        decision=request.decision,
        card_id=situation.card_id,
        via=VIA_LINK,
    )
    if given.url and services.settings.public_url:
        state = services.request_state.seal(
            actor, pending_call(request, situation), situation.subject
        )
        return InputRequired(
            {
                REQUEST_KEY: {
                    "method": "elicitation/create",
                    "params": {"mode": "url", "message": message, "url": link},
                }
            },
            state,
        )
    return {
        "status": "waiting_for_person",
        **about_decision(request, situation),
        "decision_link": link,
        "message": message,
        "next_step": CALL_AGAIN,
    }


def _retry(
    services: DecisionAsking,
    actor: ActorContext,
    request: AskRequest,
    situation: AskSituation,
    opened: OpenedState,
    given: ToolInput,
) -> ToolResult | InputRequired:
    """The call repeated with a state that opened: the person's answer, then the decision."""
    action = answer_action(given.responses)
    if action in ("decline", "cancel"):
        return _withdrawn(services, actor, request, situation, action)
    if opened.subject.get("mode") == VIA_FORM:
        return _form_retry(services, actor, request, situation, opened, given)
    taken = services.decision_outcome.taken(
        request.board_id,
        loop_id=situation.loop_id,
        decision=request.decision,
        card_id=situation.card_id,
        subject=opened.subject,
        since=iso_utc(opened.issued_at),
    )
    if taken is not None:
        return decided(request, situation, taken)
    match situation:
        case Pending() if situation.subject == dict(opened.subject):
            return _ask(services, actor, request, situation, given)
        case Pending():
            # The question was about a revision or a wait that is no longer the one that waits.
            raise RequestStateRefused("wrong_call")
        case NotPending():
            return not_pending(request, situation)
        case _:
            assert_never(situation)


def _withdrawn(
    services: DecisionAsking,
    actor: ActorContext,
    request: AskRequest,
    situation: AskSituation,
    action: str,
) -> ToolResult:
    """The person declined or cancelled the question: no decision, and a later one does not
    answer it."""
    if action in ("decline", "cancel"):
        status = "declined" if action == "decline" else "cancelled"
        # The person turned the question down: a later decision does not answer it.
        services.decision_request.withdrawn(
            actor,
            request.board_id,
            loop_id=situation.loop_id,
            decision=request.decision,
            card_id=situation.card_id,
            reason=status,
        )
        return {
            "status": status,
            **about_decision(request, situation),
            "decision_link": _link(services, request, situation),
            "next_step": STILL_OPEN,
        }
    raise ValueError(f"not a withdrawal: {action}")  # pragma: no cover - callers check


def _ask_in_form(
    services: DecisionAsking,
    actor: ActorContext,
    request: AskRequest,
    situation: Pending,
    decision: FormDecision,
) -> InputRequired:
    """Ask the person in the editor: the form, and a state sealed with what the question is about
    and, for a Ticket or the implementation, the version it binds to."""
    services.decision_request.asked(
        actor,
        request.board_id,
        loop_id=situation.loop_id,
        decision=request.decision,
        card_id=situation.card_id,
        via=VIA_FORM,
    )
    subject: dict[str, JsonValue] = {**situation.subject, "mode": VIA_FORM}
    if decision in ("wait", "confirmation", "implementation"):
        subject["version"] = situation.version
    state = services.request_state.seal(actor, pending_call(request, situation), subject)
    stop = situation.subject.get("waiting_stop")
    question = form_request(
        decision,
        situation.loop_key,
        situation.ticket_key,
        situation.revision,
        stop=stop if isinstance(stop, str) else None,
    )
    return InputRequired({REQUEST_KEY: question}, state)


def _form_retry(
    services: DecisionAsking,
    actor: ActorContext,
    request: AskRequest,
    situation: AskSituation,
    opened: OpenedState,
    given: ToolInput,
) -> ToolResult | InputRequired:
    """The answer to a form. The setting, the right on the key and its owner are checked again
    first (``403 human_action_required`` otherwise); a decision someone already took is reported;
    a question about something no longer in force, or an answer that is not the form's, is asked
    again with what holds now; then the decision is taken as the owner."""
    person = services.auth.editor_decision_actor(actor)
    taken = services.decision_outcome.taken(
        request.board_id,
        loop_id=situation.loop_id,
        decision=request.decision,
        card_id=situation.card_id,
        subject=opened.subject,
        since=iso_utc(opened.issued_at),
    )
    if taken is not None:
        return decided(request, situation, taken)
    match situation:
        case NotPending():
            return not_pending(request, situation)
        case Pending():
            pass
        case _:
            assert_never(situation)
    decision = form_decision(request.decision)
    answer = (
        None
        if decision is None or answer_action(given.responses) != "accept"
        else read_answer(decision, answered_content(given.responses, REQUEST_KEY))
    )
    if decision is None or answer is None or not still_in_force(situation, opened):
        return _ask(services, actor, request, situation, given)
    chosen, feedback = answer
    if no_decision(decision, chosen):
        services.decision_request.withdrawn(
            actor,
            request.board_id,
            loop_id=situation.loop_id,
            decision=request.decision,
            card_id=situation.card_id,
            reason="kept",
        )
        return {
            "status": "not_decided",
            **about_decision(request, situation),
            "feedback": feedback,
            "decision_link": _link(services, request, situation),
            "next_step": STILL_OPEN,
        }
    try:
        _take_in_form(services, person, request, situation, opened, (chosen, feedback))
    except ApiError as refusal:
        if refusal.status_code != 409:
            raise
        # The service refuses the decision at this moment (a board agent is writing the brief
        # for people, another version came in): nothing is taken and the question stays open.
        return {
            "status": "not_taken",
            **about_decision(request, situation),
            "code": refusal.code,
            "why": refusal.message,
            "decision_link": _link(services, request, situation),
            "next_step": NOT_TAKEN,
        }
    found = services.decision_outcome.taken(
        request.board_id,
        loop_id=situation.loop_id,
        decision=request.decision,
        card_id=situation.card_id,
        subject=opened.subject,
        since=iso_utc(opened.issued_at),
    )
    if found is None:  # pragma: no cover - the decision was written above
        raise RuntimeError("the decision just taken is missing")
    granted = person.editor_decision
    return {
        **decided(request, situation, found),
        "taken_through": None if granted is None else granted.key_name,
    }


def _take_in_form(
    services: DecisionAsking,
    person: ActorContext,
    request: AskRequest,
    situation: Pending,
    opened: OpenedState,
    answer: tuple[bool, str],
) -> None:
    """Take the person's decision as the owner of the key, through the service method REST calls
    for it. Only these four methods, for the five decisions, are reached; each lets the owner's
    context through ``ActorContext.require_person_or_editor_decision`` and nothing else does."""
    chosen, feedback = answer
    board_id, loop_id, card_id = request.board_id, situation.loop_id, situation.card_id
    decision = request.decision
    if decision in ("analysis", "roadmap"):
        review = ApprovalRequest(
            decision="approved" if chosen else "changes_requested",
            version=situation.version,
            revisions=revision_ids(opened.subject),
            feedback=feedback,
        )
        services.loop_document.review(
            person, board_id, loop_id=loop_id, scope=decision, payload=review
        )
    elif decision == "wait" and card_id is not None:
        clear = TicketWaitClear(version=situation.version)
        services.ticket_work.clear_wait(
            person, board_id, loop_id=loop_id, card_id=card_id, payload=clear
        )
    elif decision == "confirmation" and card_id is not None:
        confirm = HumanConfirmation(version=situation.version, note=feedback)
        services.loop.confirm_human_ticket(
            person, board_id, loop_id=loop_id, card_id=card_id, payload=confirm
        )
    elif decision == "implementation":
        accept = ImplementationAcceptance(version=situation.version, note=feedback)
        services.loop_qa.accept_implementation(person, board_id, loop_id=loop_id, payload=accept)


def ask_person_with_input(
    services: DecisionAsking, actor: ActorContext, args: ToolArguments, given: ToolInput
) -> ToolResult | InputRequired:
    """Ask the person for one decision, or say what became of it; ``given`` is what the client
    brought (its modes, its answers and the state)."""
    actor.require("loops:read")
    actor.require("cards:read")
    request = read_request(args)
    situation = read_situation(services, request)
    if given.request_state is not None:
        opened = services.request_state.open(
            actor, pending_call(request, situation), given.request_state
        )
        return _retry(services, actor, request, situation, opened, given)
    match situation:
        case NotPending():
            return not_pending(request, situation)
        case Pending():
            return _ask(services, actor, request, situation, given)
        case _:
            assert_never(situation)


def ask_person(services: DecisionAsking, actor: ActorContext, args: ToolArguments) -> ToolResult:
    """``ask_person`` for a caller that can be asked nothing: the decision's address as text."""
    answer = ask_person_with_input(services, actor, args, NO_INPUT)
    if isinstance(answer, InputRequired):  # pragma: no cover - NO_INPUT declares no mode
        raise TypeError("a call that declares no elicitation mode is never asked")
    return answer


def decision_tools(board_id: ArgumentSchema) -> list[AgentTool]:
    """The catalogue entry of asking a person for a decision."""
    return [
        AgentTool(
            name=ASK_PERSON,
            description=(
                "Ask your person for a decision only a person takes, and later learn what they "
                "decided: the analysis or RoadMap under review, a Ticket's wait to clear, a "
                "person's task to confirm, the implementation to accept, or QA. The person "
                "takes it in Tralala, signed in. A client that declared the elicitation mode url "
                "gets the question as input_required with the decision's address; any other gets "
                "status waiting_for_person with decision_link. With the installation's setting "
                "editor_decisions on, the right loops:decide on your key and the mode form "
                "declared, the five decisions other than QA come as a form instead, for your "
                "person to answer in their editor. "
                + NEVER_ANSWER
                + " Call again (with the requestState and inputResponses when you were asked) to "
                "get status decided with the outcome, who decided and when."
            ),
            scopes=("loops:read", "cards:read"),
            input_schema=object_schema(
                {
                    "board_id": board_id,
                    "loop_id": string_argument("Loop identifier from read_board"),
                    "decision": string_argument(
                        "analysis, roadmap, wait, confirmation, implementation or qa"
                    ),
                    "card_id": string_argument(
                        "The Ticket, for wait and confirmation only: an identifier from "
                        "list_tickets or search_tickets"
                    ),
                },
                required=["board_id", "loop_id", "decision"],
            ),
            handler=ask_person,
            asks=ask_person_with_input,
        )
    ]


__all__ = [
    "ASK_PERSON_RULE",
    "ask_person",
    "ask_person_with_input",
    "decision_tools",
]
