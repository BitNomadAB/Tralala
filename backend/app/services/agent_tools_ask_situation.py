"""What ``ask_person`` is asked and where that decision stands now: the call's arguments checked,
the decision's situation read from the Loop or the Ticket, and the call a sealed state is for."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from pydantic import JsonValue

from ..core.errors import ValidationFailure
from ..core.identifiers import canonical_board_id
from .agent_tools_args import ToolArguments, required_text, text_or_none
from .agent_tools_loop_next import next_decision, next_step, ticket_counts
from .decision_outcomes import ASKED_DECISIONS, TICKET_DECISIONS, AskedDecision
from .loop_documents_review import ANALYSIS_SCOPE_KINDS, ROADMAP_SCOPE_KINDS
from .request_state import PendingCall

if TYPE_CHECKING:  # the composition root imports the worker tools lazily, so keep the cycle out
    from ..core.config import Settings
    from .auth import AuthService
    from .cards import CardEntry, CardService
    from .decision_outcomes import DecisionOutcomeService
    from .decision_requests import DecisionRequestService
    from .loop_documents import LoopDocumentService
    from .loop_qa import LoopQaService
    from .loops import LoopEntry, LoopService
    from .request_state import RequestStateService
    from .ticket_work import TicketWorkService


ASK_PERSON: Final = "ask_person"


# What each decision is called in a sentence.
_NAMES: Final[dict[AskedDecision, str]] = {
    "analysis": "analysis",
    "roadmap": "RoadMap",
    "wait": "wait",
    "confirmation": "confirmation",
    "implementation": "implementation",
    "qa": "QA",
}


class DecisionAsking(Protocol):
    """What ``ask_person`` uses of the composition root."""

    @property
    def loop(self) -> LoopService: ...

    @property
    def card(self) -> CardService: ...

    @property
    def decision_outcome(self) -> DecisionOutcomeService: ...

    @property
    def decision_request(self) -> DecisionRequestService: ...

    @property
    def request_state(self) -> RequestStateService: ...

    @property
    def settings(self) -> Settings: ...

    @property
    def auth(self) -> AuthService: ...

    @property
    def loop_document(self) -> LoopDocumentService: ...

    @property
    def ticket_work(self) -> TicketWorkService: ...

    @property
    def loop_qa(self) -> LoopQaService: ...


@dataclass(frozen=True, slots=True)
class AskRequest:
    """The call's arguments, checked: the board's canonical id and the decision asked about."""

    board_id: str
    loop_id: str
    decision: AskedDecision
    card_id: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Pending:
    """The decision waits for a person: the Loop's and the Ticket's ids and keys, and what it is
    about (its ``subject``). ``version`` is the Ticket's version for a decision on a Ticket and the
    Loop's otherwise, ``revision`` the revision number of the document a review approves, and
    ``without_plan`` whether the Loop has no plan (accepting its implementation closes it)."""

    loop_id: str
    loop_key: str
    card_id: str | None
    ticket_key: str | None
    subject: dict[str, JsonValue]
    version: int
    revision: int | None
    without_plan: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class NotPending:
    """The decision does not wait for a person: the Loop's and the Ticket's ids and keys, and
    why not."""

    loop_id: str
    loop_key: str
    card_id: str | None
    ticket_key: str | None
    why: str


type AskSituation = Pending | NotPending
"""Where the decision stands now."""


def _decision(args: ToolArguments) -> AskedDecision:
    value = required_text(args, "decision")
    for decision in ASKED_DECISIONS:
        if value == decision:
            return decision
    raise ValidationFailure(
        "decision must be one of " + ", ".join(ASKED_DECISIONS),
        details={"argument": "decision", "allowed": list(ASKED_DECISIONS)},
    )


def read_request(args: ToolArguments) -> AskRequest:
    board_id = canonical_board_id(required_text(args, "board_id"))
    loop_id = required_text(args, "loop_id")
    decision = _decision(args)
    card_id = text_or_none(args.get("card_id"))
    if decision in TICKET_DECISIONS and card_id is None:
        raise ValidationFailure(
            f"A {decision} is taken on a Ticket: card_id is required",
            details={"argument": "card_id"},
        )
    if decision not in TICKET_DECISIONS and card_id is not None:
        raise ValidationFailure(
            f"The {_NAMES[decision]} is taken on the Loop: it takes no card_id",
            details={"argument": "card_id"},
        )
    return AskRequest(board_id, loop_id, decision, card_id)


def _read_only(entry: LoopEntry) -> str | None:
    """How a read-only Loop is closed (completed, cancelled or archived), else None."""
    if entry["completed_at"] is not None or entry["stage"] == "completed":
        return "completed"
    if entry["cancelled_at"] is not None or entry["stage"] == "cancelled":
        return "cancelled"
    if entry["archived_at"] is not None:
        return "archived"
    return None


def _revisions(entry: LoopEntry, kinds: tuple[str, ...]) -> dict[str, JsonValue]:
    """The current revision of every document a review of the scope binds to."""
    revisions: dict[str, JsonValue] = {}
    for kind in kinds:
        current = entry["documents"][kind]["current"]
        revisions[kind] = None if current is None else current["id"]
    return revisions


def _loop_situation(
    services: DecisionAsking, request: AskRequest, entry: LoopEntry
) -> AskSituation:
    """A decision taken on the Loop: pending while it is the Loop's next decision."""
    key = entry["key"]
    name = _NAMES[request.decision]
    readiness = services.loop.readiness(request.board_id, loop_id=entry["id"])
    counts = ticket_counts(readiness)
    if next_decision(entry, readiness, counts) != request.decision:
        sentence, _ = next_step(entry, readiness, counts)
        why = f"The {name} of {key} does not wait for a person now. {sentence}"
        return NotPending(loop_id=entry["id"], loop_key=key, card_id=None, ticket_key=None, why=why)
    subject: dict[str, JsonValue] = {}
    revision: int | None = None
    if request.decision == "analysis":
        subject = {"revisions": _revisions(entry, ANALYSIS_SCOPE_KINDS)}
        revision = _revision_number(entry, "analysis")
    elif request.decision == "roadmap":
        subject = {"revisions": _revisions(entry, ROADMAP_SCOPE_KINDS)}
        revision = _revision_number(entry, "roadmap")
    elif request.decision == "qa":
        subject = {"cycle_id": entry["active_qa_cycle_id"]}
    return Pending(
        loop_id=entry["id"],
        loop_key=key,
        card_id=None,
        ticket_key=None,
        subject=subject,
        version=entry["version"],
        revision=revision,
        without_plan=entry["without_plan"],
    )


