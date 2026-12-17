"""A person's decision on a scope: approving it, requesting changes, or resetting it.

A decision binds to the exact revisions of its scope and their hashes. Approving a RoadMap publishes
the plan its revision registered; a reset supersedes the approval and replaces both documents of the
scope with an empty draft. Authorization stays with ``LoopDocumentService``: these functions run
inside its unit of work, with its clock and id source.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc
from ..core.errors import Conflict, ValidationFailure
from ..db.generated.board import LoopApprovalsRow, LoopDocumentsRow
from ..repositories.board import BoardRepositories
from ..repositories.loops import ApprovalColumn
from ..schemas.loop_documents import ApprovalRequest, ScopeResetRequest
from .decision_outcomes import AskedDecision
from .decision_requests import open_questions, with_asked_through
from .loop_documents_revisions import (
    current_id,
    invalidate_downstream,
    log_loop_activity,
    write_revision,
)
from .loop_documents_views import ResetResult, Review, review_entry
from .loop_plans import LoopPlanService
from .loops import (
    DocumentSlots,
    check_version,
    document_slots,
    ensure_writable,
    latest_approvals,
    refresh_stage,
    require_loop,
)

ANALYSIS_SCOPE_KINDS = ("info", "analysis_ai", "analysis")
ROADMAP_SCOPE_KINDS = ("info", "analysis_ai", "analysis", "roadmap_ai", "roadmap")
REVIEW_SCOPES = ("analysis", "roadmap")
REVISIONS_REQUIRED = "revisions_required"


def expected_revisions(documents: DocumentSlots, scope: str) -> dict[str, str]:
    """The current revision of every kind the scope's decision binds to."""
    kinds = ANALYSIS_SCOPE_KINDS if scope == "analysis" else ROADMAP_SCOPE_KINDS
    expected: dict[str, str] = {}
    for kind in kinds:
        current = documents[kind].current
        if current is None:
            raise Conflict(
                f"{kind.replace('_', ' ').title()} is missing",
                code="document_stale",
                details={"missing": kind},
            )
        expected[kind] = current.id
    return expected


def registered_plan(roadmap_ai: LoopDocumentsRow) -> str:
    """The plan a RoadMap revision registered (its provenance names it), or ``409
    plan_change_required``. Provenance that is not a JSON object raises the ``AttributeError``
    reading a key from it always raised; a plan id that is not text names no plan."""
    provenance: JsonValue = json.loads(roadmap_ai.provenance_json or "{}")
    if not isinstance(provenance, dict):
        raise AttributeError(f"the provenance is a {type(provenance).__name__}")  # noqa: TRY004
    plan_id = provenance.get("plan_id")
    if not plan_id or not isinstance(plan_id, str):
        raise Conflict("The RoadMap revision has no registered plan", code="plan_change_required")
    return plan_id


def _has_text(row: LoopDocumentsRow | None) -> bool:
    return row is not None and bool(row.content.strip())


def _content_hash(row: LoopDocumentsRow | None) -> str | None:
    return row.content_hash if row else None


@dataclass(frozen=True, slots=True)
class Stamps:
    """The clock and the id source a decision writes with: the service's own."""

    clock: Clock
    new_id: Callable[[], str]


@dataclass(frozen=True, slots=True)
class ScopeReview:
    """A person's review of a Loop's scope: approving it or requesting changes."""

    loop_id: str
    scope: str
    payload: ApprovalRequest


@dataclass(frozen=True, slots=True)
class ScopeReset:
    """A person's reset of a Loop's scope."""

    loop_id: str
    scope: str
    payload: ScopeResetRequest


