"""Completion review and QA handover.

One logical QA Task carries both an AI-oriented and a human-oriented instruction view built from
the same scenario ids. Agents may submit results; only a human accepts QA and finalizes the Loop.

``LoopQaService`` reaches the board database only through the board unit of work and the registry
only through ``BoardChecks``; it takes the clock and the id source as arguments, so every rule here
runs in a unit test without a database.

The cycle and its Task live in ``loop_qa_cycles``, the scenario set in ``loop_qa_instructions``
and its Markdown views in ``loop_qa_render``; this module keeps the service and the import path.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import (
    ApiError,
    Conflict,
    NotFound,
    ValidationFailure,
)
from ..db.generated.board import LoopApprovalsRow, LoopQaCyclesRow, LoopQaResultsRow, LoopsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.poc_decisions import PocDecisionAnswer
from ..schemas.loops import (
    GenerationRequest,
    ImplementationAcceptance,
    QaDecision,
    QaInstructions,
    QaResultSubmission,
    QaScenario,
)
from .boards import board_workflow_mode
from .cards_writes import complete_at_acceptance
from .decision_requests import AskedThrough, open_questions, with_asked_through
from .idempotency import remember, request_fingerprint, stored_answer
from .lists import BoardChecks
from .loop_acceptance_rules import ACCEPTING, CLOSING_QA_STATUSES, check_key_channel
from .loop_history import LoopHistoryService
from .loop_links import LoopWorkflowLinks
from .loop_qa_cycles import (
    QA_PHASE_NAME,
    Entry,
    QaCycleEntry,
    active_cycle,
    cycle_by_id,
    delivery_baseline,
    ensure_qa_cycle,
    finish_qa_task,
    log_loop_activity,
    serialize_cycle,
)
from .loop_qa_instructions import (
    BLOCKING_RESULT_STATUSES,
    apply_qa_instructions,
    qa_acceptance_blockers,
    read_qa_instructions,
)
from .loop_qa_render import render_qa_ai, render_qa_human, render_qa_task
from .loops import (
    QA_OPEN_STATUSES,
    check_version,
    ensure_execution_allowed,
    ensure_writable,
    refresh_stage,
    require_loop,
    verified_close_allowed,
    without_plan,
)
from .plan_views import OpenDeliveryTicket, UnplannedTicket, open_delivery, unplanned_tickets
from .poc_decisions import named_open, through_channel, through_key_name

UNFINISHED_CHANGED = "unfinished_changed"


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid4())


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
class Settled:
    """What the acceptance of a Loop with a plan settled before its decision was recorded."""

    unplanned_open: list[UnplannedTicket]  # the open Tickets outside the plan, which never block
    done: list[OpenDeliveryTicket]  # the delivery Tickets the decision completed
    unfinished: list[OpenDeliveryTicket]  # the delivery Tickets it left
    left_outside: list[str]  # the Tickets outside the plan a close through a Fasttrack key left
    accepted_poc_keys: list[str]  # the POC decisions it marked OK


def _with_settled(entry: Entry, settled: Settled, payload: ImplementationAcceptance) -> Entry:
    """The answer, naming what the acceptance settled."""
    entry["unplanned_open"] = settled.unplanned_open
    entry["completed"] = settled.done
    entry["unfinished"] = settled.unfinished
    if payload.accept_open_poc_decisions:
        entry["accepted_poc_decisions"] = settled.accepted_poc_keys
    return entry


class LoopQaService:
    def __init__(
        self,
        board_service: BoardChecks,
        store: BoardUnitOfWork,
        history: LoopHistoryService,
        links: LoopWorkflowLinks,
        *,
        idempotency_ttl_seconds: int,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
    ) -> None:
        self.board_service = board_service
        self.store = store
        self.history = history
        self.links = links
        self.idempotency_ttl_seconds = idempotency_ttl_seconds
        self._clock = clock
        self._new_id = new_id

    def _now(self) -> str:
        return iso_utc(self._clock())

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        action: str,
        loop_id: str,
        changes: Mapping[str, object],
        now: str,
    ) -> None:
        log_loop_activity(repos, actor, action, loop_id, changes, now, new_id=self._new_id)

    # --- helpers ---------------------------------------------------------------

    def ensure_cycle(
        self, repos: BoardRepositories, loop: LoopsRow, actor: ActorContext
    ) -> LoopQaCyclesRow:
        """One active QA cycle per Loop; repeated attempts reuse it."""
        return ensure_qa_cycle(repos, loop, actor, new_id=self._new_id, timestamp=self._now)

    _delivery_baseline = staticmethod(delivery_baseline)

    def _settle_open(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        actor: ActorContext,
        payload: ImplementationAcceptance,
        *,
        refusal: str,
    ) -> tuple[list[OpenDeliveryTicket], list[OpenDeliveryTicket]]:
        """The Tickets not completed, settled as the person said, inside the caller's writer:
        the ones called done are completed (``complete_at_acceptance``) and the rest are left.
        Anything not accounted for refuses before a Ticket is written (``409 unfinished_changed``
        or ``409 ticket_blocked``). Returns the ones completed and the ones left."""
        still_open = open_delivery(repos, loop)
        done = check_unfinished_seen(still_open, payload)
        unfinished = [ticket for ticket in still_open if ticket not in done]
        if unfinished and not payload.accept_unfinished:
            raise Conflict(refusal, code="ticket_blocked", details={"open": unfinished})
        for ticket in done:
            card = repos.cards.get(ticket["id"])
            if card is not None:
                complete_at_acceptance(repos, actor, card, new_id=self._new_id, now=self._now)
        return done, unfinished

    def _name_settled(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        loop_id: str,
        done: list[OpenDeliveryTicket],
        unfinished: list[OpenDeliveryTicket],
    ) -> None:
        """The Loop's activity names the Tickets the decision completed and the ones it left."""
        if done:
            self._log(
                repos,
                actor,
                "loop.accepted_as_done",
                loop_id,
                {"tickets": _keys(done)},
                self._now(),
            )
        if unfinished:
            self._log(
                repos,
                actor,
                "loop.accepted_unfinished",
                loop_id,
                {"tickets": _keys(unfinished)},
                self._now(),
            )

    # --- implementation acceptance ---------------------------------------------

    def accept_implementation(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        payload: ImplementationAcceptance,
    ) -> Entry:
        """A person accepts the implementation and says what happened to each delivery Ticket
        that is not completed (``_settle_open``). The ones they call done (``completed_tickets``)
        are completed by this decision, whatever the plan's order. The rest refuse it
        (``409 ticket_blocked``, naming them) unless the person accepts it without them
        (``accept_unfinished``) that they saw (``unfinished_ids``, ``check_unfinished_seen``):
        they stay as they are, the decision and the activity name them, and once the Loop is
        completed each one reads ``not_done`` (``ticket_state``).

        A Loop without a plan (``without_plan``) closes in this one decision
        (``_close_without_plan``); a Loop with a plan goes on to its QA.

        A key carries it in two ways (AGENTS.md rule 11a). The editor form takes only the plain
        acceptance that hands the Loop to its QA: closing a Loop, passing QA with it, leaving
        Tickets unfinished and accepting POC decisions are refused to it. A Fasttrack key on a
        Fasttrack board may also close the Loop: ``fasttrack_verified`` with a plan, or a Loop
        without a plan, leaving unfinished the open Tickets it names (``unfinished_ids``, which
        through such a key covers the open Tickets outside the plan too, ``outside_plan_seen``) and
        marking OK the open POC decisions it names, exactly those (``poc_decision_ids``); formal
        QA (``passed``) stays a signed-in person's. Such a close is final: it finalizes the Loop
        in the same writer (``LoopHistoryService.finalize``), and nothing undoes it. Calling
        Tickets done (``completed_tickets``) is a signed-in person's own session only
        (``require_human``): no key carries it, the editor form and a Fasttrack key included."""
        actor.require_person_or_editor_decision(ACCEPTING)
        actor.require("loops:review")
        if payload.completed_tickets:
            # Completing Tickets out of the plan's order, and confirming a person's Ticket, by
            # this decision: refused to every context that came through a key.
            actor.require_human("Completing Tickets with the acceptance")
        if not payload.accepted:
            raise ValidationFailure("Implementation was not accepted by the reviewer")
        board = self.board_service.ensure_active(board_id)
        workflow_mode = board_workflow_mode(board)
        actor.require_decision_board(ACCEPTING, workflow_mode=workflow_mode)
        if payload.qa_status == "fasttrack_verified" and not verified_close_allowed(workflow_mode):
            raise ValidationFailure(
                "fasttrack_verified closing is only allowed on Fasttrack boards",
                details={"workflow_mode": workflow_mode, "qa_status": payload.qa_status},
            )
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            check_version(loop, payload.version)
            ensure_execution_allowed(loop)
            check_key_channel(
                actor, payload, workflow_mode=workflow_mode, plan_less=without_plan(loop)
            )
            # A coding session's open question about the implementation is answered here.
            through = open_questions(
                repos, loop_id=loop_id, decision="implementation", card_id=None, now=self._now()
            )
            if without_plan(loop):
                return self._close_without_plan(
                    repos,
                    loop,
                    actor,
                    board_id,
                    payload,
                    through,
                    workflow_mode=workflow_mode,
                )
            settled = self._settle_with_plan(repos, loop, actor, payload)
            approval_id = self._record_implementation(
                repos, loop, actor, payload, settled, through
            )
            if payload.qa_status in CLOSING_QA_STATUSES:
                return self._close_with_plan(
                    repos,
                    loop,
                    actor,
                    board_id,
                    payload,
                    settled,
                    approval_id,
                    workflow_mode=workflow_mode,
                )
            self._hand_to_qa(repos, loop, actor, payload, approval_id, through)
        self._request_instructions(actor, board_id, loop_id)
        with self.store.reader(board_id) as repos:
            loop = require_loop(repos, loop_id)
            # The cycle as the QA route answers it, and what the acceptance adds to it.
            result: Entry = dict(self._latest_entry(repos, loop_id))
            result["finalized"] = False
            result["stage"] = loop.stage
        return _with_settled(result, settled, payload)

    def _settle_with_plan(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        actor: ActorContext,
        payload: ImplementationAcceptance,
    ) -> Settled:
        """The open Tickets of a Loop with a plan, settled as the acceptance says, and the POC
        decisions it marks OK, inside the caller's writer."""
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
        done, unfinished = self._settle_open(
            repos, loop, actor, settling, refusal="Delivery Tickets are still open"
        )
        accepted_poc_keys = (
            self._accept_open_poc_decisions(repos, loop.id, actor, self._now(), payload)
            if payload.accept_open_poc_decisions
            else []
        )
        return Settled(unplanned_open, done, unfinished, left_outside, accepted_poc_keys)

    def _record_implementation(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        actor: ActorContext,
        payload: ImplementationAcceptance,
        settled: Settled,
        through: list[AskedThrough],
    ) -> str:
        """The implementation decision, recorded inside the caller's writer; its id."""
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
        extra = with_asked_through(extra, through, actor)
        approval_id = self._record_decision(
            repos,
            loop,
            actor,
            scope="implementation",
            decision="approved",
            feedback=payload.note,
            extra=extra,
        )
        self._name_settled(repos, actor, loop.id, settled.done, settled.unfinished)
        return approval_id

    def _close_with_plan(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        actor: ActorContext,
        board_id: str,
        payload: ImplementationAcceptance,
        settled: Settled,
        approval_id: str,
        *,
        workflow_mode: str,
    ) -> Entry:
        """An acceptance that also decides the Loop's QA (``passed`` with an external
        attestation, or ``fasttrack_verified``) closes the Loop inside the caller's writer: the QA
        decision is recorded, an open cycle is replaced and the history is finalized."""
        if payload.qa_status == "passed":
            self._validate_attestation(payload.attestation)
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
        qa_approval_id = self._record_decision(
            repos,
            loop,
            actor,
            scope="qa",
            decision="approved",
            feedback=payload.note,
            extra=qa_extra,
        )
        repos.loops.accept_delivery(
            loop.id,
            implementation_approval_id=approval_id,
            qa_approval_id=qa_approval_id,
            now=self._now(),
        )
        # External verification replaces an open cycle without inventing scenario results.
        pending = active_cycle(repos.qa.cycles(loop.id))
        if pending is not None:
            now = self._now()
            repos.qa.supersede_open(loop.id, now=now)
            finish_qa_task(repos, pending, now)
        finalized = self.history.finalize(
            repos,
            loop.id,
            board_id=board_id,
            actor=actor,
            qa_approval_id=qa_approval_id,
            attestation=payload.attestation,
            qa_status=history_qa_status,
            workflow_mode=workflow_mode,
        )
        return _with_settled(finalized, settled, payload)

    def _hand_to_qa(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        actor: ActorContext,
        payload: ImplementationAcceptance,
        approval_id: str,
        through: list[AskedThrough],
    ) -> None:
        """The plain acceptance hands the Loop to its QA, inside the caller's writer: the one
        active cycle, the Loop's stage and the activity that names the cycle."""
        cycle = self.ensure_cycle(repos, loop, actor)
        now = self._now()
        repos.loops.start_qa(
            loop.id, implementation_approval_id=approval_id, cycle_id=cycle.id, now=now
        )
        self._log(
            repos,
            actor,
            "loop.implementation_accepted",
            loop.id,
            with_asked_through(
                {"qa_status": payload.qa_status, "cycle": cycle.cycle_number}, through, actor
            ),
            now,
        )
        refresh_stage(repos, loop.id, now=now)

    def _accept_open_poc_decisions(
        self,
        repos: BoardRepositories,
        loop_id: str,
        actor: ActorContext,
        now: str,
        payload: ImplementationAcceptance,
    ) -> list[str]:
        """Mark every open POC decision (``kind == "decision"``) on the Loop as ``ok`` inside
        the caller's writer transaction. Missing-from-person records (``kind == "missing"``) stay
        open so items that require human input are never dismissed silently.

        A close leaves what it does not answer unanswerable, so the decisions named
        (``poc_decision_ids``) must be exactly the open ones (``409 poc_decisions_changed``
        otherwise); a decision through a Fasttrack key must name them."""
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
        self._log(
            repos,
            actor,
            "loop.poc_decisions_bulk_answered",
            loop_id,
            with_asked_through(
                {"count": len(keys), "keys": keys, "source": "loop_close"}, (), actor
            ),
            now,
        )
        return keys

    def _close_without_plan(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        actor: ActorContext,
        board_id: str,
        payload: ImplementationAcceptance,
        through: list[AskedThrough],
        *,
        workflow_mode: str = "strict",
    ) -> Entry:
        """A person closes a Loop without a plan in one decision, inside the caller's writer: no
        QA cycle, no QA Task and no QA decision. Its Tickets that are neither completed nor
        archived refuse it (``409 ticket_blocked``, naming them) unless the person calls them done
        or accepts it without the ones they saw (``_settle_open``); the decision says the Loop had
        no plan and names what it completed and what it left, and the history records
        ``qa_status`` ``not_run``. The payload's ``qa_status`` and ``attestation`` are not read:
        there is no QA to report on."""
        done, unfinished = self._settle_open(
            repos, loop, actor, payload, refusal="The Loop's Tickets are still open"
        )
        accepted_poc_keys = (
            self._accept_open_poc_decisions(repos, loop.id, actor, self._now(), payload)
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
        extra = with_asked_through(extra, through, actor)
        approval_id = self._record_decision(
            repos,
            loop,
            actor,
            scope="implementation",
            decision="approved",
            feedback=payload.note,
            extra=extra,
        )
        self._name_settled(repos, actor, loop.id, done, unfinished)
        # No refresh_stage: the history records the stage the Loop was closed in, and the Loop
        # goes straight to completed.
        repos.loops.set_approval(
            loop.id, "implementation_approval_id", approval_id, now=self._now()
        )
        finalized = self.history.finalize(
            repos,
            loop.id,
            board_id=board_id,
            actor=actor,
            qa_approval_id=None,
            attestation={},
            workflow_mode=workflow_mode,
        )
        # Every Ticket of such a Loop is its work, so none is named again as work outside a plan.
        finalized["unplanned_open"] = []
        finalized["completed"] = done
        finalized["unfinished"] = unfinished
        if payload.accept_open_poc_decisions:
            finalized["accepted_poc_decisions"] = accepted_poc_keys
        return finalized

    def _request_instructions(self, actor: ActorContext, board_id: str, loop_id: str) -> None:
        """Start QA instruction generation; no agent or a run already active never blocks
        acceptance."""
        start = self.links.start_generation
        try:
            start(
                actor,
                board_id,
                loop_id,
                GenerationRequest(purpose="qa"),
            )
        except ApiError:
            # No agent or an active run is not an acceptance failure; the Task shows the state.
            return

    @staticmethod
    def _validate_attestation(attestation: Mapping[str, object]) -> None:
        scope = str(attestation.get("scope") or "").strip()
        results = str(attestation.get("results") or "").strip()
        if not scope or not results:
            raise ValidationFailure(
                "A human QA attestation must describe what was tested and the results",
                details={"required": ["scope", "results"]},
            )

    def _record_decision(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        actor: ActorContext,
        *,
        scope: str,
        decision: str,
        feedback: str,
        extra: Mapping[str, object],
    ) -> str:
        approval_id = self._new_id()
        now = self._now()
        repos.approvals.add(
            LoopApprovalsRow(
                id=approval_id,
                loop_id=loop.id,
                scope=scope,
                decision=decision,
                reviewer_actor_id=actor.actor_id,
                reviewer_name=actor.actor_name,
                feedback=feedback,
                revisions_json=json.dumps(dict(extra)),
                source_hashes_json=json.dumps(
                    {"delivery_baseline": self._delivery_baseline(repos, loop.id)}
                ),
                loop_version=loop.version,
                superseded_at=None,
                created_at=now,
            )
        )
        repos.approvals.supersede_others(loop.id, scope, keep=approval_id, now=now)
        return approval_id

    # --- instructions ----------------------------------------------------------

    def apply_instructions(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        instructions: QaInstructions,
        *,
        run_id: str | None,
        provenance: Mapping[str, object],
    ) -> Entry:
        return apply_qa_instructions(
            repos,
            loop,
            instructions,
            run_id=run_id,
            provenance=provenance,
            new_id=self._new_id,
            timestamp=self._now,
        )

    @staticmethod
    def get_instructions(cycle: LoopQaCyclesRow) -> QaInstructions | None:
        return read_qa_instructions(cycle)

    def submit_instructions(
        self, actor: ActorContext, board_id: str, loop_id: str, payload: QaInstructions
    ) -> QaCycleEntry:
        """A human or an external agent may supply the scenario set without a provider."""
        actor.require("loops:generate")
        self.board_service.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            self.ensure_cycle(repos, loop, actor)
            self.apply_instructions(
                repos,
                loop,
                payload,
                run_id=None,
                provenance={
                    "submitted": True,
                    "submitted_by": actor.actor_id,
                    "agent_id": actor.actor_id,
                    "agent_name": actor.actor_name,
                },
            )
        return self.cycle(board_id, loop_id)

    # --- results ---------------------------------------------------------------

    def submit_results(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        payload: QaResultSubmission,
    ) -> QaCycleEntry:
        actor.require("loops:write")
        self.board_service.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            cycles = repos.qa.cycles(loop_id)
            cycle = (
                cycle_by_id(cycles, payload.cycle_id) if payload.cycle_id else active_cycle(cycles)
            )
            if cycle is None:
                raise NotFound("QA cycle not found", code="qa_incomplete")
            if cycle.status not in QA_OPEN_STATUSES:
                raise Conflict(
                    "This QA cycle is closed",
                    code="qa_incomplete",
                    details={"cycle_id": cycle.id},
                )
            now = self._now()
            for result in payload.results:
                repos.qa.add_result(
                    LoopQaResultsRow(
                        id=self._new_id(),
                        cycle_id=cycle.id,
                        scenario_id=result.scenario_id,
                        status=result.status,
                        reason=result.reason,
                        evidence=result.evidence,
                        actor_id=actor.actor_id,
                        actor_type=actor.actor_type,
                        actor_name=actor.actor_name,
                        tested_baseline=result.tested_baseline or cycle.delivery_baseline,
                        instruction_revision=cycle.instruction_revision,
                        disposition_approved_by_actor_id=None,
                        disposition_note="",
                        created_at=now,
                    )
                )
            repos.qa.mark_in_progress(cycle.id, now=now)
            self._log(
                repos,
                actor,
                "loop.qa_results_recorded",
                loop_id,
                {"cycle_id": cycle.id, "scenarios": len(payload.results)},
                now,
            )
        return self.cycle(board_id, loop_id)

    # --- final decision --------------------------------------------------------

    def decide(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        payload: QaDecision,
        *,
        idempotency_key: str | None = None,
    ) -> Mapping[str, object]:
        actor.require_human("Accepting QA")
        actor.require("loops:review")
        self.board_service.ensure_active(board_id)
        fingerprint = request_fingerprint(
            {"op": "loop.qa_decide", "loop_id": loop_id, "payload": payload.model_dump()}
        )
        with self.store.writer(board_id) as repos:
            if idempotency_key is not None:
                cached = stored_answer(
                    repos.idempotency,
                    actor_id=actor.actor_id,
                    key=idempotency_key,
                    fingerprint=fingerprint,
                    now=self._clock(),
                )
                if cached is not None:
                    return cached
            loop = require_loop(repos, loop_id)
            cycle = cycle_by_id(repos.qa.cycles(loop_id), payload.cycle_id)
            if loop.completed_at is not None or loop.stage == "completed":
                if cycle is None or cycle.status != "accepted":
                    raise Conflict(
                        "This Loop is completed and read-only",
                        code="loop_read_only",
                        details={"loop_id": loop_id},
                    )
                return self.history.existing(board_id, loop_id)
            ensure_writable(loop)
            check_version(loop, payload.version)
            if cycle is None:
                raise NotFound("QA cycle not found", code="qa_incomplete")
            if cycle.status == "accepted":
                return self.history.existing(board_id, loop_id)
            if cycle.status not in QA_OPEN_STATUSES:
                raise Conflict("This QA cycle is closed", code="qa_incomplete")
            now = self._now()
            # A coding session's open question about QA is answered by this decision, either way.
            through = open_questions(repos, loop_id=loop_id, decision="qa", card_id=None, now=now)
            if payload.decision == "rejected":
                repos.qa.decide(
                    cycle.id, status="rejected", actor_id=actor.actor_id, note=payload.note, now=now
                )
                finish_qa_task(repos, cycle, now)
                rejected_changes = with_asked_through({"cycle_id": cycle.id}, through)
                self._log(repos, actor, "loop.qa_rejected", loop_id, rejected_changes, now)
                refresh_stage(repos, loop_id, now=now)
                rejected = self._latest_entry(repos, loop_id)
                self._remember(repos, actor, idempotency_key, fingerprint, rejected)
                return rejected
            blockers = self.acceptance_blockers(repos, cycle, payload.not_applicable_approvals)
            if blockers:
                raise Conflict(
                    "QA is incomplete; required scenarios are unresolved",
                    code="qa_incomplete",
                    details={"blockers": blockers},
                )
            for scenario_id in payload.not_applicable_approvals:
                repos.qa.approve_not_applicable(
                    cycle.id, scenario_id, actor_id=actor.actor_id, note=payload.note
                )
            approval_id = self._record_decision(
                repos,
                loop,
                actor,
                scope="qa",
                decision="approved",
                feedback=payload.note,
                extra=with_asked_through(
                    {"cycle_id": cycle.id, "not_applicable": payload.not_applicable_approvals},
                    through,
                ),
            )
            repos.qa.decide(
                cycle.id, status="accepted", actor_id=actor.actor_id, note=payload.note, now=now
            )
            finish_qa_task(repos, cycle, now)
            repos.loops.set_approval(loop_id, "qa_approval_id", approval_id, now=now)
            self._log(
                repos,
                actor,
                "loop.qa_accepted",
                loop_id,
                with_asked_through({"cycle_id": cycle.id, "approval_id": approval_id}, through),
                now,
            )
            finalized = self.history.finalize(
                repos,
                loop_id,
                board_id=board_id,
                actor=actor,
                qa_approval_id=approval_id,
                attestation={},
            )
            self._remember(repos, actor, idempotency_key, fingerprint, finalized)
            return finalized

    def _remember(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        key: str | None,
        fingerprint: str,
        answer: Mapping[str, object],
    ) -> None:
        if key is None:
            return
        remember(
            repos.idempotency,
            actor_id=actor.actor_id,
            key=key,
            fingerprint=fingerprint,
            answer=answer,
            now=self._clock(),
            ttl_seconds=self.idempotency_ttl_seconds,
        )

    def acceptance_blockers(
        self,
        repos: BoardRepositories,
        cycle: LoopQaCyclesRow,
        approved_not_applicable: list[str],
    ) -> list[dict[str, str | None]]:
        return qa_acceptance_blockers(repos, cycle, approved_not_applicable)

    # --- views -----------------------------------------------------------------

    _serialize_cycle = staticmethod(serialize_cycle)

    def _latest_entry(self, repos: BoardRepositories, loop_id: str) -> QaCycleEntry:
        entry = self.cycle_for(repos, loop_id)
        if entry is None:
            raise NotFound("This Loop has no QA cycle", code="qa_incomplete")
        return entry

    def cycle(self, board_id: str, loop_id: str) -> QaCycleEntry:
        with self.store.reader(board_id) as repos:
            require_loop(repos, loop_id)
            return self._latest_entry(repos, loop_id)

    def cycle_for(self, repos: BoardRepositories, loop_id: str) -> QaCycleEntry | None:
        cycles = repos.qa.cycles(loop_id)
        return self._serialize_cycle(repos, cycles[-1]) if cycles else None


__all__ = [
    "BLOCKING_RESULT_STATUSES",
    "QA_PHASE_NAME",
    "Entry",
    "LoopQaService",
    "QaScenario",
    "render_qa_ai",
    "render_qa_human",
    "render_qa_task",
]
