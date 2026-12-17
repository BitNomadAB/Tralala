"""Tickets: Loop-scoped cards with version checks, readiness and human gates.

A Ticket is the existing card resource, extended with Loop ownership, a stable key, its Phase and
its approved work definition. Completion stays explicit through ``completed_at``; a column name
never marks work done, and every completion transition runs through the same readiness rules an
agent's start request would face.

The service reaches the board database only through the board unit of work, the registry (to
check an assignee) only through the registry unit of work, the board's registry row through
``BoardChecks`` and the plan through ``PlanViews``; the clock and the id source are passed in, so
every rule here runs in a unit test without a database.

A key (an issued API token, which is an actor of its own) reports before it takes another Ticket:
``move`` refuses it a Ticket while another Ticket it took has no comment, wait or completion from it
since (``409 report_required``, naming them). Moving that same Ticket, or putting a Ticket back in
the Loop's first column, is never refused, and neither is a person or an internal role agent, which
has no credential. ``unreported`` is the same read for the worker tools. Every Ticket the service
answers carries ``unreported_since``, read for all of them at once, so the board marks a Ticket a
key took and has not reported on, the last one of a working session included.

The JSON shapes live in ``cards_views``, the inserting and editing writes in ``cards_writes``, the
answers' reads in ``cards_reads``, what the plan holds a write to in ``cards_plan_scope`` and the
rules of a move in ``cards_moves``; this module keeps the service, its completion guard, and
re-exports what callers import from it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from ..core.config import Settings
from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc, parse_due_filter, utc_moment
from ..core.errors import Conflict, NotFound
from ..core.identifiers import new_uuid
from ..db.generated.board import CardsRow, LoopsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.cards import CardQuery
from ..repositories.registry import RegistryUnitOfWork
from ..schemas.cards import BulkCardCreate, CardCreate, CardMove, CardUpdate
from . import idempotency
from .boards_status import board_status
from .cards_bulk import check_bulk_size, failure_recorded
from .cards_moves import (
    REPORT_MEANS,
    REPORT_REQUIRED_CODE,
    move_target,
    owes_reports,
    require_reports,
)
from .cards_plan_scope import PLAN_CHANGE_CODE, guard_plan_scope, loop_taking_new_work
from .cards_reads import AnsweredOn, board_tickets, ticket_entries
from .cards_views import (
    BoardTicketEntry,
    BulkFailure,
    BulkResult,
    CardEntry,
    CardRecord,
    UnreportedEntry,
    card_entry,
    card_record,
    card_sort,
    unreported_entry,
)
from .cards_writes import (
    NEW_LABEL_COLOR,
    apply_update,
    card_position,
    check_version,
    insert_card,
    log_card,
    require_writable,
    ticket_in_loop,
)
from .lists import BoardChecks
from .loops import ensure_execution_allowed, readiness_item, refresh_stage, require_loop
from .plan_views import PlanViews, ReadinessItem, plan_blocks
from .ticket_state import ensure_not_waiting

__all__ = [
    "NEW_LABEL_COLOR",
    "PLAN_CHANGE_CODE",
    "REPORT_MEANS",
    "REPORT_REQUIRED_CODE",
    "BoardTicketEntry",
    "BulkFailure",
    "BulkResult",
    "CardEntry",
    "CardRecord",
    "CardService",
    "UnreportedEntry",
    "card_entry",
    "card_record",
    "card_sort",
]


class CardService:
    def __init__(
        self,
        settings: Settings,
        boards: BoardChecks,
        store: BoardUnitOfWork,
        accounts: RegistryUnitOfWork,
        *,
        plans: PlanViews,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
    ) -> None:
        self.settings = settings
        self.boards = boards
        self.store = store
        self.accounts = accounts
        self.plans = plans
        self._clock = clock
        self._new_id = new_id

    def _now(self) -> str:
        return iso_utc(self._clock())

    def _readiness_for(
        self, repos: BoardRepositories, loop: LoopsRow, card_id: str
    ) -> ReadinessItem | None:
        if not loop.current_plan_id:
            return None
        return readiness_item(self.plans.readiness(repos, loop), card_id)

    def _decorate(
        self,
        repos: BoardRepositories,
        board_id: str,
        loop: LoopsRow,
        rows: Sequence[CardsRow],
        *,
        board_active: bool = True,
    ) -> list[CardEntry]:
        return ticket_entries(
            repos, self.plans, loop, rows, AnsweredOn(board_id, board_active=board_active)
        )

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        action: str,
        card_id: str,
        changes: Mapping[str, object] | None = None,
    ) -> None:
        log_card(repos, actor, action, card_id, changes, new_id=self._new_id, now=self._clock)

    def require_membership(self, board_id: str, loop_id: str, card_id: str) -> None:
        """Cheap ownership check for routes that address a Ticket through its Loop."""
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            ticket_in_loop(repos, loop_id, card_id)

    def locate(self, board_id: str, card_id: str) -> tuple[str, CardRecord]:
        """Which Loop owns a Ticket.

        Board-level callers (the worker tools) are handed a Ticket id and nothing else, so the
        owning Loop is resolved here instead of being guessed. The row is returned so a caller can
        use its version without a second read.
        """
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            row = repos.cards.get(card_id)
            if row is None or repos.loops.get(row.loop_id) is None:
                raise NotFound("Ticket not found")
        return row.loop_id, card_record(row)

    def get(self, board_id: str, loop_id: str, card_id: str) -> CardEntry:
        active = board_status(self.boards.require_row(board_id)) == "active"
        with self.store.reader(board_id) as repos:
            loop = require_loop(repos, loop_id)
            row = ticket_in_loop(repos, loop_id, card_id)
            return self._decorate(repos, board_id, loop, [row], board_active=active)[0]

    def list(
        self,
        board_id: str,
        loop_id: str,
        *,
        list_id: str | None = None,
        q: str | None = None,
        label: str | None = None,
        priority: str | None = None,
        due_before: str | None = None,
        overdue: bool = False,
        completed: bool | None = None,
        assignee: str | None = None,
        include_archived: bool = False,
        sort: str = "position",
        order: str = "asc",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[CardEntry], int]:
        active = board_status(self.boards.require_row(board_id)) == "active"
        due = parse_due_filter(due_before) if due_before else None
        query = CardQuery(
            loop_id=loop_id,
            include_archived=include_archived,
            list_id=list_id or None,
            contains=q or None,
            label=label or None,
            priority=priority or None,
            due_before=due,
            overdue_at=self._now() if overdue else None,
            completed=completed,
            unassigned=assignee == "unassigned",
            assignee=assignee or None,
        )
        with self.store.reader(board_id) as repos:
            loop = require_loop(repos, loop_id)
            if due_before and due is None:
                # A blank due filter compares with NULL, which matches no card (it always did).
                return [], 0
            total = repos.cards.count(query)
            rows = repos.cards.page(
                query,
                sort=card_sort(sort),
                descending=order.lower() == "desc",
                limit=limit,
                offset=offset,
            )
            return self._decorate(repos, board_id, loop, rows, board_active=active), total

    def list_board_tickets(
        self, board_id: str, *, q: str | None = None, limit: int = 200
    ) -> list[BoardTicketEntry]:
        """Explicit Board-level aggregate read; every row identifies its owning Loop."""
        return board_tickets(self.boards, self.store, board_id, q=q, limit=limit)

    def unreported(self, board_id: str, actor: ActorContext) -> list[UnreportedEntry]:
        """The Tickets on the board the key took and has not reported on since, oldest first.

        Empty for a person and for an actor without a credential, whom the rule never refuses.
        """
        self.boards.require_row(board_id)
        if not owes_reports(actor):
            return []
        with self.store.reader(board_id) as repos:
            tickets = repos.cards.unreported_by(actor.actor_id)
        return [unreported_entry(ticket) for ticket in tickets]

    def _insert_card(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        loop: LoopsRow,
        payload: CardCreate,
        *,
        known_labels_only: bool = False,
    ) -> CardsRow:
        return insert_card(
            repos,
            actor,
            loop,
            payload,
            new_id=self._new_id,
            now=self._clock,
            known_labels_only=known_labels_only,
        )

    def _refresh_without_plan(self, repos: BoardRepositories, loop: LoopsRow) -> None:
        """A Loop without a plan is under way while it holds Tickets (``compute_stage``), so adding,
        archiving or restoring one keeps its stage in step; a planned Loop's stage follows its
        plan and does not change here."""
        if loop.current_plan_id is None:
            refresh_stage(repos, loop.id, now=self._now())

    def create(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        payload: CardCreate,
        *,
        idempotency_key: str | None = None,
        known_labels_only: bool = False,
    ) -> tuple[CardEntry | idempotency.JsonObject, bool]:
        """The new Ticket and False, or the answer stored for a replayed key and True. With
        ``known_labels_only`` a label the board does not have is refused, not created."""
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        fingerprint = idempotency.request_fingerprint(
            {
                "op": "card.create",
                "board_id": board_id,
                "loop_id": loop_id,
                "payload": payload.model_dump(),
            }
        )
        with self.store.writer(board_id) as repos:
            loop = loop_taking_new_work(repos, loop_id)
            if idempotency_key:
                stored = self._stored(repos, actor, idempotency_key, fingerprint)
                if stored is not None:
                    return stored, True
            row = self._insert_card(
                repos, actor, loop, payload, known_labels_only=known_labels_only
            )
            self._refresh_without_plan(repos, loop)
            entry = self._decorate(repos, board_id, loop, [row])[0]
            if idempotency_key:
                self._remember(repos, actor, idempotency_key, fingerprint, entry)
        return entry, False

    def add_in_writer(
        self, repos: BoardRepositories, actor: ActorContext, loop_id: str, payload: CardCreate
    ) -> CardsRow:
        """A new Ticket inside the caller's writer, through the checks and writes ``create`` makes
        (a Loop that takes new work in its stage, the column, the key, the activity entry, the
        stage of a Loop without a plan), so a caller that stores something with the Ticket keeps
        both or neither. The caller checks ``cards:write`` and that the board takes writes."""
        loop = loop_taking_new_work(repos, loop_id)
        row = self._insert_card(repos, actor, loop, payload)
        self._refresh_without_plan(repos, loop)
        return row

    def bulk_create(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        payload: BulkCardCreate,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[BulkResult | idempotency.JsonObject, bool]:
        """Each card in its own savepoint: one that fails is reported and leaves the others."""
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        check_bulk_size(self.settings, payload)
        fingerprint = idempotency.request_fingerprint(
            {
                "op": "card.bulk_create",
                "board_id": board_id,
                "loop_id": loop_id,
                "payload": payload.model_dump(),
            }
        )
        with self.store.writer(board_id) as repos:
            loop = loop_taking_new_work(repos, loop_id)
            if idempotency_key:
                stored = self._stored(repos, actor, idempotency_key, fingerprint)
                if stored is not None:
                    return stored, True
            result: BulkResult = {"created": [], "failed": []}
            for index, card_payload in enumerate(payload.cards):
                with failure_recorded(result, index), repos.savepoint():
                    row = self._insert_card(repos, actor, loop, card_payload)
                    result["created"].append(self._decorate(repos, board_id, loop, [row])[0])
            if result["created"]:
                self._refresh_without_plan(repos, loop)
            if idempotency_key:
                self._remember(repos, actor, idempotency_key, fingerprint, result)
        return result, False

    def _stored(
        self, repos: BoardRepositories, actor: ActorContext, key: str, fingerprint: str
    ) -> idempotency.JsonObject | None:
        return idempotency.stored_answer(
            repos.idempotency,
            actor_id=actor.actor_id,
            key=key,
            fingerprint=fingerprint,
            now=self._clock(),
        )

    def _remember(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        key: str,
        fingerprint: str,
        answer: Mapping[str, object],
    ) -> None:
        idempotency.remember(
            repos.idempotency,
            actor_id=actor.actor_id,
            key=key,
            fingerprint=fingerprint,
            answer=answer,
            now=self._clock(),
            ttl_seconds=self.settings.idempotency_ttl_seconds,
        )

    def update(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        card_id: str,
        payload: CardUpdate,
    ) -> CardEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            require_writable(loop)
            existing = ticket_in_loop(repos, loop_id, card_id)
            check_version(existing, payload.version)
            guard_plan_scope(existing, payload)
            self._guard_completion(repos, loop, existing, payload, actor)
            apply_update(
                repos,
                actor,
                loop,
                existing,
                payload,
                accounts=self.accounts,
                new_id=self._new_id,
                now=self._clock,
            )
            row = ticket_in_loop(repos, loop_id, card_id)
            return self._decorate(repos, board_id, loop, [row])[0]

    def _guard_completion(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        existing: CardsRow,
        payload: CardUpdate,
        actor: ActorContext,
    ) -> None:
        """Completing a Ticket faces the rules an agent's start would: stage, human, readiness.

        The Loop is writable here (``update`` checked it), so it is neither archived nor done. A
        Ticket held up only by human-only Tickets a person has not confirmed
        (``awaiting_confirmation``) may be completed, by a key or a person alike; it is then done,
        awaiting their confirmation. Any other blocker refuses it (``409 ticket_blocked``).
        """
        if payload.completed is not True:
            return
        if existing.completed_at is not None:
            return
        if existing.archived_at is not None:
            raise Conflict(
                "Archived Tickets cannot be completed; restore it first",
                code="ticket_blocked",
                details={"ticket_id": existing.id},
            )
        if existing.plan_item_id or loop.current_plan_id:
            ensure_execution_allowed(loop)
        if existing.required_actor == "human":
            actor.require_human(f"Confirming {existing.ticket_key or 'this Ticket'}")
        ensure_not_waiting(existing)
        item = self._readiness_for(repos, loop, existing.id)
        if item is not None and plan_blocks(item):
            raise Conflict(
                "This Ticket is blocked by unresolved prerequisites",
                code="ticket_blocked",
                details={"blockers": item["blockers"], "ticket_key": existing.ticket_key},
            )

    def move(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        card_id: str,
        payload: CardMove,
    ) -> CardEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            require_writable(loop)
            existing = ticket_in_loop(repos, loop_id, card_id)
            check_version(existing, payload.version)
            target = move_target(repos, payload.list_id, loop_id)
            require_reports(repos, actor, card_id, target)
            position = card_position(repos, payload.list_id, payload.position, exclude=card_id)
            repos.cards.move(card_id, payload.list_id, position, now=self._now())
            self._log(
                repos,
                actor,
                "card.moved",
                card_id,
                {
                    "from_list_id": existing.list_id,
                    "to_list_id": payload.list_id,
                    "position": payload.position,
                },
            )
            row = ticket_in_loop(repos, loop_id, card_id)
            return self._decorate(repos, board_id, loop, [row])[0]

    def archive(
        self, actor: ActorContext, board_id: str, loop_id: str, card_id: str
    ) -> CardEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            require_writable(loop)
            existing = ticket_in_loop(repos, loop_id, card_id)
            if existing.archived_at is None:
                repos.cards.archive(card_id, now=self._now())
                self._log(
                    repos,
                    actor,
                    "card.archived",
                    card_id,
                    {
                        "completed": existing.completed_at is not None,
                        "still_required": existing.plan_item_id is not None,
                    },
                )
                self._refresh_without_plan(repos, loop)
            row = ticket_in_loop(repos, loop_id, card_id)
            return self._decorate(repos, board_id, loop, [row])[0]

    def restore(
        self, actor: ActorContext, board_id: str, loop_id: str, card_id: str
    ) -> CardEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        now = self._now()
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            require_writable(loop)
            existing = ticket_in_loop(repos, loop_id, card_id)
            if existing.archived_at is not None:
                position = card_position(repos, existing.list_id, None)
                repos.cards.restore(card_id, position, now=now)
                self._log(repos, actor, "card.restored", card_id)
                self._refresh_without_plan(repos, loop)
            row = ticket_in_loop(repos, loop_id, card_id)
            return self._decorate(repos, board_id, loop, [row])[0]
