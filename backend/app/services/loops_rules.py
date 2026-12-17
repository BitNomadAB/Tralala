"""The rules every Loop service shares.

A Loop that exists, one that may still change, a Ticket whose Loop may still change (and one that
takes a comment whatever its Loop's state), a stage that lets delivery work start, the stage kept
in step with the Loop's documents, approvals, plan and Tickets, and the planned Ticket behind a
card. ``loops`` re-exports every name here, so ``CardService`` and the Loop workflow services keep
importing them from there.
"""

from __future__ import annotations

from ..core.errors import Conflict, NotFound, VersionConflict
from ..db.generated.board import LoopsRow
from ..repositories.board import BoardRepositories
from .loops_stage import (
    EXECUTION_STAGES,
    compute_stage,
    document_slots,
    latest_approvals,
    stale_reasons,
)
from .plan_views import Readiness, ReadinessItem

# --- the rules every Loop service shares ---------------------------------------------------------


def require_loop(repos: BoardRepositories, loop_id: str) -> LoopsRow:
    """The Loop, archived, cancelled and completed ones included, or ``404 loop_not_found``."""
    loop = repos.loops.get(loop_id)
    if loop is None:
        raise NotFound("Loop not found", code="loop_not_found")
    return loop


def check_version(loop: LoopsRow, expected: int) -> None:
    """A Loop mutation names the version it read; another one is ``409 version_conflict``."""
    if loop.version != expected:
        raise VersionConflict(
            "Loop was modified by another actor",
            details={"expected_version": expected, "current_version": loop.version},
        )


def ensure_writable(loop: LoopsRow) -> None:
    """Completed, cancelled and archived Loops are read-only (``409 loop_read_only``)."""
    if loop.completed_at is not None or loop.stage == "completed":
        raise Conflict(
            "This Loop is completed and read-only",
            code="loop_read_only",
            details={"loop_id": loop.id},
        )
    if loop.cancelled_at is not None or loop.stage == "cancelled":
        raise Conflict(
            "This Loop was cancelled",
            code="loop_read_only",
            details={"loop_id": loop.id},
        )
    if loop.archived_at is not None:
        raise Conflict(
            "This Loop is archived",
            code="loop_read_only",
            details={"loop_id": loop.id},
        )


def is_read_only(loop: LoopsRow) -> bool:
    """A completed, archived or cancelled Loop takes no writes but comments on its Tickets."""
    return (
        loop.completed_at is not None
        or loop.stage in {"completed", "cancelled"}
        or loop.archived_at is not None
        or loop.cancelled_at is not None
    )


def ticket_loop(repos: BoardRepositories, card_id: str) -> LoopsRow | None:
    """The Loop that owns a Ticket; None when the Ticket or the Loop does not exist."""
    card = repos.cards.get(card_id)
    return None if card is None else repos.loops.get(card.loop_id)


def after_completion(written_at: str, loop: LoopsRow | None) -> bool:
    """Whether text on a Loop's Ticket (a comment as it reads now: written, or edited, at
    ``written_at``) was written after the Loop was completed, so its history snapshot does not hold
    it as it reads. Both are ``utcnow`` text (UTC, whole seconds), which compares as the moment
    does; the very second of completion counts as before it."""
    return loop is not None and loop.completed_at is not None and written_at > loop.completed_at


def ensure_ticket_writable(repos: BoardRepositories, card_id: str) -> None:
    """A Ticket's checklists, attachments and discussions follow its Loop: a completed, archived
    or cancelled Loop refuses them (``409 loop_read_only``). A Ticket or Loop that does not exist
    passes; the caller answers its own 404. Comments do not follow it
    (``ensure_ticket_commentable``)."""
    loop = ticket_loop(repos, card_id)
    if loop is None:
        return
    if is_read_only(loop):
        raise Conflict(
            "This Loop is read-only", code="loop_read_only", details={"card_id": card_id}
        )


def ensure_ticket_commentable(repos: BoardRepositories, card_id: str) -> LoopsRow:
    """The Loop of a Ticket that takes a comment: any Ticket whose Loop exists, done or not, in a
    Loop that is open, completed, archived or cancelled, so a later Loop can point back at the work
    it replaced (AGENTS.md rule 11b). Only the board decides beyond that: the caller checks first
    that it is not archived. A Ticket or Loop that does not exist is ``404``."""
    loop = ticket_loop(repos, card_id)
    if loop is None:
        raise NotFound("Card not found")
    return loop


def ensure_execution_allowed(loop: LoopsRow) -> None:
    """Delivery work starts and completes only while the Loop executes an approved plan, or while
    a Loop without a plan holds Tickets (its stage is then ``ready`` or ``in_progress``)."""
    stage = loop.stage
    if stage in EXECUTION_STAGES:
        return
    code = (
        "plan_change_required" if stage in {"replanning", "roadmap_review"} else "approval_required"
    )
    raise Conflict(
        "Delivery work cannot start or complete in this Loop stage",
        code=code,
        details={"stage": stage, "loop_id": loop.id},
    )


def verified_close_allowed(workflow_mode: str) -> bool:
    """Whether accepting the implementation of a Loop with a plan may close it at once, verified
    without a QA cycle (``fasttrack_verified``): only on a Fasttrack board.
    ``LoopQaService.accept_implementation`` refuses it anywhere else, and a Loop summary offers
    the quick close by the same rule (``agent_tools_loops.can_quick_close``)."""
    return workflow_mode == "fasttrack"


def refresh_stage(repos: BoardRepositories, loop_id: str, *, now: str) -> str:
    """Compute the Loop's stage from its documents, approvals, plan and Tickets, and store it when
    it changed; returns the stage. The manual Tickets count without the archived ones."""
    loop = require_loop(repos, loop_id)
    documents = document_slots(repos.documents.current_or_approved(loop_id))
    approvals = latest_approvals(repos.approvals.newest_first(loop_id))
    stale = stale_reasons(documents, approvals)
    has_active_plan = repos.plans.active(loop_id) is not None
    tickets_done = repos.cards.completed_tickets(loop_id)
    manual = [card for card in repos.cards.manual(loop_id) if card.archived_at is None]
    stage = compute_stage(
        loop,
        documents,
        approvals,
        stale,
        has_active_plan=has_active_plan,
        tickets_done=tickets_done,
        manual_tickets=len(manual),
        manual_done=sum(1 for card in manual if card.completed_at is not None),
    )
    if stage != loop.stage:
        repos.loops.set_stage(loop_id, stage, now=now)
    return stage


def readiness_item(readiness: Readiness, card_id: str) -> ReadinessItem | None:
    """The planned Ticket behind ``card_id``, or None for a card outside the plan."""
    for item in readiness["items"]:
        if item["card_id"] == card_id:
            return item
    return None
