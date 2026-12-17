"""A person's QA decision inside its writer: which cycle it is for, and rejecting or accepting
it, the acceptance finalizing the Loop."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.context import ActorContext
from ..core.errors import Conflict, NotFound
from ..db.generated.board import LoopQaCyclesRow, LoopsRow
from ..repositories.board import BoardRepositories
from ..schemas.loop_qa import QaDecision
from .decision_requests import AskedThrough, with_asked_through
from .loop_history import HistoryEntry, LoopHistoryService
from .loop_qa_cycles import (
    DecisionRecord,
    QaCycleEntry,
    QaStamps,
    finish_qa_task,
    latest_cycle_entry,
    log_loop_activity,
    record_decision,
)
from .loop_qa_instructions import qa_acceptance_blockers
from .loops import QA_OPEN_STATUSES, check_version, ensure_writable, refresh_stage


@dataclass(frozen=True, slots=True)
class Deciding:
    """A QA decision on an open cycle inside its writer: the board, the Loop and the cycle, who
    decides, what they said, the open questions it answers, the moment it is taken and the clock
    and id source it writes with."""

    board_id: str
    loop: LoopsRow
    cycle: LoopQaCyclesRow
    actor: ActorContext
    payload: QaDecision
    through: list[AskedThrough]
    now: str
    stamps: QaStamps


def cycle_to_decide(
    loop: LoopsRow, cycle: LoopQaCyclesRow | None, version: int
) -> LoopQaCyclesRow | None:
    """The open cycle the decision is for, or ``None`` when QA was accepted already and the
    answer is the Loop's history. A completed Loop is read-only for any other cycle; a stale
    version, a missing cycle and a closed one refuse."""
    if loop.completed_at is not None or loop.stage == "completed":
        if cycle is None or cycle.status != "accepted":
            raise Conflict(
                "This Loop is completed and read-only",
                code="loop_read_only",
                details={"loop_id": loop.id},
            )
        return None
    ensure_writable(loop)
    check_version(loop, version)
    if cycle is None:
        raise NotFound("QA cycle not found", code="qa_incomplete")
    if cycle.status == "accepted":
        return None
    if cycle.status not in QA_OPEN_STATUSES:
        raise Conflict("This QA cycle is closed", code="qa_incomplete")
    return cycle


def reject_qa(repos: BoardRepositories, deciding: Deciding) -> QaCycleEntry:
    """The cycle is rejected and its Task finished; the Loop's stage follows. Returns the cycle
    as the QA route answers it."""
    cycle, actor, now = deciding.cycle, deciding.actor, deciding.now
    loop_id = deciding.loop.id
    repos.qa.decide(
        cycle.id, status="rejected", actor_id=actor.actor_id, note=deciding.payload.note, now=now
    )
    finish_qa_task(repos, cycle, now)
    rejected_changes = with_asked_through({"cycle_id": cycle.id}, deciding.through)
    log_loop_activity(
        repos,
        actor,
        "loop.qa_rejected",
        loop_id,
        rejected_changes,
        now,
        new_id=deciding.stamps.new_id,
    )
    refresh_stage(repos, loop_id, now=now)
    return latest_cycle_entry(repos, loop_id)


def accept_qa(
    repos: BoardRepositories, history: LoopHistoryService, deciding: Deciding
) -> HistoryEntry:
    """Every required scenario resolved (``409 qa_incomplete`` naming the blockers otherwise),
    the cycle is accepted with the scenarios approved as not applicable, the decision recorded
    and the Loop finalized. Returns the finalized history."""
    loop, cycle, actor, payload, now = (
        deciding.loop,
        deciding.cycle,
        deciding.actor,
        deciding.payload,
        deciding.now,
    )
    blockers = qa_acceptance_blockers(repos, cycle, payload.not_applicable_approvals)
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
    approval_id = record_decision(
        repos,
        loop,
        actor,
        DecisionRecord(
            "qa",
            "approved",
            payload.note,
            with_asked_through(
                {"cycle_id": cycle.id, "not_applicable": payload.not_applicable_approvals},
                deciding.through,
            ),
        ),
        deciding.stamps,
    )
    repos.qa.decide(
        cycle.id, status="accepted", actor_id=actor.actor_id, note=payload.note, now=now
    )
    finish_qa_task(repos, cycle, now)
    repos.loops.set_approval(loop.id, "qa_approval_id", approval_id, now=now)
    log_loop_activity(
        repos,
        actor,
        "loop.qa_accepted",
        loop.id,
        with_asked_through({"cycle_id": cycle.id, "approval_id": approval_id}, deciding.through),
        now,
        new_id=deciding.stamps.new_id,
    )
    return history.finalize(
        repos,
        loop.id,
        board_id=deciding.board_id,
        actor=actor,
        qa_approval_id=approval_id,
        attestation={},
    )
