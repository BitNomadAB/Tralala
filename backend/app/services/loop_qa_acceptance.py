"""Accepting a Loop's implementation inside its writer: settling the open Tickets and POC
decisions, recording the decision, and handing the Loop to its QA or closing it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..core.context import ActorContext
from ..core.errors import Conflict, ValidationFailure
from ..db.generated.board import LoopsRow
from ..repositories.board import BoardRepositories
from ..repositories.poc_decisions import PocDecisionAnswer
from ..schemas.loop_qa import ImplementationAcceptance
from .cards_writes import complete_at_acceptance
from .decision_requests import AskedThrough, with_asked_through
from .loop_history import LoopHistoryService
from .loop_qa_cycles import (
    DecisionRecord,
    Entry,
    QaStamps,
    active_cycle,
    ensure_qa_cycle,
    finish_qa_task,
    log_loop_activity,
    record_decision,
)
from .loops import refresh_stage
from .plan_views import OpenDeliveryTicket, UnplannedTicket, open_delivery, unplanned_tickets
from .poc_decisions_answering import named_open, through_channel, through_key_name

UNFINISHED_CHANGED = "unfinished_changed"


def check_unfinished_seen(
    unfinished: list[OpenDeliveryTicket], payload: ImplementationAcceptance
) -> list[OpenDeliveryTicket]:
    """What the person says of the Tickets not completed applies to the ones they saw: the ones
    they call done (``completed_tickets``) and, with ``accept_unfinished``, the ones they leave
    (``unfinished_ids``) must together be exactly the Tickets not completed now, as an approval is
    bound to the revisions it read. Another set (one completed, reopened or added since, or one
    left out) is ``409 unfinished_changed`` with the current list under ``details.open``, so the
    person decides on that one. Returns the Tickets called done, in the Loop's order."""
    done = set(payload.completed_tickets)
    if not payload.accept_unfinished and not done:
        return []
    left = set(payload.unfinished_ids or ()) if payload.accept_unfinished else set[str]()
    if done | left != {ticket["id"] for ticket in unfinished}:
        raise Conflict(
            "The Tickets that are not done have changed since you saw them",
            code=UNFINISHED_CHANGED,
            details={"open": unfinished},
        )
    return [ticket for ticket in unfinished if ticket["id"] in done]


def outside_plan_seen(
    still_open: list[OpenDeliveryTicket],
    outside: list[UnplannedTicket],
    payload: ImplementationAcceptance,
) -> ImplementationAcceptance:
    """A close through a Fasttrack key leaves the open Tickets outside the plan not done for
    good, and adding one does not change the Loop's version, so the close names them among the
    Tickets it leaves (``accept_unfinished`` with ``unfinished_ids``). One that is not named, added
    since the person looked, is ``409 unfinished_changed`` with every open Ticket under
    ``details.open``. Returns the acceptance without them, for the plan's own check
    (``check_unfinished_seen``), which knows the plan's Tickets only."""
    ids = {ticket["id"] for ticket in outside}
    named = set(payload.unfinished_ids or ()) if payload.accept_unfinished else set[str]()
    if not ids <= named:
        left_out: list[OpenDeliveryTicket] = [
            {
                "id": ticket["id"],
                "ticket_key": ticket["key"],
                "title": ticket["title"],
                "completed_at": ticket["completed_at"],
                "archived_at": ticket["archived_at"],
            }
            for ticket in outside
        ]
        raise Conflict(
            "The Tickets that are not done have changed since you saw them",
            code=UNFINISHED_CHANGED,
            details={"open": [*still_open, *left_out]},
        )
    return payload.model_copy(
        update={
            "unfinished_ids": [item for item in payload.unfinished_ids or () if item not in ids]
        }
    )


def _keys(tickets: list[OpenDeliveryTicket]) -> list[str]:
    return [ticket["ticket_key"] or ticket["id"] for ticket in tickets]


@dataclass(frozen=True, slots=True)
class Accepting:
    """One acceptance inside its writer: the board and its workflow mode, the Loop, who accepts
    it, what they said, the open questions it answers, and the clock and id source it writes
    with."""

    board_id: str
    workflow_mode: str
    loop: LoopsRow
    actor: ActorContext
    payload: ImplementationAcceptance
    through: list[AskedThrough]
    stamps: QaStamps