def record_review(
    repos: BoardRepositories,
    actor: ActorContext,
    review: ScopeReview,
    *,
    plans: LoopPlanService,
    stamps: Stamps,
) -> Review:
    loop_id, scope, payload = review.loop_id, review.scope, review.payload
    clock, new_id = stamps.clock, stamps.new_id
    loop = require_loop(repos, loop_id)
    ensure_writable(loop)
    check_version(loop, payload.version)
    _refuse_while_the_brief_is_written(repos, loop_id, scope)
    documents = document_slots(repos.documents.current_or_approved(loop_id))
    expected = expected_revisions(documents, scope)
    _refuse_empty_documents(documents, expected)
    _check_reviewed_revisions(payload, expected)
    # A question a coding session asked about this review is answered by it: the history row says
    # so (``asked_through``); the approval and its revisions_json stay exactly as they were.
    asked: AskedDecision = "analysis" if scope == "analysis" else "roadmap"
    through = open_questions(
        repos, loop_id=loop_id, decision=asked, card_id=None, now=iso_utc(clock())
    )
    approval_id = record_approval(
        repos,
        clock=clock,
        new_id=new_id,
        loop_id=loop_id,
        scope=scope,
        decision=payload.decision,
        actor=actor,
        revisions=expected,
        documents=documents,
        loop_version=loop.version,
        feedback=payload.feedback,
    )
    reviewed = [kind for kind in expected if kind != "info"]
    if payload.decision == "approved":
        for kind in reviewed:
            repos.documents.approve(expected[kind])
        column: ApprovalColumn = (
            "analysis_approval_id" if scope == "analysis" else "roadmap_approval_id"
        )
        repos.loops.set_approval(loop_id, column, approval_id, now=iso_utc(clock()))
        roadmap_ai = documents["roadmap_ai"].current
        if scope == "roadmap" and roadmap_ai is not None:
            plan_id = registered_plan(roadmap_ai)
            plans.publish(repos, loop, plan_id, actor, approval_id=approval_id)
    else:
        for kind in reviewed:
            repos.documents.request_changes(expected[kind])
    log_loop_activity(
        repos,
        actor,
        f"loop.{scope}_reviewed",
        loop_id,
        with_asked_through(
            {"decision": payload.decision, "approval_id": approval_id}, through, actor
        ),
        clock=clock,
        new_id=new_id,
    )
    refresh_stage(repos, loop_id, now=iso_utc(clock()))
    approval = repos.approvals.get(approval_id)
    if approval is None:  # pragma: no cover - written above, in this transaction
        raise RuntimeError("the approval just recorded is missing")
    return review_entry(approval)


def _refuse_while_the_brief_is_written(
    repos: BoardRepositories, loop_id: str, scope: str
) -> None:
    """``409 generation_in_progress`` while a board agent writes the scope's brief for people."""
    purpose = f"{scope}_human"
    writing = repos.generation_runs.active(loop_id, purpose)
    if writing is not None:
        # The text a person would approve is about to be replaced by the brief written for them.
        what = "analysis" if scope == "analysis" else "RoadMap"
        raise Conflict(
            f"A board agent is writing the {what} for people; approve it when the run has ended",
            code="generation_in_progress",
            details={"purpose": purpose, "run_id": writing.id},
        )


def _refuse_empty_documents(documents: DocumentSlots, expected: Mapping[str, str]) -> None:
    """``409 document_empty`` for a reviewed document of the scope, beyond Info, without text."""
    for kind in expected:
        current = documents[kind].current
        blank = current is not None and not (current.content or "").strip()
        if kind != "info" and blank:
            # Text can be withdrawn or cleared; saying "approved" to nothing would let
            # delivery start from an empty document.
            raise Conflict(
                "There is nothing to approve; generate the document first",
                code="document_empty",
                details={"kind": kind},
            )


def _check_reviewed_revisions(payload: ApprovalRequest, expected: Mapping[str, str]) -> None:
    """The revisions a review names are the scope's current ones, and an approval names every
    one of them."""
    if payload.decision == "approved":
        # An approval is of text somebody read: it names the revision of every document of its
        # scope, so it can never land on whatever happens to be current (AGENTS.md rule 11a).
        unnamed = [kind for kind in expected if kind not in payload.revisions]
        if unnamed:
            raise ValidationFailure(
                "An approval names the revision of every document it approves",
                code=REVISIONS_REQUIRED,
                details={"field": "revisions", "missing": unnamed},
            )
    if payload.revisions:
        for kind, revision_id in payload.revisions.items():
            if kind not in expected:
                raise ValidationFailure(
                    "Review references a document outside its scope",
                    details={"kind": kind},
                )
            if expected[kind] != revision_id:
                raise Conflict(
                    "The document changed after you reviewed it",
                    code="document_stale",
                    details={"kind": kind, "expected": expected[kind]},
                )


def reset_scope(
    repos: BoardRepositories,
    actor: ActorContext,
    reset: ScopeReset,
    *,
    plans: LoopPlanService,
    stamps: Stamps,
) -> ResetResult:
    loop_id, scope, payload = reset.loop_id, reset.scope, reset.payload
    clock, new_id = stamps.clock, stamps.new_id
    loop = require_loop(repos, loop_id)
    ensure_writable(loop)
    check_version(loop, payload.version)
    approval = latest_approvals(repos.approvals.newest_first(loop_id)).get(scope)
    approved = approval is not None and approval.decision == "approved"
    documents = document_slots(repos.documents.current_or_approved(loop_id))
    technical_kind, human_kind = _scope_kinds(scope)
    _refuse_nothing_to_reset(repos, reset, documents, approved=approved)
    approval_id = approval.id if approved and approval else None
    now = iso_utc(clock())
    if approval_id:
        repos.approvals.supersede(approval_id, now=now)
    provenance = {"reset_by": actor.actor_id, "reset_approval_id": approval_id}
    inputs = _reset_inputs(documents, scope)
    technical = write_revision(
        repos,
        clock=clock,
        new_id=new_id,
        loop_id=loop_id,
        kind=technical_kind,
        content="",
        payload=None,
        actor=actor,
        status="draft",
        sources=inputs,
        provenance=provenance,
    )
    write_revision(
        repos,
        clock=clock,
        new_id=new_id,
        loop_id=loop_id,
        kind=human_kind,
        content="",
        payload=None,
        actor=actor,
        status="draft",
        sources={technical_kind: technical.id},
        provenance=provenance,
    )
    cleared = [technical_kind, human_kind]
    changes: dict[str, object] = {"approval_id": approval_id, "cleared": cleared}
    if scope == "roadmap":
        _withdraw_plan(repos, plans, loop_id, changes)
    invalidate_downstream(
        repos, loop_id, "analysis" if scope == "analysis" else "roadmap_ai", clock=clock
    )
    repos.loops.bump_version(loop_id, now=now)
    log_loop_activity(
        repos,
        actor,
        f"loop.{scope}_reset",
        loop_id,
        changes,
        clock=clock,
        new_id=new_id,
    )
    refresh_stage(repos, loop_id, now=iso_utc(clock()))
    return {
        "scope": scope,
        "approval_id": approval_id,
        "cleared": cleared,
        "version": require_loop(repos, loop_id).version,
    }


