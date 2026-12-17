"""Loop ownership, lifecycle stage and machine-readable readiness.

A Loop owns its Kanban, planning documents, Phases and Tickets. A Board is a container of Loops
and its database remains the storage boundary. Every other Loop service takes its ownership
checks and stage computation from here so REST, the UI and WebMCP cannot disagree.

The rules are module functions over typed rows and the board repositories (``require_loop``,
``ensure_writable``, ``ensure_execution_allowed``, ``refresh_stage`` and the pure stage functions),
so ``CardService`` and the Loop workflow services share them; ``LoopService`` reaches the board
database only through the board unit of work, the registry only through ``LoopBoards`` and the
plan only through ``PlanViews``, and takes the clock and the id source as arguments, so every rule
here runs in a unit test without a database.

The stage rules live in ``loops_stage``, the Loop's JSON in ``loops_views`` and the shared rules
in ``loops_rules``; this module keeps ``LoopService`` and re-exports their names, so every caller
imports them from here.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol
from uuid import uuid4

from pydantic import JsonValue

from ..core.config import Settings
from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import Conflict, NotFound, ValidationFailure, VersionConflict
from ..db.generated.board import CardsRow, ListsRow, LoopsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.loops import LoopChanges
from ..schemas.loops import (
    DOCUMENT_KINDS,
    EXECUTION_POLICIES,
    BulkHumanConfirmation,
    HumanConfirmation,
    LoopCancel,
    LoopCreate,
    LoopUpdate,
)
from . import idempotency
from .activity import activity_entry
from .boards import board_default_execution_policy, board_status, board_workflow_mode
from .decision_requests import add_answer_comment, open_questions, with_asked_through
from .lists import BoardChecks
from .loop_identifiers import format_loop_key, loop_prefix
from .loops_rules import (
    after_completion,
    ensure_execution_allowed,
    ensure_ticket_commentable,
    ensure_ticket_writable,
    ensure_writable,
    is_read_only,
    readiness_item,
    refresh_stage,
    require_loop,
    ticket_loop,
    verified_close_allowed,
)
from .loops_stage import (
    ANALYSIS_KINDS,
    EXECUTION_STAGES,
    OPEN_STAGES,
    QA_OPEN_STATUSES,
    ROADMAP_KINDS,
    Approvals,
    DocumentEntry,
    DocumentSlot,
    DocumentSlots,
    DocumentState,
    StaleReasons,
    analysis_approved,
    analysis_ready_for_autopilot,
    compute_stage,
    document_entry,
    document_slots,
    document_state,
    latest_approvals,
    roadmap_approved,
    stale_reasons,
    without_plan,
)
from .loops_views import (
    LoopEntry,
    LoopFacts,
    LoopWarning,
    PlanSummary,
    Progress,
    QaSummary,
    board_loop_facts,
    loop_entry,
    loop_facts,
    loop_warnings,
    plan_summary,
    progress_entry,
    qa_summary,
)
from .plan_views import (
    LoopReadiness,
    PlanView,
    PlanViews,
    open_delivery,
    plan_blocks,
    unplanned_tickets,
)
from .ticket_completion import confirm_delivery, review_index
from .ticket_state import ensure_not_waiting

if TYPE_CHECKING:
    from .cards import CardEntry


# --- the service ---------------------------------------------------------------------------------


class LoopBoards(BoardChecks, Protocol):
    """What LoopService needs from BoardService: the board checks, and that a new Loop goes on a
    project board (the global board holds threads, never a Loop)."""

    def require_project_board(self, board_id: str, action: str) -> object: ...


class TicketReader(Protocol):
    """What LoopService needs from CardService: a Ticket as the API returns it."""

    def get(self, board_id: str, loop_id: str, card_id: str) -> CardEntry: ...


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid4())


TICKETS_CHANGED = "tickets_changed"


def _named_ticket(card: CardsRow) -> dict[str, object]:
    """A Ticket as a bulk confirmation names it: enough for a person to recognise it."""
    return {"id": card.id, "ticket_key": card.ticket_key, "title": card.title}


def _column_names(raw: str) -> list[JsonValue]:
    """The stored default column names, as iterating the decoded JSON always read them: a list's
    items, an object's keys, a string's characters; unreadable JSON or ``null`` names none, and a
    number raises the ``TypeError`` iterating it raised."""
    try:
        value: JsonValue = json.loads(raw)
    except ValueError:
        return []
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return list(value)
    if isinstance(value, str):
        return list(value)
    raise TypeError(f"'{type(value).__name__}' object is not iterable")


def effective_execution_policy(workflow_mode: str, execution_policy: str) -> str:
    """The Loop's policy in force right now: a Strict board always enforces ``gated``, even for a
    Loop created while the board was in Fasttrack mode."""
    if workflow_mode != "fasttrack":
        return "gated"
    return execution_policy if execution_policy in EXECUTION_POLICIES else "gated"


def _resolve_execution_policy(
    workflow_mode: str, default_execution_policy: str, requested: str | None
) -> tuple[str, bool]:
    """Policy for a new Loop and whether it differs from the board's default."""
    default_for_board = "gated" if workflow_mode != "fasttrack" else default_execution_policy
    if requested is None:
        return default_for_board, False
    if requested not in EXECUTION_POLICIES:
        raise ValidationFailure(
            "execution_policy must be one of " + ", ".join(EXECUTION_POLICIES),
            details={"execution_policy": requested, "allowed": list(EXECUTION_POLICIES)},
        )
    if workflow_mode != "fasttrack" and requested != "gated":
        raise ValidationFailure(
            "Strict boards only allow execution_policy 'gated'",
            details={"workflow_mode": workflow_mode, "execution_policy": requested},
        )
    return requested, requested != default_for_board