@dataclass(frozen=True, slots=True)
class Settled:
    """What the acceptance of a Loop with a plan settled before its decision was recorded."""

    unplanned_open: list[UnplannedTicket]  # the open Tickets outside the plan, which never block
    done: list[OpenDeliveryTicket]  # the delivery Tickets the decision completed
    unfinished: list[OpenDeliveryTicket]  # the delivery Tickets it left
    left_outside: list[str]  # the Tickets outside the plan a close through a Fasttrack key left
    accepted_poc_keys: list[str]  # the POC decisions it marked OK


def with_settled(entry: Entry, settled: Settled, payload: ImplementationAcceptance) -> Entry:
    """The answer, naming what the acceptance settled."""
    entry["unplanned_open"] = settled.unplanned_open
    entry["completed"] = settled.done
    entry["unfinished"] = settled.unfinished
    if payload.accept_open_poc_decisions:
        entry["accepted_poc_decisions"] = settled.accepted_poc_keys
    return entry


def _settle_open(
    repos: BoardRepositories,
    accepting: Accepting,
    payload: ImplementationAcceptance,
    *,
    refusal: str,
) -> tuple[list[OpenDeliveryTicket], list[OpenDeliveryTicket]]:
    """The Tickets not completed, settled as the person said, inside the caller's writer:
    the ones called done are completed (``complete_at_acceptance``) and the rest are left.
    Anything not accounted for refuses before a Ticket is written (``409 unfinished_changed``
    or ``409 ticket_blocked``). Returns the ones completed and the ones left."""
    still_open = open_delivery(repos, accepting.loop)
    done = check_unfinished_seen(still_open, payload)
    unfinished = [ticket for ticket in still_open if ticket not in done]
    if unfinished and not payload.accept_unfinished:
        raise Conflict(refusal, code="ticket_blocked", details={"open": unfinished})
    stamps = accepting.stamps
    for ticket in done:
        card = repos.cards.get(ticket["id"])
        if card is not None:
            complete_at_acceptance(
                repos, accepting.actor, card, new_id=stamps.new_id, now=stamps.clock
            )
    return done, unfinished


def _name_settled(
    repos: BoardRepositories,
    accepting: Accepting,
    done: list[OpenDeliveryTicket],
    unfinished: list[OpenDeliveryTicket],
) -> None:
    """The Loop's activity names the Tickets the decision completed and the ones it left."""
    actor, loop_id, stamps = accepting.actor, accepting.loop.id, accepting.stamps
    if done:
        log_loop_activity(
            repos,
            actor,
            "loop.accepted_as_done",
            loop_id,
            {"tickets": _keys(done)},
            stamps.now(),
            new_id=stamps.new_id,
        )
    if unfinished:
        log_loop_activity(
            repos,
            actor,
            "loop.accepted_unfinished",
            loop_id,
            {"tickets": _keys(unfinished)},
            stamps.now(),
            new_id=stamps.new_id,
        )


def settle_with_plan(repos: BoardRepositories, accepting: Accepting) -> Settled:
    """The open Tickets of a Loop with a plan, settled as the acceptance says, and the POC
    decisions it marks OK, inside the caller's writer."""
    loop, actor, payload = accepting.loop, accepting.actor, accepting.payload
    # Work outside the plan never blocks; the answer names what is still open of it.
    unplanned_open = [
        ticket
        for ticket in unplanned_tickets(repos, loop)
        if ticket["completed_at"] is None and ticket["archived_at"] is None
    ]
    settling = payload
    left_outside: list[str] = []
    if actor.through_fasttrack_key and unplanned_open:
        # Through a Fasttrack key this acceptance is a close (``check_key_channel``), which
        # leaves those Tickets not done for good: it names them.
        settling = outside_plan_seen(open_delivery(repos, loop), unplanned_open, payload)
        left_outside = [ticket["key"] or ticket["id"] for ticket in unplanned_open]
    done, unfinished = _settle_open(
        repos, accepting, settling, refusal="Delivery Tickets are still open"
    )
    accepted_poc_keys = (
        _accept_open_poc_decisions(repos, accepting, accepting.stamps.now())
        if payload.accept_open_poc_decisions
        else []
    )
    return Settled(unplanned_open, done, unfinished, left_outside, accepted_poc_keys)


