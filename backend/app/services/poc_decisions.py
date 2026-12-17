"""POC decisions and what is missing from a person: recorded while the work goes on, answered by
a person afterwards.

An obstacle in a Loop is one of three kinds. A POC decision is a choice that can be changed
afterwards: the one who works takes it, records it here and goes on. Something missing from a
person (an API key, an account) is recorded the same way, as kind ``missing``, and the work goes
around it. Neither ever blocks anything; only what the Loop's stop list names stops work
(``loop_stops``), and that is a wait on a Ticket.

The rights: anyone who may read the board lists a Loop's records (``cards:read``). Anyone with
``cards:write``, a key as much as a person, records one while the Loop takes writes (``409
loop_read_only`` once it is completed, cancelled or archived). Recording is never refused for a
Ticket's wait, state, blockers or completion, nor for the Loop's stage: it must always work while
the Loop is writable. A given Ticket must belong to the Loop (``409 loop_mismatch``). Each record
is numbered in its Loop and keyed ``<LoopKey>-POC-<nnn>``; recording the same open record again
(the same kind, title and choice) answers the first one with ``deduplicated: true``, because
agents retry. Answering is a signed-in person's act (``403 human_action_required`` for a key,
even one that may decide in the editor): ``ok`` turns an open record into ``ok``; ``feedback``
turns an open or OK one into ``feedback`` and creates a Ticket in the Loop's first column, through
``CardService``, in the same transaction, so a Loop that cannot take a new Ticket in its stage
refuses the answer with that Ticket's error and nothing is stored. A record answered with
feedback is ``409 poc_decision_answered``. An answer a person gave through a key (the editor form,
or a Fasttrack key in chat) stores how the key carried it and the key's name on the row
(``answered_through_channel``, ``answered_through_key_name``, revision 0034), and the record
answers them as ``taken_through``, so an OK through a key never reads as one given in Tralala.

Every write adds an activity entry on the Loop. The rules (limits, order, due, counts, the
feedback Ticket's text) are pure, in ``poc_decision_rules``; a record as the API answers it lives
in ``poc_decisions_entries``, and the open records a decision names and how a key carried an
answer in ``poc_decisions_answering``. This service reaches the board only through the board unit
of work, and the clock and the id source are arguments, so every rule runs in a unit test on the
fakes.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import Conflict, NotFound, ValidationFailure
from ..core.identifiers import new_uuid
from ..db.generated.board import CardsRow, LoopsRow, PocDecisionsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.poc_decisions import PocDecisionAnswer, PocDecisionMark
from ..schemas.cards import CardCreate
from ..schemas.poc_decisions import PocDecisionAnswerCreate, PocDecisionCreate
from .activity import activity_entry
from .boards import board_workflow_mode
from .boards_status import BoardChecks
from .cards import CardService
from .cards_writes import ticket_in_loop
from .decision_requests import with_asked_through
from .loops_rules import ensure_writable, require_loop
from .plan_views import PlanViews, unplanned_tickets
from .poc_decision_rules import (
    POC_DECISION_ANSWERED,
    LoopProgress,
    check_record,
    duplicate_of,
    feedback_description,
    feedback_title,
    loop_progress,
    mark_of,
    next_sequence,
    poc_counts,
    poc_key,
    review_order,
)
from .poc_decisions_answering import named_open, through_channel, through_key_name
from .poc_decisions_entries import (
    PocDecisionBulkResult,
    PocDecisionEntry,
    PocDecisionList,
    PocDecisionRecorded,
    decision_entry,
)


def _texts(payload: PocDecisionCreate) -> dict[str, str]:
    return {
        "title": payload.title,
        "chosen": payload.chosen,
        "reason": payload.reason,
        "alternative": payload.alternative,
        "change_path": payload.change_path,
        "missing": payload.missing,
        "builds_on": payload.builds_on,
        "details": payload.details,
    }


class PocDecisionService:
    def __init__(
        self,
        boards: BoardChecks,
        store: BoardUnitOfWork,
        tickets: CardService,
        *,
        plans: PlanViews,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
    ) -> None:
        self.boards = boards
        self.store = store
        self.tickets = tickets
        self.plans = plans
        self._clock = clock
        self._new_id = new_id

    def _context(
        self, repos: BoardRepositories, loop: LoopsRow
    ) -> tuple[dict[str, CardsRow], LoopProgress]:
        """The Loop's cards by id (archived ones included) and its progress, from its
        readiness."""
        progress = loop_progress(self.plans.readiness(repos, loop), unplanned_tickets(repos, loop))
        cards = {card.id: card for card in repos.archive.tickets(loop.id)}
        return cards, progress

    def list(
        self,
        actor: ActorContext,
        board_id: str,
        *,
        loop_id: str,
        card_id: str | None = None,
        status: str | None = None,
    ) -> PocDecisionList:
        """The Loop's records in review order, narrowed to a Ticket or a status; the counts are
        over every record of the Loop."""
        actor.require("cards:read")
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            loop = require_loop(repos, loop_id)
            rows = repos.poc_decisions.for_loop(loop_id)
            cards, progress = self._context(repos, loop)
        shown = [
            row
            for row in review_order(rows)
            if (card_id is None or row.card_id == card_id)
            and (status is None or row.status == status)
        ]
        return {
            "items": [decision_entry(row, cards, progress) for row in shown],
            "counts": poc_counts((mark_of(row) for row in rows), progress),
        }

    def board_marks(
        self, actor: ActorContext, board_id: str, loop_ids: Collection[str]
    ) -> dict[str, list[PocDecisionMark]]:
        """The records of the Loops a summary shows, by Loop id, in one read: a summary of the
        open Loops never reads those of a completed or archived one."""
        actor.require("loops:read")
        self.boards.require_row(board_id)
        if not loop_ids:
            return {}
        with self.store.reader(board_id) as repos:
            marks = repos.poc_decisions.marks(loop_ids)
        grouped: dict[str, list[PocDecisionMark]] = {}
        for mark in marks:
            grouped.setdefault(mark.loop_id, []).append(mark)
        return grouped

    def record(
        self, actor: ActorContext, board_id: str, *, loop_id: str, payload: PocDecisionCreate
    ) -> PocDecisionRecorded:
        """Record a POC decision or something missing, and go on."""
        actor.require("cards:write")
        check_record(payload.kind, _texts(payload))
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            if payload.card_id is not None:
                ticket_in_loop(repos, loop_id=loop_id, card_id=payload.card_id)
            rows = repos.poc_decisions.for_loop(loop_id)
            same = duplicate_of(
                rows, kind=payload.kind, title=payload.title, chosen=payload.chosen
            )
            if same is not None:
                cards, progress = self._context(repos, loop)
                return {**decision_entry(same, cards, progress), "deduplicated": True}
            now = iso_utc(self._clock())
            sequence = next_sequence(rows)
            row = PocDecisionsRow(
                id=self._new_id(),
                loop_id=loop_id,
                card_id=payload.card_id,
                sequence=sequence,
                key=poc_key(loop.key, sequence),
                kind=payload.kind,
                title=payload.title,
                chosen=payload.chosen,
                reason=payload.reason,
                alternative=payload.alternative,
                change_path=payload.change_path,
                missing=payload.missing,
                builds_on=payload.builds_on,
                details=payload.details,
                status="open",
                feedback="",
                feedback_card_id=None,
                created_by_actor_id=actor.actor_id,
                created_by_type=actor.actor_type,
                created_by_name=actor.actor_name or actor.actor_id,
                created_at=now,
                answered_by_actor_id=None,
                answered_by_name=None,
                answered_at=None,
                answered_through_channel=None,
                answered_through_key_name=None,
            )
            repos.poc_decisions.add(row)
            self._log(
                repos,
                actor,
                "loop.poc_decision_recorded",
                row,
                {"kind": row.kind, "card_id": row.card_id, "built_on": row.builds_on != ""},
                now,
            )
            cards, progress = self._context(repos, loop)
            return {**decision_entry(row, cards, progress), "deduplicated": False}

    def answer(
        self,
        actor: ActorContext,
        board_id: str,
        *,
        loop_id: str,
        decision_id: str,
        payload: PocDecisionAnswerCreate,
    ) -> PocDecisionEntry:
        """A person's OK, or their feedback, which becomes a Ticket in the Loop's first
        column. On a Fasttrack board a ``fasttrack_key`` context may answer ``ok``; answering
        with feedback is always a signed-in person's act."""
        actor.require_person_or_fasttrack_decision("Answering a POC decision")
        actor.require("cards:write")
        board = self.boards.ensure_active(board_id)
        actor.require_person_or_fasttrack_decision(
            "Answering a POC decision", workflow_mode=board_workflow_mode(board)
        )
        if payload.answer != "ok":
            actor.require_human("Answering a POC decision with feedback")
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            row = repos.poc_decisions.get(decision_id)
            if row is None or row.loop_id != loop_id:
                raise NotFound("POC decision not found", code="poc_decision_not_found")
            if row.status == "feedback":
                raise Conflict(
                    "This POC decision was answered with feedback",
                    code=POC_DECISION_ANSWERED,
                    details={"decision_id": row.id, "key": row.key},
                )
            if payload.answer == "ok" and row.status == "ok":
                cards, progress = self._context(repos, loop)
                return decision_entry(row, cards, progress)
            now = iso_utc(self._clock())
            feedback_card_id = None
            if payload.answer == "feedback":
                feedback_card_id = self._feedback_ticket(repos, actor, row, payload.feedback).id
            answer = PocDecisionAnswer(
                status=payload.answer,
                feedback=payload.feedback,
                feedback_card_id=feedback_card_id,
                answered_by_actor_id=actor.actor_id,
                answered_by_name=actor.actor_name or actor.actor_id,
                answered_at=now,
                answered_through_channel=through_channel(actor),
                answered_through_key_name=through_key_name(actor),
            )
            repos.poc_decisions.answer(row.id, answer)
            changes: dict[str, object] = {"answer": payload.answer, "before": row.status}
            if feedback_card_id is not None:
                changes["feedback_card_id"] = feedback_card_id
            self._log(
                repos,
                actor,
                "loop.poc_decision_answered",
                row,
                with_asked_through(changes, (), actor),
                now,
            )
            answered = repos.poc_decisions.get(row.id) or row
            cards, progress = self._context(repos, loop)
            return decision_entry(answered, cards, progress)

    def answer_all_open(
        self,
        actor: ActorContext,
        board_id: str,
        *,
        loop_id: str,
        include_missing: bool = False,
        only: Sequence[str] | None = None,
    ) -> PocDecisionBulkResult:
        """Atomically mark every open POC decision in the Loop as ``ok``. Missing-from-person
        records (``kind == "missing"``) stay open unless ``include_missing`` is true. Idempotent
        when nothing matches.

        With ``only`` (record ids) just those are answered, as a decision applies to what the
        person saw: an open record that is not named is left and reported (``left_open_keys``),
        and an id that is not open now, or that ``include_missing`` leaves out, refuses the whole
        call (``409 poc_decisions_changed`` with the open ones). A decision through a Fasttrack
        key must name them, because the server cannot see what the person was shown."""
        actor.require_person_or_fasttrack_decision("Answering POC decisions")
        actor.require("cards:write")
        board = self.boards.ensure_active(board_id)
        actor.require_person_or_fasttrack_decision(
            "Answering POC decisions", workflow_mode=board_workflow_mode(board)
        )
        if only is None and actor.through_fasttrack_key:
            raise ValidationFailure(
                "A decision through a Fasttrack key names the POC decisions the person saw",
                details={"field": "decision_ids"},
            )
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            rows = repos.poc_decisions.for_loop(loop_id)
            targets = [
                row
                for row in rows
                if row.status == "open" and (include_missing or row.kind == "decision")
            ]
            left_open: list[str] = []
            if only is not None:
                targets, left_open = named_open(targets, only)
            keys: list[str] = []
            if targets:
                now = iso_utc(self._clock())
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
                for row in targets:
                    repos.poc_decisions.answer(row.id, answer)
                    keys.append(row.key)
                repos.activity.add(
                    activity_entry(
                        actor,
                        action="loop.poc_decisions_bulk_answered",
                        entity_type="loop",
                        entity_id=loop_id,
                        changes=with_asked_through(
                            {
                                "count": len(keys),
                                "keys": keys,
                                "include_missing": include_missing,
                            },
                            (),
                            actor,
                        ),
                        entry_id=self._new_id(),
                        timestamp=now,
                    )
                )
            updated_rows = repos.poc_decisions.for_loop(loop_id)
            _, progress = self._context(repos, loop)
            return {
                "answered_count": len(keys),
                "answered_keys": keys,
                "left_open_keys": left_open,
                "counts": poc_counts((mark_of(row) for row in updated_rows), progress),
            }

    def _feedback_ticket(
        self, repos: BoardRepositories, actor: ActorContext, row: PocDecisionsRow, feedback: str
    ) -> CardsRow:
        """The Ticket the feedback becomes, in the Loop's first column, created as any new
        Ticket is (``CardService.add_in_writer``): a stage that takes no new Ticket refuses it."""
        columns = repos.lists.for_loop(row.loop_id, include_archived=False)
        if not columns:
            raise Conflict(
                "The Loop has no column to put the feedback Ticket in",
                code="loop_has_no_column",
                details={"loop_id": row.loop_id},
            )
        taken_on = repos.cards.get(row.card_id) if row.card_id is not None else None
        ticket = (taken_on.ticket_key, taken_on.title) if taken_on is not None else None
        payload = CardCreate(
            list_id=columns[0].id,
            title=feedback_title(row),
            description=feedback_description(row, feedback, ticket),
        )
        return self.tickets.add_in_writer(repos, actor, row.loop_id, payload)

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        action: str,
        row: PocDecisionsRow,
        changes: Mapping[str, object],
        now: str,
    ) -> None:
        """The activity entry on the Loop: the record's id and key and what changed, in the
        write's transaction."""
        repos.activity.add(
            activity_entry(
                actor,
                action=action,
                entity_type="loop",
                entity_id=row.loop_id,
                changes={"decision_id": row.id, "key": row.key, **changes},
                entry_id=self._new_id(),
                timestamp=now,
            )
        )


__all__ = ["PocDecisionService"]