def _revision_number(entry: LoopEntry, kind: str) -> int | None:
    """The revision number of the document a person reads and approves."""
    current = entry["documents"][kind]["current"]
    return None if current is None else current["revision_number"]


def _ticket_why(decision: AskedDecision, card: CardEntry, label: str) -> str | None:
    """Why a decision on the Ticket does not wait for a person, or None while it does."""
    if card["completed_at"] is not None:
        return f"{label} is completed: nothing on it waits for a person."
    if card["archived_at"] is not None:
        return f"{label} is archived: nothing on it waits for a person."
    if decision == "wait":
        return None if card["waiting_for"] != "nothing" else f"{label} waits for nothing."
    if card["human_confirmed_at"] is not None:
        return f"{label} is already confirmed."
    if card["human_action_required"]:
        return None
    return f"{label} is not a person's task."


def _ticket_situation(
    services: DecisionAsking, request: AskRequest, entry: LoopEntry, card_id: str
) -> AskSituation:
    """A decision taken on a Ticket: its wait while it waits, its confirmation while it is a
    person's task."""
    card = services.card.get(request.board_id, loop_id=entry["id"], card_id=card_id)
    ticket_key = card["ticket_key"]
    label = f"Ticket {ticket_key}" if ticket_key else "The Ticket"
    why = _ticket_why(request.decision, card, label)
    if why is not None:
        return NotPending(
            loop_id=entry["id"],
            loop_key=entry["key"],
            card_id=card["id"],
            ticket_key=ticket_key,
            why=why,
        )
    subject: dict[str, JsonValue] = {}
    if request.decision == "wait":
        subject = {"waiting_for": card["waiting_for"], "waiting_set_at": card["waiting_set_at"]}
        if card["waiting_stop"] is not None:
            # The line of the stop list the wait names: a wait moved to another stop since the
            # question was asked is another subject, so the answer does not land on it.
            subject["waiting_stop"] = card["waiting_stop"]
    return Pending(
        loop_id=entry["id"],
        loop_key=entry["key"],
        card_id=card["id"],
        ticket_key=ticket_key,
        subject=subject,
        version=card["version"],
        revision=None,
        without_plan=entry["without_plan"],
    )


def read_situation(services: DecisionAsking, request: AskRequest) -> AskSituation:
    entry = services.loop.get(request.board_id, loop_id=request.loop_id)
    closed = _read_only(entry)
    if closed is not None:
        why = (
            f"The Loop {entry['key']} is {closed} and read-only: nothing in it waits for a person."
        )
        return NotPending(
            loop_id=entry["id"],
            loop_key=entry["key"],
            card_id=request.card_id,
            ticket_key=None,
            why=why,
        )
    if request.card_id is None:
        return _loop_situation(services, request, entry)
    return _ticket_situation(services, request, entry, request.card_id)


def pending_call(request: AskRequest, situation: AskSituation) -> PendingCall:
    """The call a state belongs to, by the ids the services read: the same however the key wrote
    them."""
    return PendingCall(
        ASK_PERSON,
        {
            "board_id": request.board_id,
            "loop_id": situation.loop_id,
            "decision": request.decision,
            "card_id": situation.card_id,
        },
    )


__all__ = [
    "ASK_PERSON",
    "AskRequest",
    "AskSituation",
    "DecisionAsking",
    "NotPending",
    "Pending",
    "pending_call",
    "read_request",
    "read_situation",
]