def record_implementation(
    repos: BoardRepositories, accepting: Accepting, settled: Settled
) -> str:
    """The implementation decision, recorded inside the caller's writer; its id."""
    payload = accepting.payload
    extra: dict[str, object] = {
        "qa_status": payload.qa_status,
        "attestation": payload.attestation,
    }
    # The decision names what it completed and what it left unfinished, so the history
    # snapshot holds both.
    if settled.done:
        extra["completed"] = _keys(settled.done)
    if settled.unfinished:
        extra["unfinished"] = _keys(settled.unfinished)
    if settled.left_outside:
        # The Tickets outside the plan the close named and left: the record holds them
        # beside the plan's own, so the history says what the person let go.
        extra["unfinished_outside_plan"] = settled.left_outside
    if settled.accepted_poc_keys:
        extra["accepted_poc_decisions"] = settled.accepted_poc_keys
    extra = with_asked_through(extra, accepting.through, accepting.actor)
    approval_id = record_decision(
        repos,
        accepting.loop,
        accepting.actor,
        DecisionRecord("implementation", "approved", payload.note, extra),
        accepting.stamps,
    )
    _name_settled(repos, accepting, settled.done, settled.unfinished)
    return approval_id


def close_with_plan(
    repos: BoardRepositories,
    history: LoopHistoryService,
    accepting: Accepting,
    settled: Settled,
    approval_id: str,
) -> Entry:
    """An acceptance that also decides the Loop's QA (``passed`` with an external
    attestation, or ``fasttrack_verified``) closes the Loop inside the caller's writer: the QA
    decision is recorded, an open cycle is replaced and the history is finalized."""
    loop, actor, payload, stamps = (
        accepting.loop,
        accepting.actor,
        accepting.payload,
        accepting.stamps,
    )
    if payload.qa_status == "passed":
        _validate_attestation(payload.attestation)
        qa_extra: dict[str, object] = {
            "attestation": payload.attestation,
            "external": True,
        }
        history_qa_status = "accepted"
    else:
        qa_extra = with_asked_through(
            {
                "attestation": payload.attestation,
                "fasttrack_verified": True,
            },
            (),
            actor,
        )
        history_qa_status = "fasttrack_verified"
    qa_approval_id = record_decision(
        repos, loop, actor, DecisionRecord("qa", "approved", payload.note, qa_extra), stamps
    )
    repos.loops.accept_delivery(
        loop.id,
        implementation_approval_id=approval_id,
        qa_approval_id=qa_approval_id,
        now=stamps.now(),
    )
    # External verification replaces an open cycle without inventing scenario results.
    pending = active_cycle(repos.qa.cycles(loop.id))
    if pending is not None:
        now = stamps.now()
        repos.qa.supersede_open(loop.id, now=now)
        finish_qa_task(repos, pending, now)
    finalized = history.finalize(
        repos,
        loop.id,
        board_id=accepting.board_id,
        actor=actor,
        qa_approval_id=qa_approval_id,
        attestation=payload.attestation,
        qa_status=history_qa_status,
        workflow_mode=accepting.workflow_mode,
    )
    return with_settled(finalized, settled, payload)


def hand_to_qa(repos: BoardRepositories, accepting: Accepting, approval_id: str) -> None:
    """The plain acceptance hands the Loop to its QA, inside the caller's writer: the one
    active cycle, the Loop's stage and the activity that names the cycle."""
    loop, actor, stamps = accepting.loop, accepting.actor, accepting.stamps
    cycle = ensure_qa_cycle(repos, loop, actor, new_id=stamps.new_id, timestamp=stamps.clock)
    now = stamps.now()
    repos.loops.start_qa(
        loop.id, implementation_approval_id=approval_id, cycle_id=cycle.id, now=now
    )
    log_loop_activity(
        repos,
        actor,
        "loop.implementation_accepted",
        loop.id,
        with_asked_through(
            {"qa_status": accepting.payload.qa_status, "cycle": cycle.cycle_number},
            accepting.through,
            actor,
        ),
        now,
        new_id=stamps.new_id,
    )
    refresh_stage(repos, loop.id, now=now)


