"""A Ticket as ``read_ticket`` shows it: the parts of its answer built from what the services read,
and the tools a worker may call on it now (``allowed_actions``)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .agent_tools_args import ToolResult
from .agent_tools_decision_links import ticket_decision_link
from .attachments import attachment_summary

if TYPE_CHECKING:
    from .attachments import AttachmentEntry
    from .card_notes import CardNoteEntry
    from .cards import CardEntry
    from .plan_views import Readiness
    from .poc_decisions_entries import PocDecisionList


# read_ticket names a Ticket's newest files; list_attachments names them all.
TICKET_ATTACHMENTS = 50


def allowed_actions(
    card: CardEntry,
    *,
    execution_allowed: bool,
    loop_read_only: bool = False,
    others_unreported: bool = False,
) -> list[str]:
    """The tools a worker may call on a Ticket now. ``comment_ticket`` always, done or not, in a
    completed, archived or cancelled Loop too, as the service allows (only an archived board
    refuses it); nothing else in such a Loop; ``set_ticket_wait`` while it is open and waits for
    nothing (clearing a wait is a person's act); ``complete_ticket`` only while the Ticket is ready
    (no blocker, or only unconfirmed human-only Tickets behind it, and no wait), open and not a
    person's, and for a planned one only while the Loop executes. ``move_ticket`` is left out
    while the key has another Ticket it took and has not reported on (``others_unreported``),
    which ``409 report_required`` would refuse."""
    if card["archived_at"] or loop_read_only:
        return ["comment_ticket"]
    may_wait = not card["completed_at"] and card["waiting_for"] == "nothing"
    if card["human_action_required"] and not card["completed_at"]:
        return ["comment_ticket", "ask_agents", *(["set_ticket_wait"] if may_wait else [])]
    allowed = ["comment_ticket", "assign_ticket", "move_ticket", "ask_agents"]
    # A planned Ticket waits for its phase entry conditions, a manual one does not, and one held
    # up only by a person's confirmation may be worked; while the key owes a report on another
    # Ticket, 409 report_required would refuse the move.
    held = not card["ready"] and not card["awaiting_confirmation"]
    if (card["plan_item_id"] and held) or others_unreported:
        allowed.remove("move_ticket")
    if may_wait:
        allowed.append("set_ticket_wait")
    if card["state"] == "ready" and (execution_allowed or not card["plan_item_id"]):
        allowed.append("complete_ticket")
    return allowed


def ticket_wait(
    card: CardEntry, *, loop_read_only: bool, public_url: str | None
) -> ToolResult | None:
    """What the Ticket waits for as ``read_ticket`` shows it, None while it waits for nothing:
    the kind, the reason, who set it and when, ``decision_link``, where the person who answers
    clears it (``ticket_decision_link``), and ``stop``, the line of the stop list it is for, when
    the wait names one."""
    if card["waiting_for"] == "nothing":
        return None
    wait: ToolResult = {
        "waiting_for": card["waiting_for"],
        "reason": card["waiting_reason"],
        "set_by": card["waiting_set_by"],
        "set_at": card["waiting_set_at"],
        "decision_link": ticket_decision_link(
            card, "wait", loop_read_only=loop_read_only, public_url=public_url
        ),
    }
    if card["waiting_stop"] is not None:
        # The line of the Loop's stop list the wait is for; a wait that names none has no key.
        wait["stop"] = card["waiting_stop"]
    return wait


def ticket_returned(card: CardEntry) -> ToolResult | None:
    """Why a person sent the Ticket's work back from the review column, who and when, as
    ``read_ticket`` shows it; None for a Ticket that was never sent back or was completed since.
    A return is no wait: it changes neither the Ticket's state nor what a worker may do, and the
    reason is read before the work starts again."""
    returned = card["returned"]
    if returned is None:
        return None
    return {
        "reason": returned["reason"],
        "returned_by": returned["actor_name"],
        "returned_at": returned["created_at"],
    }


def ticket_poc_decisions(listing: PocDecisionList) -> ToolResult:
    """The POC decisions and reports of something missing taken on the Ticket, as ``read_ticket``
    names them: how many, how many still wait for a person's review, and their keys in review
    order; ``list_poc_decisions`` with the Ticket's id reads them."""
    items = listing["items"]
    return {
        "count": len(items),
        "open": sum(1 for item in items if item["status"] == "open"),
        "keys": [item["key"] for item in items],
    }


def ticket_attachments(entries: list[AttachmentEntry]) -> ToolResult:
    """A Ticket's files as ``read_ticket`` shows them: the newest ``TICKET_ATTACHMENTS`` of
    ``entries`` (newest first already) and how many there are; the rest is
    ``list_attachments``'."""
    return {
        "attachments": [attachment_summary(entry) for entry in entries[:TICKET_ATTACHMENTS]],
        "attachment_count": len(entries),
    }


def person_notes(entries: list[CardNoteEntry]) -> list[ToolResult]:
    """A person's notes on the Ticket as `read_ticket` shows them, oldest first: who wrote each,
    when, and the text. A person writes them and no token can; they are the person's words beside
    the plan, not part of it."""
    return [
        {"author": entry["author"], "written_at": entry["written_at"], "text": entry["text"]}
        for entry in entries
    ]


def ticket_plan(readiness: Readiness, card_id: str) -> ToolResult | None:
    """What the approved RoadMap says about a planned Ticket beyond its instructions: why it is
    there (its objective) and the Phase it belongs to. A Ticket outside the plan has none."""
    item = next((entry for entry in readiness["items"] if entry["card_id"] == card_id), None)
    if item is None:
        return None
    phase = next((entry for entry in readiness["phases"] if entry["id"] == item["phase_id"]), None)
    return {
        "objective": item["objective"],
        "phase": {"number": item["phase_number"], "name": phase["name"] if phase else None},
    }


def ticket_task(card: CardEntry, readiness: Readiness, column: str | None) -> ToolResult:
    """The Ticket's task as ``read_ticket`` shows it: what it is and why (``ticket_plan``), where
    it stands, who has it and what is expected of it."""
    return {
        "id": card["id"],
        "key": card["ticket_key"],
        "title": card["title"],
        "summary": card["summary"],
        "summary_source": card["summary_source"],
        "summary_stale": card["summary_stale"],
        "face": card["face"],
        "description": card["description"],
        "plan": ticket_plan(readiness, card["id"]),
        "column": column,
        "list_id": card["list_id"],
        "priority": card["priority"],
        "labels": [label["name"] for label in card["labels"]],
        "assignee": (
            {
                "id": card["assignee_actor_id"],
                "name": card["assignee_name"],
                "type": card["assignee_type"],
            }
            if card["assignee_actor_id"]
            else None
        ),
        "version": card["version"],
        "completed_at": card["completed_at"],
        "acceptance_criteria": card["acceptance_criteria"],
        "expected_evidence": card["expected_evidence"],
        "state": card["state"],
        "workplace": card["workplace"],
    }


def ticket_standing(
    card: CardEntry,
    poc_decisions: PocDecisionList,
    *,
    loop_read_only: bool,
    public_url: str | None,
) -> ToolResult:
    """What holds the Ticket up or waits for a person, as ``read_ticket`` shows it: its wait, a
    return, its blockers and confirmations, its POC decisions and a person's task."""
    return {
        "wait": ticket_wait(card, loop_read_only=loop_read_only, public_url=public_url),
        "returned": ticket_returned(card),
        "blockers": card["blockers"],
        "awaiting_confirmation": card["awaiting_confirmation"],
        "confirmations": card["confirmations"],
        "poc_decisions": ticket_poc_decisions(poc_decisions),
        "human_action_required": card["human_action_required"],
        # Where a person confirms a person's task.
        "decision_link": ticket_decision_link(
            card, "confirmation", loop_read_only=loop_read_only, public_url=public_url
        ),
        "needs_person": card["needs_person"],
        "human_instructions": card["human_instructions"],
    }


__all__ = [
    "TICKET_ATTACHMENTS",
    "allowed_actions",
    "person_notes",
    "ticket_attachments",
    "ticket_plan",
    "ticket_poc_decisions",
    "ticket_returned",
    "ticket_standing",
    "ticket_task",
    "ticket_wait",
]
