"""What has to happen next in a Loop and who does it, read from what the Loop records: the step,
the decision a person takes next, and whether that decision closes the Loop at once."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from ..schemas.loops import DOCUMENT_KINDS
from .agent_tools_decision_links import tool_decision_link
from .loops_rules import verified_close_allowed

if TYPE_CHECKING:
    from .decision_links import Decision
    from .loops import LoopEntry
    from .loops_stage import DocumentState
    from .plan_views import SummaryReadiness
    from .poc_decision_rules import PocCounts

type WaitingOn = Literal["person", "agent", "anyone", "nobody"]
type PersonAction = Literal[
    "approve_analysis",
    "approve_roadmap",
    "clear_wait",
    "confirm_ticket",
    "accept_work",
    "close_loop",
    "review_qa",
]
"""The decision a person takes next in a Loop (``person_action``), named for the web, which words
it; the dashboard's "Waits for you" lists the Loops that have one."""

FINISHED_STAGES: Final = ("completed", "cancelled")
ALL_DONE: Final = "Every Ticket is done: a person accepts the implementation."
"""``next`` once nothing in a Loop with a plan is left to do: the implementation is a person's to
accept, which sends the Loop to QA."""
ALL_DONE_WITHOUT_PLAN: Final = (
    "Every Ticket is done: a person closes the Loop with one decision; no QA."
)
"""``next`` once every Ticket of a Loop without a plan is done: the same acceptance, which closes
such a Loop."""
# The stages whose person's step is a review in the Plan tab, and QA's in the dialog. In planning a
# person's step is the review of a RoadMap handed in (next_step).
_STAGE_DECISIONS: Final[dict[str, Decision]] = {
    "analysis_review": "analysis",
    "planning": "roadmap",
    "roadmap_review": "roadmap",
    "awaiting_qa": "qa",
}
_DECISION_ACTIONS: Final[dict[Decision, PersonAction]] = {
    "analysis": "approve_analysis",
    "roadmap": "approve_roadmap",
    "qa": "review_qa",
}
_DELIVERY: Final = ("ready", "in_progress")


@dataclass(frozen=True, slots=True)
class TicketCounts:
    """A Loop's Tickets by state (``ticket_state``): open ones are ready, need input or are
    blocked, and in a closed Loop what was never done is not done; ``needs_person`` counts what
    waits for a person now (needs input, or ready and a person's task). ``awaiting_confirmation``
    counts the completed Tickets that are done, awaiting a person's confirmation of a human-only
    Ticket before them; they count in ``completed`` too."""

    total: int = 0
    completed: int = 0
    ready: int = 0
    needs_input: int = 0
    blocked: int = 0
    not_done: int = 0
    needs_person: int = 0
    awaiting_confirmation: int = 0


def ticket_counts(readiness: SummaryReadiness) -> TicketCounts:
    """The planned Tickets by state, plus the ones added by hand (outside the plan, or every
    Ticket of a Loop without one; archived ones left out), which only their own wait can hold
    up. An open Ticket held up only by a person's confirmation is ready (``ticket_state``)."""
    items = readiness["items"]
    unplanned = [ticket for ticket in readiness["unplanned"] if ticket["archived_at"] is None]
    states = [item["state"] for item in items] + [ticket["state"] for ticket in unplanned]
    person_tasks = sum(
        1 for item in items if item["state"] == "ready" and item["human_action_required"]
    )
    needs_input = states.count("needs_input")
    return TicketCounts(
        total=len(states),
        completed=states.count(None),
        ready=states.count("ready"),
        needs_input=needs_input,
        blocked=states.count("blocked"),
        not_done=states.count("not_done"),
        needs_person=needs_input + person_tasks,
        awaiting_confirmation=sum(
            1 for item in items if item["completed_at"] and item["awaiting_confirmation"]
        ),
    )


def _tickets(count: int, one: str, many: str) -> str:
    """``1 Ticket is ready`` or ``3 Tickets are ready``: the count and the verb that agrees."""
    return f"1 Ticket {one}" if count == 1 else f"{count} Tickets {many}"


