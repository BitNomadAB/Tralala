"""Completion review and QA handover.

One logical QA Task carries both an AI-oriented and a human-oriented instruction view built from
the same scenario ids. Agents may submit results; only a human accepts QA and finalizes the Loop.

``LoopQaService`` reaches the board database only through the board unit of work and the registry
only through ``BoardChecks``; it takes the clock and the id source as arguments, so every rule here
runs in a unit test without a database.

The cycle and its Task live in ``loop_qa_cycles``, the scenario set in ``loop_qa_instructions``
and its Markdown views in ``loop_qa_render``, accepting the implementation in
``loop_qa_acceptance`` and the QA decision in ``loop_qa_decision``; this module keeps the service,
its checks and the import path.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import (
    ApiError,
    Conflict,
    NotFound,
    ValidationFailure,
)
from ..core.identifiers import new_uuid
from ..db.generated.board import LoopQaCyclesRow, LoopQaResultsRow, LoopsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..schemas.loop_generation import GenerationRequest
from ..schemas.loop_qa import (
    ImplementationAcceptance,
    QaDecision,
    QaInstructions,
    QaResultSubmission,
    QaScenario,
)
from .boards import board_workflow_mode
from .boards_status import BoardChecks
from .decision_requests import open_questions
from .idempotency import remember, request_fingerprint, stored_answer
from .loop_acceptance_rules import ACCEPTING, CLOSING_QA_STATUSES, check_key_channel
from .loop_history import LoopHistoryService
from .loop_links import LoopWorkflowLinks
from .loop_qa_acceptance import (
    Accepting,
    close_with_plan,
    close_without_plan,
    hand_to_qa,
    record_implementation,
    settle_with_plan,
    with_settled,
)
from .loop_qa_cycles import (
    QA_PHASE_NAME,
    Entry,
    QaCycleEntry,
    QaStamps,
    active_cycle,
    cycle_by_id,
    cycle_entry_for,
    ensure_qa_cycle,
    latest_cycle_entry,
    log_loop_activity,
)
from .loop_qa_decision import Deciding, accept_qa, cycle_to_decide, reject_qa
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
    require_loop,
    verified_close_allowed,
    without_plan,
)


class LoopQaService:
    def __init__(
        self,
        board_service: BoardChecks,
        store: BoardUnitOfWork,
        history: LoopHistoryService,
        links: LoopWorkflowLinks,
        *,
        idempotency_ttl_seconds: int,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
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

    def _stamps(self) -> QaStamps:
        return QaStamps(self._clock, self._new_id)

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

    def ensure_cycle(
        self, repos: BoardRepositories, loop: LoopsRow, actor: ActorContext
    ) -> LoopQaCyclesRow:
        """One active QA cycle per Loop; repeated attempts reuse it."""
        return ensure_qa_cycle(repos, loop, actor, new_id=self._new_id, timestamp=self._clock)

    def accept_implementation(
        self,
        actor: ActorContext,
        board_id: str,
        *,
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
            accepting = Accepting(
                board_id, workflow_mode, loop, actor, payload, through, self._stamps()
            )
            if without_plan(loop):
                return close_without_plan(repos, self.history, accepting)
            settled = settle_with_plan(repos, accepting)
            approval_id = record_implementation(repos, accepting, settled)
            if payload.qa_status in CLOSING_QA_STATUSES:
                return close_with_plan(repos, self.history, accepting, settled, approval_id)
            hand_to_qa(repos, accepting, approval_id)
        self._request_instructions(actor, board_id, loop_id=loop_id)
        with self.store.reader(board_id) as repos:
            loop = require_loop(repos, loop_id)
            # The cycle as the QA route answers it, and what the acceptance adds to it.
            result: Entry = dict(latest_cycle_entry(repos, loop_id))
            result["finalized"] = False
            result["stage"] = loop.stage
        return with_settled(result, settled, payload)

    def _request_instructions(self, actor: ActorContext, board_id: str, *, loop_id: str) -> None:
        """Start QA instruction generation; no agent or a run already active never blocks
        acceptance."""
        start = self.links.start_generation
        try:
            start(
                actor,
                board_id,
                loop_id=loop_id,
                request=GenerationRequest(purpose="qa"),
            )
        except ApiError:
            # No agent or an active run is not an acceptance failure; the Task shows the state.
            return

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
            timestamp=self._clock,
        )

    @staticmethod
    def get_instructions(cycle: LoopQaCyclesRow) -> QaInstructions | None:
        return read_qa_instructions(cycle)

    def submit_instructions(
        self, actor: ActorContext, board_id: str, *, loop_id: str, payload: QaInstructions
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
        return self.cycle(board_id, loop_id=loop_id)

    def submit_results(
        self,
        actor: ActorContext,
        board_id: str,
        *,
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
        return self.cycle(board_id, loop_id=loop_id)

    def decide(
        self,
        actor: ActorContext,
        board_id: str,
        *,
        loop_id: str,
        payload: QaDecision,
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
            cycle = cycle_to_decide(
                loop, cycle_by_id(repos.qa.cycles(loop_id), payload.cycle_id), payload.version
            )
            if cycle is None:
                return self.history.existing(board_id, loop_id=loop_id)
            now = self._now()
            # A coding session's open question about QA is answered by this decision, either way.
            through = open_questions(repos, loop_id=loop_id, decision="qa", card_id=None, now=now)
            deciding = Deciding(board_id, loop, cycle, actor, payload, through, now, self._stamps())
            if payload.decision == "rejected":
                rejected = reject_qa(repos, deciding)
                self._remember(repos, actor, idempotency_key, fingerprint, rejected)
                return rejected
            finalized = accept_qa(repos, self.history, deciding)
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

    def cycle(self, board_id: str, *, loop_id: str) -> QaCycleEntry:
        with self.store.reader(board_id) as repos:
            require_loop(repos, loop_id)
            return latest_cycle_entry(repos, loop_id)

    def cycle_for(self, repos: BoardRepositories, loop_id: str) -> QaCycleEntry | None:
        return cycle_entry_for(repos, loop_id)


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