def _accept_open_poc_decisions(
    repos: BoardRepositories, accepting: Accepting, now: str
) -> list[str]:
    """Mark every open POC decision (``kind == "decision"``) on the Loop as ``ok`` inside
    the caller's writer transaction. Missing-from-person records (``kind == "missing"``) stay
    open so items that require human input are never dismissed silently.

    A close leaves what it does not answer unanswerable, so the decisions named
    (``poc_decision_ids``) must be exactly the open ones (``409 poc_decisions_changed``
    otherwise); a decision through a Fasttrack key must name them."""
    loop_id, actor, payload = accepting.loop.id, accepting.actor, accepting.payload
    open_decisions = [
        row
        for row in repos.poc_decisions.for_loop(loop_id)
        if row.status == "open" and row.kind == "decision"
    ]
    if payload.poc_decision_ids is not None:
        named_open(open_decisions, payload.poc_decision_ids, exactly=True)
    elif actor.through_fasttrack_key:
        raise ValidationFailure(
            "A decision through a Fasttrack key names the POC decisions the person saw",
            details={"field": "poc_decision_ids"},
        )
    if not open_decisions:
        return []
    answer = PocDecisionAnswer(
        status="ok",
        feedback="",
        feedback_card_id=None,
        answered_by_actor_id=actor.actor_id,
        answered_by_name=actor.actor_name or actor.actor_id,
        answered_at=now,
        answered_through_channel=through_channel(actor),
        answered_through_key_name=through_key_name(actor),
    )
    keys: list[str] = []
    for row in open_decisions:
        repos.poc_decisions.answer(row.id, answer)
        keys.append(row.key)
    log_loop_activity(
        repos,
        actor,
        "loop.poc_decisions_bulk_answered",
        loop_id,
        with_asked_through({"count": len(keys), "keys": keys, "source": "loop_close"}, (), actor),
        now,
        new_id=accepting.stamps.new_id,
    )
    return keys


def close_without_plan(
    repos: BoardRepositories, history: LoopHistoryService, accepting: Accepting
) -> Entry:
    """A person closes a Loop without a plan in one decision, inside the caller's writer: no
    QA cycle, no QA Task and no QA decision. Its Tickets that are neither completed nor
    archived refuse it (``409 ticket_blocked``, naming them) unless the person calls them done
    or accepts it without the ones they saw (``_settle_open``); the decision says the Loop had
    no plan and names what it completed and what it left, and the history records
    ``qa_status`` ``not_run``. The payload's ``qa_status`` and ``attestation`` are not read:
    there is no QA to report on."""
    loop, actor, payload, stamps = (
        accepting.loop,
        accepting.actor,
        accepting.payload,
        accepting.stamps,
    )
    done, unfinished = _settle_open(
        repos, accepting, payload, refusal="The Loop's Tickets are still open"
    )
    accepted_poc_keys = (
        _accept_open_poc_decisions(repos, accepting, stamps.now())
        if payload.accept_open_poc_decisions
        else []
    )
    extra: dict[str, object] = {"without_plan": True}
    if done:
        extra["completed"] = _keys(done)
    if unfinished:
        extra["unfinished"] = _keys(unfinished)
    if accepted_poc_keys:
        extra["accepted_poc_decisions"] = accepted_poc_keys
    extra = with_asked_through(extra, accepting.through, actor)
    approval_id = record_decision(
        repos,
        loop,
        actor,
        DecisionRecord("implementation", "approved", payload.note, extra),
        stamps,
    )
    _name_settled(repos, accepting, done, unfinished)
    # No refresh_stage: the history records the stage the Loop was closed in, and the Loop
    # goes straight to completed.
    repos.loops.set_approval(loop.id, "implementation_approval_id", approval_id, now=stamps.now())
    finalized = history.finalize(
        repos,
        loop.id,
        board_id=accepting.board_id,
        actor=actor,
        qa_approval_id=None,
        attestation={},
        workflow_mode=accepting.workflow_mode,
    )
    # Every Ticket of such a Loop is its work, so none is named again as work outside a plan.
    finalized["unplanned_open"] = []
    finalized["completed"] = done
    finalized["unfinished"] = unfinished
    if payload.accept_open_poc_decisions:
        finalized["accepted_poc_decisions"] = accepted_poc_keys
    return finalized


def _validate_attestation(attestation: Mapping[str, object]) -> None:
    scope = str(attestation.get("scope") or "").strip()
    results = str(attestation.get("results") or "").strip()
    if not scope or not results:
        raise ValidationFailure(
            "A human QA attestation must describe what was tested and the results",
            details={"required": ["scope", "results"]},
        )