def review_step(name: str, states: list[str]) -> tuple[str, WaitingOn]:
    """A document waiting for its review: asked to change, out of date, or ready for a person.
    ``next_step`` answers it for an analysis or a RoadMap under review, and ``write_analysis`` and
    ``write_roadmap`` read it to say whether what they handed in waits for a person."""
    if "changes_requested" in states:
        return f"A person asked for changes to the {name}: hand in a new one.", "agent"
    if "stale" in states:
        return f"The {name} is out of date with its inputs: hand in a new one.", "agent"
    if all(state == "empty" for state in states):
        return f"The {name} is not written yet.", "agent"
    return f"A person reviews the {name} and approves it or asks for changes.", "person"


def _written(document: DocumentState) -> bool:
    """Whether a document has a revision with text: not empty, and not the empty draft a reset of
    its scope leaves (``loop_documents_review.reset_scope``), which is nothing to review."""
    current = document["current"]
    return current is not None and bool(current["content"].strip())


def next_step(
    entry: LoopEntry, readiness: SummaryReadiness, counts: TicketCounts
) -> tuple[str, WaitingOn]:
    """What has to happen next in a Loop, in one sentence, and who does it.

    A Loop whose analysis is approved stays in ``planning`` once a RoadMap is handed in
    (``compute_stage``): until a RoadMap has text it is asked for, and then it is reviewed as in
    ``roadmap_review``, by a person unless it was sent back or is out of date."""
    stage = entry["stage"]
    states = {kind: entry["documents"][kind]["state"] for kind in DOCUMENT_KINDS}
    if stage in FINISHED_STAGES:
        return f"Nothing: the Loop is {stage} and read-only.", "nobody"
    if stage == "draft":
        # A draft takes either path: a plan, or its first Ticket starts it without one.
        if states["info"] == "empty":
            return (
                "Write the Loop's Info for the planned path, or add a Ticket (create_ticket) for "
                "a small change without a plan.",
                "person",
            )
        return (
            "Ask for the analysis (run_analysis) or hand one in, written to a board agent's "
            "instructions (read_instructions, then write_analysis); or add a Ticket "
            "(create_ticket) for a small change without a plan.",
            "agent",
        )
    if stage == "analysis_review":
        if not any(_written(entry["documents"][kind]) for kind in ("analysis_ai", "analysis")):
            # The empty draft a reset leaves keeps the Loop in this stage with nothing to review.
            return (
                "The analysis has no text: ask for one (run_analysis) or hand one in, written to "
                "a board agent's instructions (read_instructions, then write_analysis).",
                "agent",
            )
        return review_step("analysis", [states["analysis_ai"], states["analysis"]])
    roadmap = [states["roadmap_ai"], states["roadmap"]]
    if stage == "planning":
        if not any(_written(entry["documents"][kind]) for kind in ("roadmap_ai", "roadmap")):
            return (
                "Ask for the RoadMap (run_roadmap) or hand one in, written to a board agent's "
                "instructions (read_instructions, then write_roadmap).",
                "agent",
            )
        return review_step("RoadMap", roadmap)
    if stage == "roadmap_review":
        return review_step("RoadMap", roadmap)
    if stage == "replanning":
        return "The Info changed after planning: the RoadMap is planned again.", "agent"
    if stage == "awaiting_qa":
        return "A person accepts or rejects the result in QA.", "person"
    blocked = readiness["blocked_reason"]
    if blocked is not None:
        return blocked["message"], "person"
    # Delivery: a person owns every Ticket, so no sentence here names an agent as the one who
    # does it; a ready Ticket is anyone's to take, in a coding session or not.
    if counts.needs_input:
        waiting = _tickets(counts.needs_input, "waits", "wait")
        return f"{waiting} for a person's decision, information or access.", "person"
    person_tasks = counts.needs_person - counts.needs_input
    if counts.ready > person_tasks:
        return _tickets(counts.ready - person_tasks, "is", "are") + " ready to start.", "anyone"
    if person_tasks:
        ready = _tickets(person_tasks, "is ready and needs", "are ready and need")
        if counts.awaiting_confirmation:
            # Work done after a person's task waits for that task's confirmation, not for an agent.
            done = _tickets(
                counts.awaiting_confirmation, "is done and awaits", "are done and await"
            )
            return f"{ready} a person. {done} that confirmation.", "person"
        return f"{ready} a person.", "person"
    if counts.blocked:
        blocked = _tickets(counts.blocked, "waits", "wait")
        return f"{blocked} for earlier work or a third party.", "anyone"
    if entry["without_plan"]:
        # Accepting the work of a Loop without a plan closes it: there is no QA to follow.
        return ALL_DONE_WITHOUT_PLAN, "person"
    return ALL_DONE, "person"