def _scope_kinds(scope: str) -> tuple[str, str]:
    """The technical and the human document kind of a scope."""
    return ("analysis_ai", "analysis") if scope == "analysis" else ("roadmap_ai", "roadmap")


def _refuse_nothing_to_reset(
    repos: BoardRepositories, reset: ScopeReset, documents: DocumentSlots, *, approved: bool
) -> None:
    """``409 nothing_to_reset`` when the scope has no text, no approval and no plan in force."""
    technical_kind, human_kind = _scope_kinds(reset.scope)
    has_text = _has_text(documents[technical_kind].current) or _has_text(
        documents[human_kind].current
    )
    # A RoadMap whose documents are already empty can still have a plan in force on the Kanban.
    plan_in_force = reset.scope == "roadmap" and repos.plans.active(reset.loop_id) is not None
    if not has_text and not approved and not plan_in_force:
        raise Conflict(
            "There is nothing to reset in this scope",
            code="nothing_to_reset",
            details={"scope": reset.scope},
        )


def _reset_inputs(documents: DocumentSlots, scope: str) -> dict[str, str | None]:
    """The inputs the cleared revisions chain to, so the scope reads as an ordinary draft rather
    than as stale text that was left behind."""
    if scope == "analysis":
        return {"info": current_id(documents, "info")}
    return {
        "info": current_id(documents, "info"),
        "analysis_ai": current_id(documents, "analysis_ai"),
        "analysis": current_id(documents, "analysis"),
    }


def _withdraw_plan(
    repos: BoardRepositories, plans: LoopPlanService, loop_id: str, changes: dict[str, object]
) -> None:
    """The RoadMap is the plan: resetting it takes the plan's Tickets off the Kanban, and the
    activity names the ones removed and archived."""
    withdrawal = plans.withdraw(repos, loop_id)
    if withdrawal["removed"] or withdrawal["archived"]:
        changes["removed"] = [entry["key"] for entry in withdrawal["removed"]]
        changes["archived"] = [entry["key"] for entry in withdrawal["archived"]]


def record_approval(  # noqa: PLR0913 - the approval row's columns, each named by its caller
    repos: BoardRepositories,
    *,
    clock: Clock,
    new_id: Callable[[], str],
    loop_id: str,
    scope: str,
    decision: str,
    actor: ActorContext,
    revisions: dict[str, str],
    documents: DocumentSlots,
    loop_version: int,
    feedback: str,
    extra_hashes: Mapping[str, str] | None = None,
) -> str:
    """The decision, bound to the exact revisions and their hashes; it supersedes the scope's
    earlier decisions."""
    approval_id = new_id()
    hashes: dict[str, str | None] = {
        kind: _content_hash(documents[kind].current) for kind in revisions
    }
    if extra_hashes:
        hashes.update(extra_hashes)
    repos.approvals.add(
        LoopApprovalsRow(
            id=approval_id,
            loop_id=loop_id,
            scope=scope,
            decision=decision,
            reviewer_actor_id=actor.actor_id,
            reviewer_name=actor.actor_name,
            feedback=feedback,
            revisions_json=json.dumps(revisions),
            source_hashes_json=json.dumps(hashes),
            loop_version=loop_version,
            superseded_at=None,
            created_at=iso_utc(clock()),
        )
    )
    repos.approvals.supersede_others(loop_id, scope, keep=approval_id, now=iso_utc(clock()))
    return approval_id


__all__ = [
    "ANALYSIS_SCOPE_KINDS",
    "REVIEW_SCOPES",
    "ROADMAP_SCOPE_KINDS",
    "ScopeReset",
    "ScopeReview",
    "Stamps",
    "expected_revisions",
    "record_approval",
    "record_review",
    "registered_plan",
    "reset_scope",
]
