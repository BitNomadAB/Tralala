"""What ``ask_person`` answers: the message its person is shown, what every answer says about the
decision, the person's action on the request, and the advice that ends an answer."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from pydantic import JsonValue

from .agent_tools_args import ToolResult
from .agent_tools_ask_situation import AskRequest, AskSituation, NotPending, Pending
from .decision_outcomes import AskedDecision, DecisionTaken
from .request_state import OpenedState

# The key of the one input request the tool sends, and of the answer it reads back.
REQUEST_KEY: Final = "decision"


# The English message the client shows its person, by decision.
_MESSAGES: Final[dict[AskedDecision, str]] = {
    "analysis": "Open Tralala to approve the analysis of {loop} or ask for changes.",
    "roadmap": "Open Tralala to approve the RoadMap of {loop} or ask for changes.",
    "wait": "Open Tralala to answer and clear the wait on {ticket} in {loop}.",
    "confirmation": "Open Tralala to confirm that the person's task {ticket} in {loop} is done.",
    "implementation": "Open Tralala to accept the implementation of {loop}.",
    "qa": "Open Tralala to accept or reject the QA of {loop}.",
}


# What a subject sealed for a form holds besides what the question was about.
_FORM_MARKS: Final = ("mode", "version")


CALL_AGAIN: Final = (
    "A person takes this decision in Tralala at decision_link; call ask_person again later to "
    "learn what they decided."
)


NOT_TAKEN: Final = (
    "Your person's answer could not be taken now, for the reason in why; nothing was decided. "
    "Ask again with ask_person when that has passed, or your person decides at decision_link."
)


STILL_OPEN: Final = (
    "The decision is still open in Tralala at decision_link; ask again only when your person "
    "wants to take it."
)


def ask_message(decision: AskedDecision, loop_key: str, ticket_key: str | None) -> str:
    """The English sentence the client shows its person: the Loop, the decision, the Ticket."""
    return _MESSAGES[decision].format(loop=loop_key, ticket=ticket_key or "the Ticket")


def about_decision(request: AskRequest, situation: AskSituation) -> ToolResult:
    """What every answer says about the decision it is about."""
    return {
        "decision": request.decision,
        "loop_key": situation.loop_key,
        "ticket_key": situation.ticket_key,
    }


def not_pending(request: AskRequest, situation: NotPending) -> ToolResult:
    return {"status": "not_pending", **about_decision(request, situation), "why": situation.why}


def decided(request: AskRequest, situation: AskSituation, taken: DecisionTaken) -> ToolResult:
    return {
        "status": "decided",
        **about_decision(request, situation),
        "outcome": taken["outcome"],
        "decided_by": taken["decided_by"],
        "decided_by_id": taken["decided_by_id"],
        "decided_at": taken["decided_at"],
    }


def answer_action(responses: Mapping[str, Mapping[str, JsonValue]]) -> str | None:
    """The person's action on the request, when the client answered it."""
    answer = responses.get(REQUEST_KEY)
    action = None if answer is None else answer.get("action")
    return action if isinstance(action, str) else None


def still_in_force(situation: Pending, opened: OpenedState) -> bool:
    """Whether what the form asked about is what waits now: the same revisions or wait, and the
    same version of the Ticket or the Loop when the question bound one."""
    about = {key: value for key, value in opened.subject.items() if key not in _FORM_MARKS}
    if situation.subject != about:
        return False
    version = opened.subject.get("version")
    return version is None or version == situation.version


__all__ = [
    "CALL_AGAIN",
    "NOT_TAKEN",
    "REQUEST_KEY",
    "STILL_OPEN",
    "about_decision",
    "answer_action",
    "ask_message",
    "decided",
    "not_pending",
    "still_in_force",
]