class LoopService:
    def __init__(
        self,
        settings: Settings,
        boards: LoopBoards,
        store: BoardUnitOfWork,
        *,
        plans: PlanViews,
        tickets: TicketReader,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
    ) -> None:
        self.settings = settings
        self.boards = boards
        self.store = store
        self.plans = plans
        self.tickets = tickets
        self._clock = clock
        self._new_id = new_id

    def _now(self) -> str:
        return iso_utc(self._clock())

    # --- reads -----------------------------------------------------------------------------------

    def list(
        self,
        board_id: str,
        *,
        include_completed: bool = False,
        stage: str | None = None,
        include_archived: bool = False,
    ) -> list[LoopEntry]:
        self.boards.require_row(board_id)
        if not self.store.exists(board_id):
            raise NotFound("Board database not found")
        with self.store.reader(board_id) as repos:
            loops = repos.loops.listing(
                include_archived=include_archived,
                include_completed=include_completed,
                stage=stage or None,
            )
            if not loops:
                return []
            facts = board_loop_facts(repos)
        return [loop_entry(board_id, loop, facts.get(loop.id, LoopFacts())) for loop in loops]

    def board_policy(self, board_id: str) -> tuple[str, str]:
        """The board's governance mode and default Loop execution policy."""
        row = self.boards.require_row(board_id)
        return board_workflow_mode(row), board_default_execution_policy(row)

    def board_active(self, board_id: str) -> bool:
        """Whether the board is in use (``active``), the only status a decision is taken in."""
        return board_status(self.boards.require_row(board_id)) == "active"

    def get(self, board_id: str, loop_id: str) -> LoopEntry:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return self.serialize(repos, board_id, require_loop(repos, loop_id))

    @staticmethod
    def serialize(repos: BoardRepositories, board_id: str, loop: LoopsRow) -> LoopEntry:
        return loop_entry(board_id, loop, loop_facts(repos, loop.id))

    def plan(self, board_id: str, loop_id: str) -> PlanView:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return self.plans.plan_view(repos, require_loop(repos, loop_id))

    def read_only(self, board_id: str, loop_id: str) -> bool:
        """Whether the Loop is completed, archived or cancelled: it takes no writes then but
        comments on its Tickets (AGENTS.md rule 11b)."""
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return is_read_only(require_loop(repos, loop_id))

    def readiness(self, board_id: str, loop_id: str) -> LoopReadiness:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            loop = require_loop(repos, loop_id)
            return {
                **self.plans.readiness(repos, loop),
                "unplanned": unplanned_tickets(repos, loop),
                "open_delivery": open_delivery(repos, loop),
            }

    # --- writes ----------------------------------------------------------------------------------

    def create(
        self,
        actor: ActorContext,
        board_id: str,
        payload: LoopCreate,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[LoopEntry | idempotency.JsonObject, bool]:
        """The new Loop and False, or the answer stored for a replayed key and True."""
        actor.require("loops:write")
        self.boards.ensure_active(board_id)
        self.boards.require_project_board(board_id, "new_loop")
        workflow_mode, default_policy = self.board_policy(board_id)
        execution_policy, non_default = _resolve_execution_policy(
            workflow_mode, default_policy, payload.execution_policy
        )
        if non_default:
            actor.require_human("Setting a Loop's execution policy")
        fingerprint = idempotency.request_fingerprint(
            {"op": "loop.create", "board_id": board_id, "payload": payload.model_dump()}
        )
        loop_id = self._new_id()
        now = self._now()
        with self.store.writer(board_id) as repos:
            if idempotency_key:
                stored = idempotency.stored_answer(
                    repos.idempotency,
                    actor_id=actor.actor_id,
                    key=idempotency_key,
                    fingerprint=fingerprint,
                    now=self._clock(),
                )
                if stored is not None:
                    return stored, True
            loop = self._create(
                repos,
                actor,
                board_id,
                loop_id,
                payload,
                now,
                execution_policy=execution_policy,
            )
            if idempotency_key:
                idempotency.remember(
                    repos.idempotency,
                    actor_id=actor.actor_id,
                    key=idempotency_key,
                    fingerprint=fingerprint,
                    answer=loop,
                    now=self._clock(),
                    ttl_seconds=self.settings.idempotency_ttl_seconds,
                )
        return loop, False

    def _create(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        payload: LoopCreate,
        now: str,
        *,
        execution_policy: str,
    ) -> LoopEntry:
        sequence = repos.loops.next_sequence()
        prefix = loop_prefix(payload.name)
        key = format_loop_key(prefix, sequence)
        repos.loops.add(
            LoopsRow(
                id=loop_id,
                name=payload.name,
                goal=payload.goal,
                sequence=sequence,
                key_prefix=prefix,
                key=key,
                stage="draft",
                version=1,
                current_plan_id=None,
                analysis_approval_id=None,
                roadmap_approval_id=None,
                implementation_approval_id=None,
                qa_approval_id=None,
                active_qa_cycle_id=None,
                history_id=None,
                created_by_actor_id=actor.actor_id,
                created_by_actor_type=actor.actor_type,
                created_by_name=actor.actor_name,
                created_at=now,
                updated_at=now,
                archived_at=None,
                cancelled_at=None,
                completed_at=None,
                stops_json=None,
                work_instruction_json=None,
                execution_policy=execution_policy,
            )
        )
        names = payload.column_names or self._default_columns(repos)
        if not names:
            names = list(self.settings.list_names)
        # The column named Review is where finished work is reviewed and may be sent back.
        review = review_index(names)
        for index, name in enumerate(names):
            repos.lists.add(
                ListsRow(
                    id=self._new_id(),
                    name=name,
                    position=(index + 1) * 1024,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    loop_id=loop_id,
                    is_review=1 if index == review else 0,
                )
            )
        self._log(
            repos,
            actor,
            "loop.created",
            "loop",
            loop_id,
            {"name": payload.name, "key": key, "columns": names},
        )
        return self.serialize(repos, board_id, require_loop(repos, loop_id))

    @staticmethod
    def _default_columns(repos: BoardRepositories) -> list[str]:
        """The board's default columns for a new Loop; blank names are left out."""
        row = repos.loop_defaults.get()
        names = _column_names(row.column_names_json) if row is not None else []
        return [str(name) for name in names if str(name).strip()]

    def update(
        self, actor: ActorContext, board_id: str, loop_id: str, payload: LoopUpdate
    ) -> LoopEntry:
        actor.require("loops:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            existing = require_loop(repos, loop_id)
            ensure_writable(existing)
            _check_version(existing, payload.version)
            changes: LoopChanges = {}
            logged: dict[str, object] = {}
            if payload.name is not None and payload.name != existing.name:
                changes["name"] = payload.name
                logged["name"] = {"before": existing.name, "after": payload.name}
            if payload.goal is not None and payload.goal != existing.goal:
                changes["goal"] = payload.goal
                logged["goal"] = {"changed": True}
            if (
                payload.execution_policy is not None
                and payload.execution_policy != existing.execution_policy
            ):
                actor.require_human("Changing a Loop's execution policy")
                workflow_mode, _ = self.board_policy(board_id)
                if workflow_mode != "fasttrack" and payload.execution_policy != "gated":
                    raise ValidationFailure(
                        "Strict boards only allow execution_policy 'gated'",
                        details={
                            "workflow_mode": workflow_mode,
                            "execution_policy": payload.execution_policy,
                        },
                    )
                changes["execution_policy"] = payload.execution_policy
                logged["execution_policy"] = {
                    "before": existing.execution_policy,
                    "after": payload.execution_policy,
                }
            if changes:
                changes["version"] = existing.version + 1
                changes["updated_at"] = self._now()
                repos.loops.update(loop_id, changes)
                self._log(repos, actor, "loop.updated", "loop", loop_id, logged)
                refresh_stage(repos, loop_id, now=self._now())
            return self.serialize(repos, board_id, require_loop(repos, loop_id))

    def cancel(
        self, actor: ActorContext, board_id: str, loop_id: str, payload: LoopCancel
    ) -> LoopEntry:
        actor.require_human("Cancelling a Loop")
        actor.require("loops:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            existing = require_loop(repos, loop_id)
            ensure_writable(existing)
            _check_version(existing, payload.version)
            repos.loops.cancel(loop_id, now=self._now())
            self._log(repos, actor, "loop.cancelled", "loop", loop_id, {"reason": payload.reason})
            return self.serialize(repos, board_id, require_loop(repos, loop_id))

    def archive(self, actor: ActorContext, board_id: str, loop_id: str) -> LoopEntry:
        actor.require("loops:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            existing = require_loop(repos, loop_id)
            if existing.archived_at is None:
                repos.loops.archive(loop_id, now=self._now())
                self._log(repos, actor, "loop.archived", "loop", loop_id)
            return self.serialize(repos, board_id, require_loop(repos, loop_id))

    def confirm_human_ticket(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        card_id: str,
        payload: HumanConfirmation,
    ) -> CardEntry:
        """A human confirms that a human-only Ticket was performed, in Tralala or in the editor
        through a key with the right (AGENTS.md rule 11a)."""
        actor.require_person_or_editor_decision("Confirming a human-only Ticket")
        actor.require("cards:write")
        board = self.boards.ensure_active(board_id)
        actor.require_decision_board(
            "Confirming a human-only Ticket", workflow_mode=board_workflow_mode(board)
        )
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            card = repos.cards.get(card_id)
            if card is None or card.loop_id != loop_id:
                raise NotFound("Ticket not found")
            if card.version != payload.version:
                raise VersionConflict(
                    "Ticket was modified by another actor",
                    details={
                        "expected_version": payload.version,
                        "current_version": card.version,
                    },
                )
            if card.required_actor != "human":
                raise ValidationFailure(
                    "This Ticket does not require a human action",
                    details={"ticket_id": card_id},
                )
            ensure_execution_allowed(loop)
            ensure_not_waiting(card)
            item = readiness_item(self.plans.readiness(repos, loop), card_id)
            # Held up only by other unconfirmed human-only Tickets, it may be confirmed as any
            # Ticket awaiting confirmation may be completed (``plan_blocks``).
            if item is not None and plan_blocks(item):
                raise Conflict(
                    "This human action is not available yet",
                    code="ticket_blocked",
                    details={"blockers": item["blockers"]},
                )
            # A coding session's open question about this confirmation is answered by it: the
            # history row names the keys and the Ticket gets one comment by the person.
            now = self._now()
            through = open_questions(
                repos, loop_id=loop_id, decision="confirmation", card_id=card_id, now=now
            )
            confirm_delivery(repos, card, actor.actor_id, now)
            self._log(
                repos,
                actor,
                "card.human_confirmed",
                "card",
                card_id,
                with_asked_through(
                    {"note": payload.note, "ticket_key": card.ticket_key}, through, actor
                ),
            )
            add_answer_comment(
                repos, actor, card_id, "confirmation", through, new_id=self._new_id, now=now
            )
            refresh_stage(repos, loop_id, now=self._now())
        return self.tickets.get(board_id, loop_id, card_id)

    def confirm_all_ready_human_tickets(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        payload: BulkHumanConfirmation | None = None,
    ) -> dict[str, object]:
        """Atomically confirm every ready, unblocked, non-waiting human-only Ticket in the Loop.
        QA tasks (``kind == "qa"``) are excluded. Idempotent when none are ready.

        With ``card_ids`` only the Tickets named are confirmed, as a decision applies to what the
        person saw: an open Ticket of a person's that is not named is left and reported
        (``not_named``), and an id that is no longer one (completed since, or never one) refuses
        the whole call (``409 tickets_changed`` with the current list). With ``versions`` a named
        Ticket whose version is another one now refuses it the same way (``changed``), as the
        single confirmation is bound to the Ticket's version. A decision through a Fasttrack key
        must name both, because the server cannot see what the person was shown."""
        actor.require_person_or_fasttrack_decision("Confirming human-only Tickets")
        actor.require("cards:write")
        board = self.boards.ensure_active(board_id)
        actor.require_person_or_fasttrack_decision(
            "Confirming human-only Tickets", workflow_mode=board_workflow_mode(board)
        )
        body = payload or BulkHumanConfirmation()
        named = None if body.card_ids is None else set(body.card_ids)
        if named is None and actor.through_fasttrack_key:
            raise ValidationFailure(
                "A decision through a Fasttrack key names the Tickets the person saw",
                details={"field": "card_ids"},
            )
        # The version of each named Ticket as it was shown. An id without one compares unequal
        # below, so a key cannot leave a Ticket's version out.
        shown = body.versions
        if shown is None and actor.through_fasttrack_key:
            raise ValidationFailure(
                "A decision through a Fasttrack key names the version of each Ticket the person "
                "saw",
                details={"field": "versions"},
            )
        if shown is not None and named is None:
            raise ValidationFailure(
                "versions belongs to the Tickets named in card_ids",
                details={"field": "card_ids"},
            )
        confirmed: list[dict[str, object]] = []
        blocked: list[dict[str, object]] = []
        not_named: list[dict[str, object]] = []
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            ensure_execution_allowed(loop)
            candidates = [
                card
                for card in repos.archive.tickets(loop_id)
                if card.required_actor == "human"
                and card.kind != "qa"
                and card.completed_at is None
                and card.archived_at is None
            ]
            if named is not None:
                gone = sorted(named - {card.id for card in candidates})
                if gone:
                    raise Conflict(
                        "The Tickets that wait for a person's confirmation have changed since "
                        "you saw them",
                        code=TICKETS_CHANGED,
                        details={
                            "not_open": gone,
                            "open": [_named_ticket(card) for card in candidates],
                        },
                    )
                # Every open one, named or not: what the person is shown when the call is refused.
                open_now = [_named_ticket(card) for card in candidates]
                not_named = [_named_ticket(card) for card in candidates if card.id not in named]
                candidates = [card for card in candidates if card.id in named]
                if shown is not None:
                    changed = [card for card in candidates if shown.get(card.id) != card.version]
                    if changed:
                        raise Conflict(
                            "A Ticket that waits for a person's confirmation has changed since "
                            "you saw it",
                            code=TICKETS_CHANGED,
                            details={
                                "changed": [
                                    {**_named_ticket(card), "version": card.version}
                                    for card in changed
                                ],
                                "open": open_now,
                            },
                        )
            readiness = self.plans.readiness(repos, loop)
            now = self._now()
            for card in candidates:
                if card.waiting_for != "nothing":
                    blocked.append(
                        {
                            "id": card.id,
                            "ticket_key": card.ticket_key,
                            "title": card.title,
                            "reason": "waiting_for_input",
                            "blockers": [
                                {
                                    "type": "wait",
                                    "id": card.id,
                                    "reason": card.waiting_reason or card.waiting_for,
                                }
                            ],
                        }
                    )
                    continue
                item = readiness_item(readiness, card.id)
                if item is not None and plan_blocks(item):
                    blocked.append(
                        {
                            "id": card.id,
                            "ticket_key": card.ticket_key,
                            "title": card.title,
                            "reason": "ticket_blocked",
                            "blockers": [dict(blocker) for blocker in item["blockers"]],
                        }
                    )
                    continue
                through = open_questions(
                    repos, loop_id=loop_id, decision="confirmation", card_id=card.id, now=now
                )
                confirm_delivery(repos, card, actor.actor_id, now)
                self._log(
                    repos,
                    actor,
                    "card.human_confirmed",
                    "card",
                    card.id,
                    with_asked_through(
                        {"note": body.note, "ticket_key": card.ticket_key, "bulk": True},
                        through,
                        actor,
                    ),
                )
                add_answer_comment(
                    repos, actor, card.id, "confirmation", through, new_id=self._new_id, now=now
                )
                confirmed.append(
                    {
                        "id": card.id,
                        "ticket_key": card.ticket_key,
                        "title": card.title,
                    }
                )
            if confirmed:
                self._log(
                    repos,
                    actor,
                    "loop.human_tickets_bulk_confirmed",
                    "loop",
                    loop_id,
                    with_asked_through(
                        {
                            "count": len(confirmed),
                            "ticket_keys": [
                                str(entry["ticket_key"] or entry["id"]) for entry in confirmed
                            ],
                        },
                        (),
                        actor,
                    ),
                )
                refresh_stage(repos, loop_id, now=now)
        return {
            "confirmed_count": len(confirmed),
            "confirmed": confirmed,
            "blocked": blocked,
            "not_named": not_named,
        }

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        action: str,
        entity_type: str,
        entity_id: str,
        changes: Mapping[str, object] | None = None,
    ) -> None:
        repos.activity.add(
            activity_entry(
                actor,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                changes=changes,
                entry_id=self._new_id(),
                timestamp=self._now(),
            )
        )


def _check_version(loop: LoopsRow, expected: int) -> None:
    if loop.version != expected:
        raise VersionConflict(
            "Loop was modified by another actor",
            details={"expected_version": expected, "current_version": loop.version},
        )


__all__ = [
    "ANALYSIS_KINDS",
    "DOCUMENT_KINDS",
    "EXECUTION_STAGES",
    "OPEN_STAGES",
    "QA_OPEN_STATUSES",
    "ROADMAP_KINDS",
    "Approvals",
    "DocumentEntry",
    "DocumentSlot",
    "DocumentSlots",
    "DocumentState",
    "LoopEntry",
    "LoopFacts",
    "LoopService",
    "LoopWarning",
    "PlanSummary",
    "Progress",
    "QaSummary",
    "StaleReasons",
    "TicketReader",
    "after_completion",
    "analysis_approved",
    "analysis_ready_for_autopilot",
    "board_loop_facts",
    "compute_stage",
    "document_entry",
    "document_slots",
    "document_state",
    "effective_execution_policy",
    "ensure_execution_allowed",
    "ensure_ticket_commentable",
    "ensure_ticket_writable",
    "ensure_writable",
    "is_read_only",
    "latest_approvals",
    "loop_entry",
    "loop_facts",
    "loop_warnings",
    "plan_summary",
    "progress_entry",
    "qa_summary",
    "readiness_item",
    "refresh_stage",
    "require_loop",
    "roadmap_approved",
    "stale_reasons",
    "ticket_loop",
    "verified_close_allowed",
    "without_plan",
]