def next_decision(
    entry: LoopEntry, readiness: SummaryReadiness, counts: TicketCounts
) -> Decision | None:
    """The decision ``next_step`` waits on a person for, read from its answer so the two never
    disagree: the analysis or the RoadMap a person reviews (a RoadMap handed in while the Loop is
    in ``planning`` too), the result a person accepts or rejects in QA, and the implementation a
    person accepts once every Ticket is done (``ALL_DONE``, or ``ALL_DONE_WITHOUT_PLAN`` where that
    acceptance closes the Loop). None when the next step is anyone's, an agent's or nobody's, and
    when the person's step is not one decision of the Loop: writing the Info, answering a Ticket's
    wait or doing a person's task."""
    sentence, waiting_on = next_step(entry, readiness, counts)
    if waiting_on != "person":
        return None
    decision = _STAGE_DECISIONS.get(entry["stage"])
    if decision is not None:
        return decision
    return "implementation" if sentence in (ALL_DONE, ALL_DONE_WITHOUT_PLAN) else None


def person_action(
    entry: LoopEntry, readiness: SummaryReadiness, counts: TicketCounts
) -> PersonAction | None:
    """The decision a person takes next in the Loop, read from ``next_step`` and
    ``next_decision`` so the three never disagree: approving the analysis or the RoadMap, the
    result in QA, accepting the implementation (closing the Loop when it runs without a plan), and
    in delivery answering a Ticket's wait or confirming a person's task. None when the next step is
    no person's, and when the person's step is no decision: writing the Info, or a Loop whose
    stage holds delivery back."""
    _, waiting_on = next_step(entry, readiness, counts)
    if waiting_on != "person":
        return None
    decision = next_decision(entry, readiness, counts)
    if decision == "implementation":
        return "close_loop" if entry["without_plan"] else "accept_work"
    if decision is not None:
        return _DECISION_ACTIONS.get(decision)
    if entry["stage"] not in _DELIVERY or readiness["blocked_reason"] is not None:
        return None
    if counts.needs_input:
        return "clear_wait"
    return "confirm_ticket" if counts.needs_person > counts.needs_input else None


def can_quick_close(
    entry: LoopEntry,
    readiness: SummaryReadiness,
    counts: TicketCounts,
    *,
    workflow_mode: str,
    board_active: bool,
) -> bool:
    """Whether the person's next decision closes the Loop at once, with no QA cycle, as the server
    accepts it (``LoopQaService.accept_implementation``): every Ticket is done and the board takes
    decisions (``active``); a Loop without a plan closes in that one decision on any board, and a
    Loop with a plan only where a verified close is allowed (``verified_close_allowed``)."""
    if not board_active:
        return False
    action = person_action(entry, readiness, counts)
    if action == "close_loop":
        return True
    return action == "accept_work" and verified_close_allowed(workflow_mode)


def review_calls(poc: PocCounts, *, workflow_mode: str) -> bool:
    """Whether a Loop's POC decisions and what is missing from a person call a person to its
    Decisions tab: a decision due for review, or something missing. On a Fasttrack board the
    decisions stay quiet, and only something missing calls."""
    if workflow_mode == "fasttrack":
        return poc["missing_open"] > 0
    return poc["due"] > 0 or poc["missing_open"] > 0


def loop_decision_link(
    entry: LoopEntry, readiness: SummaryReadiness, *, public_url: str | None
) -> str | None:
    """The address where a person takes the Loop's next decision (``next_decision``), or None.
    ``loop_summaries`` and ``read_loop`` both answer it, so they never point at different places.
    The Loop's id is its row's; ``public_url`` is ``Services.settings.public_url``."""
    decision = next_decision(entry, readiness, ticket_counts(readiness))
    if decision is None:
        return None
    return tool_decision_link(
        decision, board_id=entry["board_id"], loop_id=entry["id"], public_url=public_url
    )


__all__ = [
    "ALL_DONE",
    "ALL_DONE_WITHOUT_PLAN",
    "FINISHED_STAGES",
    "PersonAction",
    "TicketCounts",
    "WaitingOn",
    "can_quick_close",
    "loop_decision_link",
    "next_decision",
    "next_step",
    "person_action",
    "review_calls",
    "review_step",
    "ticket_counts",
]
