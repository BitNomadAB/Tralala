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

The stage rules live in ``loops_stage``, the Loop's JSON in ``loops_views``, the shared rules in
``loops_rules``, the execution policy in ``loops_policy``, writing a new Loop in ``loops_creation``,
confirming a person's Tickets in ``loops_confirmations`` and what the service needs from the others
in ``loops_collaborators``; this module keeps ``LoopService`` and re-exports their names, so every
caller imports them from here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from ..core.config import Settings
from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import NotFound
from ..core.identifiers import new_uuid
from ..db.generated.board import LoopsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.loops import LoopChanges
from ..schemas.loop_plans import BulkHumanConfirmation, HumanConfirmation
from ..schemas.loops import DOCUMENT_KINDS, LoopCancel, LoopCreate, LoopUpdate
from . import idempotency
from .activity import activity_entry
from .boards_settings import board_default_execution_policy, board_workflow_mode
from .boards_status import board_status
from .decision_requests import add_answer_comment, open_questions, with_asked_through
from .loops_collaborators import LoopBoards, TicketReader
from .loops_confirmations import (
    blocked_entry,
    bulk_changes,
    check_available,
    confirmable_ticket,
    named_ticket,
    only_named,
    open_human_tickets,
    what_is_named,
)
from .loops_creation import NewLoop, add_loop
from .loops_policy import (
    check_policy_on_board,
    effective_execution_policy,
    resolve_execution_policy,
)
from .loops_rules import (
    after_completion,
    check_version,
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
from .plan_views import LoopReadiness, PlanView, PlanViews, open_delivery, unplanned_tickets
from .ticket_completion import confirm_delivery
from .ticket_state import ensure_not_waiting

if TYPE_CHECKING:
    from .cards import CardEntry


class LoopService:
    def __init__(
        self,
        settings: Settings,
        boards: LoopBoards,
        store: BoardUnitOfWork,
        *,
        plans: PlanViews,
        tickets: TicketReader,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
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

    def get(self, board_id: str, *, loop_id: str) -> LoopEntry:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return self.serialize(repos, board_id, require_loop(repos, loop_id))

    @staticmethod
    def serialize(repos: BoardRepositories, board_id: str, loop: LoopsRow) -> LoopEntry:
        return loop_entry(board_id, loop, loop_facts(repos, loop.id))

    def plan(self, board_id: str, *, loop_id: str) -> PlanView:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return self.plans.plan_view(repos, require_loop(repos, loop_id))

    def read_only(self, board_id: str, *, loop_id: str) -> bool:
        """Whether the Loop is completed, archived or cancelled: it takes no writes then but
        comments on its Tickets (AGENTS.md rule 11b)."""
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return is_read_only(require_loop(repos, loop_id))

    def readiness(self, board_id: str, *, loop_id: str) -> LoopReadiness:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            loop = require_loop(repos, loop_id)
            return {
                **self.plans.readiness(repos, loop),
                "unplanned": unplanned_tickets(repos, loop),
                "open_delivery": open_delivery(repos, loop),
            }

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
        execution_policy, non_default = resolve_execution_policy(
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
            new = NewLoop(loop_id, payload, now, execution_policy)
            added = add_loop(
                repos, actor, new, fallback_columns=self.settings.list_names, new_id=self._new_id
            )
            self._log(
                repos,
                actor,
                "loop.created",
                "loop",
                loop_id,
                {"name": payload.name, "key": added.key, "columns": added.columns},
            )
            loop = self.serialize(repos, board_id, require_loop(repos, loop_id))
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

    def update(
        self, actor: ActorContext, board_id: str, *, loop_id: str, payload: LoopUpdate
    ) -> LoopEntry:
        actor.require("loops:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            existing = require_loop(repos, loop_id)
            ensure_writable(existing)
            check_version(existing, payload.version)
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
                check_policy_on_board(workflow_mode, payload.execution_policy)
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
        self, actor: ActorContext, board_id: str, *, loop_id: str, payload: LoopCancel
    ) -> LoopEntry:
        actor.require_human("Cancelling a Loop")
        actor.require("loops:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            existing = require_loop(repos, loop_id)
            ensure_writable(existing)
            check_version(existing, payload.version)
            repos.loops.cancel(loop_id, now=self._now())
            self._log(repos, actor, "loop.cancelled", "loop", loop_id, {"reason": payload.reason})
            return self.serialize(repos, board_id, require_loop(repos, loop_id))

    def archive(self, actor: ActorContext, board_id: str, *, loop_id: str) -> LoopEntry:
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
        *,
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
            card = confirmable_ticket(
                repos, loop_id=loop_id, card_id=card_id, version=payload.version
            )
            ensure_execution_allowed(loop)
            ensure_not_waiting(card)
            check_available(self.plans.readiness(repos, loop), card_id)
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
        return self.tickets.get(board_id, loop_id=loop_id, card_id=card_id)

    def confirm_all_ready_human_tickets(
        self,
        actor: ActorContext,
        board_id: str,
        *,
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
        named = what_is_named(actor, body)
        confirmed: list[dict[str, object]] = []
        blocked: list[dict[str, object]] = []
        not_named: list[dict[str, object]] = []
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            ensure_execution_allowed(loop)
            candidates = open_human_tickets(repos, loop_id)
            if named.card_ids is not None:
                candidates, not_named = only_named(candidates, named.card_ids, named.versions)
            readiness = self.plans.readiness(repos, loop)
            now = self._now()
            for card in candidates:
                left = blocked_entry(card, readiness)
                if left is not None:
                    blocked.append(left)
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
                confirmed.append(named_ticket(card))
            if confirmed:
                self._log(
                    repos,
                    actor,
                    "loop.human_tickets_bulk_confirmed",
                    "loop",
                    loop_id,
                    with_asked_through(bulk_changes(confirmed), (), actor),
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
    "check_version",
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
