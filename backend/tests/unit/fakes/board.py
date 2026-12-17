"""One board database in memory: the board repositories and their unit of work."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

from pydantic import JsonValue

from app.core.errors import BoardUnreadable, Conflict, NotFound, ServiceUnavailable
from app.db.generated.board import (
    ActivityLogRow,
    AttachmentsRow,
    BoardLoopDefaultsRow,
    BoardMetadataRow,
    BoardReferenceRevisionsRow,
    CardEventsRow,
    CardLabelsRow,
    CardNotesRow,
    CardsRow,
    ChecklistItemsRow,
    ChecklistsRow,
    CommentMentionJobsRow,
    CommentsRow,
    DiscussionEventsRow,
    DiscussionMessagesRow,
    DiscussionOutcomesRow,
    DiscussionParticipantsRow,
    DiscussionReadsRow,
    DiscussionReferenceRow,
    DiscussionRoundsRow,
    DiscussionRunsRow,
    DiscussionThreadsRow,
    DiscussionVotesRow,
    IdempotencyRecordsRow,
    LabelsRow,
    ListsRow,
    LoopAgentPreferencesRow,
    LoopApprovalsRow,
    LoopDependenciesRow,
    LoopDocumentsRow,
    LoopGenerationRunsRow,
    LoopHistoryArtifactsRow,
    LoopHistoryRow,
    LoopNotesRow,
    LoopPhasesRow,
    LoopPlanItemsRow,
    LoopPlansRow,
    LoopQaCyclesRow,
    LoopQaResultsRow,
    LoopsRow,
    PocDecisionsRow,
    TicketReturnsRow,
)
from app.db.generated.registry import BoardsRow
from app.repositories.activity import ActivityQuery, ActivityRepository
from app.repositories.attachments import AttachmentRepository
from app.repositories.board import BoardUnitOfWork
from app.repositories.board_metadata import BoardMetadataRepository, LoopDefaultsRepository
from app.repositories.board_reference import BoardReferenceRepository
from app.repositories.card_notes import CardNoteRepository
from app.repositories.cards import (
    AssignedTo,
    AssigneeFilter,
    BoardTicket,
    CardChanges,
    CardCounts,
    CardQuery,
    CardRepository,
    CardSort,
    TicketProgress,
    UnreportedTicket,
)
from app.repositories.checklists import (
    ChecklistItemChanges,
    ChecklistItemRepository,
    ChecklistRepository,
)
from app.repositories.comments import CommentRepository
from app.repositories.counters import BoardCounts, CounterRepository
from app.repositories.discussions import (
    DiscussionMessageRepository,
    DiscussionOutcomeRepository,
    DiscussionParticipantRepository,
    DiscussionReadRepository,
    DiscussionRoundRepository,
    DiscussionRunRepository,
    DiscussionThreadRepository,
    DiscussionVoteRepository,
)
from app.repositories.errors import ConstraintViolationError
from app.repositories.events import EventRepository, NewEvent
from app.repositories.generation_runs import GenerationRunRepository
from app.repositories.idempotency import BoardIdempotencyRepository
from app.repositories.labels import LabelChanges, LabelRepository
from app.repositories.lists import ListRepository
from app.repositories.loop_agents import LoopAgentRepository
from app.repositories.loop_documents import LoopApprovalRepository, LoopDocumentRepository
from app.repositories.loop_history import LoopArchiveRepository, LoopHistoryRepository
from app.repositories.loop_notes import LoopNoteRepository
from app.repositories.loop_plans import (
    LoopDependencyRepository,
    LoopPhaseRepository,
    LoopPlanItemRepository,
    LoopPlanRepository,
    PlannedItem,
    PlanTotals,
)
from app.repositories.loop_qa import LoopQaRepository
from app.repositories.loops import ApprovalColumn, LoopChanges, LoopRepository
from app.repositories.mention_jobs import MentionJobRepository
from app.repositories.poc_decisions import PocDecisionRepository
from app.repositories.search import CardSearch, CardSearchRepository, FoundIn, MentioningCard
from app.repositories.ticket_returns import TicketReturnRepository
from app.schemas.cards import CARD_KINDS
from app.schemas.loops import EXECUTION_MODES, REQUIRED_ACTORS
from app.services.boards import GLOBAL_BOARD_RESERVED
from tests.unit.fakes.board_reference import FakeBoardReferenceRepository
from tests.unit.fakes.card_notes import FakeCardNoteRepository
from tests.unit.fakes.discussions import (
    FakeDiscussionMessageRepository,
    FakeDiscussionOutcomeRepository,
    FakeDiscussionParticipantRepository,
    FakeDiscussionReadRepository,
    FakeDiscussionRoundRepository,
    FakeDiscussionRunRepository,
    FakeDiscussionThreadRepository,
    FakeDiscussionVoteRepository,
    FakeMentionJobRepository,
)
from tests.unit.fakes.generation import FakeGenerationRunRepository
from tests.unit.fakes.history import FakeLoopArchiveRepository, FakeLoopHistoryRepository
from tests.unit.fakes.loop_notes import FakeLoopNoteRepository
from tests.unit.fakes.poc_decisions import FakePocDecisionRepository
from tests.unit.fakes.registry import ConstraintError, like, nocase
from tests.unit.fakes.ticket_returns import FakeTicketReturnRepository

BOARD_ID = "0b6f3c1e-7a52-4d8e-9c41-2f5a6b7c8d9e"
CREATED = "2026-11-01T09:00:00Z"

# What a request runs as: a registry actor's type (user, agent, service) or the services' own
# system actor. Board revisions 0036 and 0037 hold these sets as CHECKs; the fakes refuse the rest.
ACTOR_TYPES: tuple[str, ...] = ("user", "agent", "service", "system")
# A Ticket's assignee is an enabled registry actor or a registered agent, never the system actor.
ASSIGNEE_TYPES: tuple[str, ...] = ("user", "agent", "service")


@dataclass(slots=True)
class BoardState:
    """The rows of one board database, as a test sets them up and the services change them."""

    lists: dict[str, ListsRow] = field(default_factory=dict[str, ListsRow])
    loops: dict[str, LoopsRow] = field(default_factory=dict[str, LoopsRow])
    cards: dict[str, CardsRow] = field(default_factory=dict[str, CardsRow])
    activity: list[ActivityLogRow] = field(default_factory=list[ActivityLogRow])
    labels: dict[str, LabelsRow] = field(default_factory=dict[str, LabelsRow])
    metadata: BoardMetadataRow | None = None
    loop_defaults: BoardLoopDefaultsRow | None = None
    # Lists keep insertion order, which is SQLite's rowid order.
    documents: list[LoopDocumentsRow] = field(default_factory=list[LoopDocumentsRow])
    approvals: list[LoopApprovalsRow] = field(default_factory=list[LoopApprovalsRow])
    plans: dict[str, LoopPlansRow] = field(default_factory=dict[str, LoopPlansRow])
    phases: dict[str, LoopPhasesRow] = field(default_factory=dict[str, LoopPhasesRow])
    plan_items: dict[str, LoopPlanItemsRow] = field(default_factory=dict[str, LoopPlanItemsRow])
    dependencies: list[LoopDependenciesRow] = field(default_factory=list[LoopDependenciesRow])
    qa_cycles: dict[str, LoopQaCyclesRow] = field(default_factory=dict[str, LoopQaCyclesRow])
    card_labels: list[CardLabelsRow] = field(default_factory=list[CardLabelsRow])
    checklists: dict[str, ChecklistsRow] = field(default_factory=dict[str, ChecklistsRow])
    checklist_items: dict[str, ChecklistItemsRow] = field(
        default_factory=dict[str, ChecklistItemsRow]
    )
    comments: dict[str, CommentsRow] = field(default_factory=dict[str, CommentsRow])
    idempotency: dict[tuple[str, str], IdempotencyRecordsRow] = field(
        default_factory=dict[tuple[str, str], IdempotencyRecordsRow]
    )
    attachments: dict[str, AttachmentsRow] = field(default_factory=dict[str, AttachmentsRow])
    loop_agents: dict[tuple[str, str], LoopAgentPreferencesRow] = field(
        default_factory=dict[tuple[str, str], LoopAgentPreferencesRow]
    )
    discussions: dict[str, DiscussionThreadsRow] = field(
        default_factory=dict[str, DiscussionThreadsRow]
    )
    discussion_events: list[DiscussionEventsRow] = field(default_factory=list[DiscussionEventsRow])
    card_events: list[CardEventsRow] = field(default_factory=list[CardEventsRow])
    participants: list[DiscussionParticipantsRow] = field(
        default_factory=list[DiscussionParticipantsRow]
    )
    discussion_messages: list[DiscussionMessagesRow] = field(
        default_factory=list[DiscussionMessagesRow]
    )
    discussion_reads: dict[tuple[str, str], DiscussionReadsRow] = field(
        default_factory=dict[tuple[str, str], DiscussionReadsRow]
    )
    votes: list[DiscussionVotesRow] = field(default_factory=list[DiscussionVotesRow])
    runs: dict[str, DiscussionRunsRow] = field(default_factory=dict[str, DiscussionRunsRow])
    rounds: list[DiscussionRoundsRow] = field(default_factory=list[DiscussionRoundsRow])
    outcomes: list[DiscussionOutcomesRow] = field(default_factory=list[DiscussionOutcomesRow])
    mention_jobs: dict[str, CommentMentionJobsRow] = field(
        default_factory=dict[str, CommentMentionJobsRow]
    )
    qa_results: list[LoopQaResultsRow] = field(default_factory=list[LoopQaResultsRow])
    generation_runs: dict[str, LoopGenerationRunsRow] = field(
        default_factory=dict[str, LoopGenerationRunsRow]
    )
    history: dict[str, LoopHistoryRow] = field(default_factory=dict[str, LoopHistoryRow])
    artifacts: list[LoopHistoryArtifactsRow] = field(
        default_factory=list[LoopHistoryArtifactsRow]
    )
    notes: list[LoopNotesRow] = field(default_factory=list[LoopNotesRow])
    card_notes: list[CardNotesRow] = field(default_factory=list[CardNotesRow])
    poc_decisions: list[PocDecisionsRow] = field(default_factory=list[PocDecisionsRow])
    reference: list[BoardReferenceRevisionsRow] = field(
        default_factory=list[BoardReferenceRevisionsRow]
    )
    discussion_reference: dict[str, DiscussionReferenceRow] = field(
        default_factory=dict[str, DiscussionReferenceRow]
    )
    returns: list[TicketReturnsRow] = field(default_factory=list[TicketReturnsRow])

    def snapshot(self) -> BoardState:
        return BoardState(
            lists=dict(self.lists),
            loops=dict(self.loops),
            cards=dict(self.cards),
            activity=list(self.activity),
            labels=dict(self.labels),
            metadata=self.metadata,
            loop_defaults=self.loop_defaults,
            documents=list(self.documents),
            approvals=list(self.approvals),
            plans=dict(self.plans),
            phases=dict(self.phases),
            plan_items=dict(self.plan_items),
            dependencies=list(self.dependencies),
            qa_cycles=dict(self.qa_cycles),
            card_labels=list(self.card_labels),
            checklists=dict(self.checklists),
            checklist_items=dict(self.checklist_items),
            comments=dict(self.comments),
            idempotency=dict(self.idempotency),
            attachments=dict(self.attachments),
            loop_agents=dict(self.loop_agents),
            discussions=dict(self.discussions),
            discussion_events=list(self.discussion_events),
            card_events=list(self.card_events),
            participants=list(self.participants),
            discussion_messages=list(self.discussion_messages),
            discussion_reads=dict(self.discussion_reads),
            votes=list(self.votes),
            runs=dict(self.runs),
            rounds=list(self.rounds),
            outcomes=list(self.outcomes),
            mention_jobs=dict(self.mention_jobs),
            qa_results=list(self.qa_results),
            generation_runs=dict(self.generation_runs),
            history=dict(self.history),
            artifacts=list(self.artifacts),
            notes=list(self.notes),
            card_notes=list(self.card_notes),
            poc_decisions=list(self.poc_decisions),
            reference=list(self.reference),
            discussion_reference=dict(self.discussion_reference),
            returns=list(self.returns),
        )

    def restore(self, snapshot: BoardState) -> None:
        self.lists = snapshot.lists
        self.loops = snapshot.loops
        self.cards = snapshot.cards
        self.activity = snapshot.activity
        self.labels = snapshot.labels
        self.metadata = snapshot.metadata
        self.loop_defaults = snapshot.loop_defaults
        self.documents = snapshot.documents
        self.approvals = snapshot.approvals
        self.plans = snapshot.plans
        self.phases = snapshot.phases
        self.plan_items = snapshot.plan_items
        self.dependencies = snapshot.dependencies
        self.qa_cycles = snapshot.qa_cycles
        self.card_labels = snapshot.card_labels
        self.checklists = snapshot.checklists
        self.checklist_items = snapshot.checklist_items
        self.comments = snapshot.comments
        self.idempotency = snapshot.idempotency
        self.attachments = snapshot.attachments
        self.loop_agents = snapshot.loop_agents
        self.discussions = snapshot.discussions
        self.discussion_events = snapshot.discussion_events
        self.card_events = snapshot.card_events
        self.participants = snapshot.participants
        self.discussion_messages = snapshot.discussion_messages
        self.discussion_reads = snapshot.discussion_reads
        self.votes = snapshot.votes
        self.runs = snapshot.runs
        self.rounds = snapshot.rounds
        self.outcomes = snapshot.outcomes
        self.mention_jobs = snapshot.mention_jobs
        self.qa_results = snapshot.qa_results
        self.generation_runs = snapshot.generation_runs
        self.history = snapshot.history
        self.artifacts = snapshot.artifacts
        self.notes = snapshot.notes
        self.card_notes = snapshot.card_notes
        self.poc_decisions = snapshot.poc_decisions
        self.reference = snapshot.reference
        self.discussion_reference = snapshot.discussion_reference
        self.returns = snapshot.returns


# --- rows for a test to start from ---------------------------------------------------------------


def loop_row(
    loop_id: str,
    *,
    stage: str = "implementation",
    completed_at: str | None = None,
    archived_at: str | None = None,
    cancelled_at: str | None = None,
    execution_policy: str = "gated",
) -> LoopsRow:
    return LoopsRow(
        id=loop_id,
        name=f"Loop {loop_id}",
        goal="",
        sequence=1,
        key_prefix="L",
        key="L-1",
        stage=stage,
        version=1,
        current_plan_id=None,
        analysis_approval_id=None,
        roadmap_approval_id=None,
        implementation_approval_id=None,
        qa_approval_id=None,
        active_qa_cycle_id=None,
        history_id=None,
        created_by_actor_id="actor-0",
        created_by_actor_type="user",
        created_by_name="Grace",
        created_at=CREATED,
        updated_at=CREATED,
        archived_at=archived_at,
        cancelled_at=cancelled_at,
        completed_at=completed_at,
        stops_json=None,
        work_instruction_json=None,
        execution_policy=execution_policy,
    )


def list_row(
    list_id: str,
    loop_id: str,
    position: int,
    *,
    name: str = "",
    archived_at: str | None = None,
    is_review: bool = False,
) -> ListsRow:
    return ListsRow(
        id=list_id,
        name=name or f"List {list_id}",
        position=position,
        created_at=CREATED,
        updated_at=CREATED,
        archived_at=archived_at,
        loop_id=loop_id,
        is_review=1 if is_review else 0,
    )


def card_row(
    card_id: str,
    list_id: str,
    loop_id: str,
    *,
    archived_at: str | None = None,
    plan_item_id: str | None = None,
) -> CardsRow:
    return CardsRow(
        id=card_id,
        list_id=list_id,
        title=f"Card {card_id}",
        description="",
        position=1024,
        priority="medium",
        due_at=None,
        completed_at=None,
        created_at=CREATED,
        updated_at=CREATED,
        archived_at=archived_at,
        version=1,
        assignee_actor_id=None,
        assignee_type=None,
        assignee_name=None,
        assigned_at=None,
        assigned_by_actor_id=None,
        loop_id=loop_id,
        phase_id=None,
        plan_item_id=plan_item_id,
        ticket_key=None,
        kind="task",
        required_actor="any",
        execution_mode="manual",
        human_action_reason="",
        human_instructions="",
        human_confirmed_at=None,
        human_confirmed_by_actor_id=None,
        plan_revision_id=None,
        summary="",
        summary_source="",
        summary_basis_sha256="",
        workplace="unknown",
        waiting_for="nothing",
        waiting_reason="",
        waiting_set_at=None,
        waiting_set_by=None,
        face="",
        waiting_stop=None,
    )


def activity_row(
    entry_id: str,
    action: str,
    entity_id: str,
    *,
    actor_id: str,
    actor_type: str = "agent",
    entity_type: str = "card",
    timestamp: str = CREATED,
    changes_json: str = "{}",
) -> ActivityLogRow:
    """An activity entry; by default one about a card, as ``log_card`` writes it."""
    return ActivityLogRow(
        id=entry_id,
        actor_id=actor_id,
        actor_type=actor_type,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        request_id=None,
        timestamp=timestamp,
        changes_json=changes_json,
    )


def comment_row(
    comment_id: str,
    card_id: str,
    *,
    actor_id: str,
    content: str = "A comment.",
    created_at: str = CREATED,
    human_content: str | None = None,
) -> CommentsRow:
    """A comment as it was written: ``updated_at`` is ``created_at``."""
    return CommentsRow(
        id=comment_id,
        card_id=card_id,
        actor_id=actor_id,
        content=content,
        created_at=created_at,
        updated_at=created_at,
        human_content=human_content,
    )


def document_row(
    document_id: str,
    loop_id: str,
    kind: str,
    *,
    revision: int = 1,
    current: bool = True,
    approved: bool = False,
    status: str = "draft",
    content: str = "text",
    info: str | None = None,
    analysis_ai: str | None = None,
    analysis: str | None = None,
    roadmap_ai: str | None = None,
) -> LoopDocumentsRow:
    """A document revision; ``info`` and the like name the revisions it was written from."""
    return LoopDocumentsRow(
        id=document_id,
        loop_id=loop_id,
        kind=kind,
        revision_number=revision,
        content=content,
        payload_json=None,
        content_hash="hash",
        status=status,
        source_info_revision_id=info,
        source_analysis_ai_revision_id=analysis_ai,
        source_analysis_revision_id=analysis,
        source_roadmap_ai_revision_id=roadmap_ai,
        generation_run_id=None,
        author_actor_id="actor-0",
        author_actor_type="user",
        author_name="Grace",
        provenance_json="{}",
        is_current=int(current),
        is_approved=int(approved),
        created_at=CREATED,
    )


def approval_row(
    approval_id: str,
    loop_id: str,
    scope: str,
    *,
    decision: str = "approved",
    revisions_json: str = "{}",
    superseded_at: str | None = None,
    created_at: str = CREATED,
) -> LoopApprovalsRow:
    return LoopApprovalsRow(
        id=approval_id,
        loop_id=loop_id,
        scope=scope,
        decision=decision,
        reviewer_actor_id="actor-0",
        reviewer_name="Grace",
        feedback="",
        revisions_json=revisions_json,
        source_hashes_json="{}",
        loop_version=1,
        superseded_at=superseded_at,
        created_at=created_at,
    )


def discussion_row(
    discussion_id: str,
    *,
    card_id: str | None = None,
    status: str = "open",
    run_state: str = "idle",
) -> DiscussionThreadsRow:
    return DiscussionThreadsRow(
        id=discussion_id,
        card_id=card_id,
        title=f"Discussion {discussion_id}",
        goal="",
        mode="discussion",
        status=status,
        created_by_actor_id="actor-1",
        created_by_type="user",
        created_by_name="Ada",
        max_rounds=3,
        origin_comment_id=None,
        escalation_depth=0,
        created_at=CREATED,
        updated_at=CREATED,
        last_activity_at=CREATED,
        round_count=0,
        run_state=run_state,
        tokens_used=0,
        elapsed_ms=0,
        closed_at=None,
        closed_by_actor_id=None,
        route_json="{}",
        route_source=None,
        route_changed_at=None,
        visibility="open",
        parent_discussion_id=None,
        closed_by_type=None,
        deleted_at=None,
        human_goal=None,
    )


def plan_row(
    plan_id: str, loop_id: str, *, status: str = "active", revision: int = 1
) -> LoopPlansRow:
    return LoopPlansRow(
        id=plan_id,
        loop_id=loop_id,
        revision_number=revision,
        roadmap_ai_revision_id="roadmap-ai",
        roadmap_revision_id="roadmap",
        approval_id=None,
        payload_json="{}",
        content_hash="hash",
        status=status,
        created_at=CREATED,
        activated_at=CREATED if status == "active" else None,
        superseded_at=None,
    )


def phase_row(phase_id: str, loop_id: str, plan_id: str, number: int) -> LoopPhasesRow:
    return LoopPhasesRow(
        id=phase_id,
        loop_id=loop_id,
        plan_id=plan_id,
        number=number,
        name=f"Phase {number}",
        objective="",
        entry_conditions_json="[]",
        exit_conditions_json="[]",
        is_qa_phase=0,
        created_at=CREATED,
    )


def plan_item_row(item_id: str, loop_id: str, plan_id: str, phase_id: str) -> LoopPlanItemsRow:
    return LoopPlanItemsRow(
        id=item_id,
        loop_id=loop_id,
        plan_id=plan_id,
        phase_id=phase_id,
        phase_number=1,
        key=f"K-{item_id}",
        ticket_sequence=1,
        title=f"Item {item_id}",
        objective="",
        instructions="",
        required_actor="any",
        execution_mode="normal",
        priority="none",
        acceptance_criteria_json="[]",
        expected_evidence_json="[]",
        human_action_reason="",
        human_instructions="",
        created_at=CREATED,
        summary="",
        workplace="unknown",
        waiting_for="nothing",
        waiting_reason="",
        face="",
    )


def qa_cycle_row(
    cycle_id: str, loop_id: str, number: int, *, status: str = "pending", card_id: str | None = None
) -> LoopQaCyclesRow:
    return LoopQaCyclesRow(
        id=cycle_id,
        loop_id=loop_id,
        cycle_number=number,
        status=status,
        card_id=card_id,
        ai_instructions_json="{}",
        human_instructions_json="{}",
        instruction_revision=0,
        delivery_baseline="",
        generation_run_id=None,
        attestation_json="{}",
        created_at=CREATED,
        updated_at=CREATED,
        decided_at=None,
        decided_by_actor_id=None,
        decision_note="",
    )


# --- repositories --------------------------------------------------------------------------------


def _assignee_type_holds(value: str | None) -> bool:
    """``assignee_type IN (...)`` as SQLite reads it: NULL passes a CHECK."""
    return value is None or value in ASSIGNEE_TYPES


def _display_order(row: ListsRow) -> tuple[int, str]:
    return row.position, row.id


class FakeListRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, list_id: str) -> ListsRow | None:
        return self._state.lists.get(list_id)

    def for_loop(self, loop_id: str, *, include_archived: bool) -> list[ListsRow]:
        rows = [
            row
            for row in self._state.lists.values()
            if row.loop_id == loop_id and (include_archived or row.archived_at is None)
        ]
        return sorted(rows, key=_display_order)

    def active_for_loops(self, loop_ids: Sequence[str]) -> list[ListsRow]:
        rows = [
            row
            for row in self._state.lists.values()
            if row.loop_id in loop_ids and row.archived_at is None
        ]
        return sorted(rows, key=lambda row: (row.loop_id, *_display_order(row)))

    def active_names(self, loop_id: str) -> list[str]:
        rows = [
            row
            for row in self._state.lists.values()
            if row.loop_id == loop_id and row.archived_at is None
        ]
        return [row.name for row in sorted(rows, key=lambda row: (row.position, row.created_at))]

    def positions(self, loop_id: str, *, exclude: str | None = None) -> list[tuple[str, int]]:
        return [
            (row.id, row.position)
            for row in self.for_loop(loop_id, include_archived=False)
            if row.id != exclude
        ]

    def review_column(self, loop_id: str) -> ListsRow | None:
        return next(
            (
                row
                for row in self._state.lists.values()
                if row.loop_id == loop_id and row.archived_at is None and row.is_review == 1
            ),
            None,
        )

    def _check(self, row: ListsRow) -> None:
        """``ck_lists_is_review`` and the partial unique index ``ux_lists_review``."""
        if row.is_review not in (0, 1):
            raise ConstraintError(f"lists {row.id} breaks ck_lists_is_review")
        if row.is_review == 1 and row.archived_at is None:
            marked = self.review_column(row.loop_id)
            if marked is not None and marked.id != row.id:
                raise ConstraintError(f"lists {row.id} breaks ux_lists_review")

    def add(self, row: ListsRow) -> None:
        if row.id in self._state.lists:
            raise Conflict(f"lists.id {row.id} exists")  # the primary key
        self._check(row)
        self._state.lists[row.id] = row

    def _change(self, row: ListsRow) -> None:
        self._check(row)
        self._state.lists[row.id] = row

    def set_review(self, list_id: str, is_review: bool, *, now: str) -> None:
        row = self._state.lists[list_id]
        if is_review and row.archived_at is None:
            marked = self.review_column(row.loop_id)
            if marked is not None and marked.id != row.id:
                # The partial unique index ``ux_lists_review``, which the SQL repository answers
                # with ``ConstraintViolationError`` here, as the Protocol says.
                raise ConstraintViolationError(f"lists {row.id} breaks ux_lists_review")
        self._change(row.__replace__(is_review=1 if is_review else 0, updated_at=now))

    def rename(self, list_id: str, name: str, *, now: str) -> None:
        self._change(self._state.lists[list_id].__replace__(name=name, updated_at=now))

    def move(self, list_id: str, position: int, *, now: str) -> None:
        self._change(self._state.lists[list_id].__replace__(position=position, updated_at=now))

    def renumber(self, positions: Sequence[tuple[str, int]]) -> None:
        for list_id, position in positions:
            self._change(self._state.lists[list_id].__replace__(position=position))

    def archive(self, list_id: str, *, now: str) -> None:
        self._change(self._state.lists[list_id].__replace__(archived_at=now, updated_at=now))

    def restore(self, list_id: str, position: int, *, now: str) -> None:
        row = self._state.lists[list_id]
        self._change(row.__replace__(archived_at=None, position=position, updated_at=now))

    def delete(self, list_id: str) -> None:
        del self._state.lists[list_id]
        # ON DELETE SET NULL: a return keeps its reason when the column it came from goes.
        self._state.returns = [
            row.__replace__(from_list_id=None) if row.from_list_id == list_id else row
            for row in self._state.returns
        ]

    def active_card_counts(self, loop_id: str) -> dict[str, int]:
        return dict(
            Counter(
                card.list_id
                for card in self._state.cards.values()
                if card.loop_id == loop_id and card.archived_at is None
            )
        )

    def active_card_counts_for_loops(self, loop_ids: Sequence[str]) -> dict[str, int]:
        return dict(
            Counter(
                card.list_id
                for card in self._state.cards.values()
                if card.loop_id in loop_ids and card.archived_at is None
            )
        )

    def active_card_count(self, list_id: str) -> int:
        return sum(
            1
            for card in self._state.cards.values()
            if card.list_id == list_id and card.archived_at is None
        )

    def planned_card_count(self, list_id: str) -> int:
        return sum(
            1
            for card in self._state.cards.values()
            if card.list_id == list_id and card.plan_item_id is not None
        )


class FakeLoopRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, loop_id: str) -> LoopsRow | None:
        return self._state.loops.get(loop_id)

    def by_key_any_case(self, key: str) -> LoopsRow | None:
        # COLLATE NOCASE folds ASCII letters only, as ``lower`` does for the ASCII keys there are.
        wanted = key.lower()
        loops = self._state.loops.values()
        return next((loop for loop in loops if loop.key.lower() == wanted), None)

    def listing(
        self, *, include_archived: bool, include_completed: bool, stage: str | None
    ) -> list[LoopsRow]:
        found = [
            loop
            for loop in self._state.loops.values()
            if (include_archived or loop.archived_at is None)
            and (include_completed or loop.completed_at is None)
            and (not stage or loop.stage == stage)
        ]
        return sorted(
            found, key=lambda loop: (loop.completed_at is not None, loop.sequence, loop.id)
        )

    def next_sequence(self) -> int:
        return max((loop.sequence for loop in self._state.loops.values()), default=0) + 1

    def add(self, row: LoopsRow) -> None:
        if row.execution_policy not in {"gated", "analysis_gate", "autopilot"}:
            raise ConstraintError(f"loops {row.id} breaks ck_loops_execution_policy")
        for loop in self._state.loops.values():
            if row.id == loop.id or row.sequence == loop.sequence or row.key == loop.key:
                raise ConstraintError(f"loops {row.id} breaks the primary or a unique key")
        self._state.loops[row.id] = row

    def _change(self, loop_id: str, change: Callable[[LoopsRow], LoopsRow]) -> None:
        loop = self._state.loops.get(loop_id)
        if loop is not None:
            self._state.loops[loop_id] = change(loop)

    def update(self, loop_id: str, changes: LoopChanges) -> None:
        if not changes:
            raise ConstraintError("an update without a column is not SQL")
        self._change(loop_id, lambda loop: loop.__replace__(**changes))

    def complete(self, loop_id: str, *, history_id: str, now: str) -> None:
        self._change(
            loop_id,
            lambda loop: loop.__replace__(
                stage="completed",
                completed_at=now,
                history_id=history_id,
                version=loop.version + 1,
                updated_at=now,
            ),
        )

    def cancel(self, loop_id: str, *, now: str) -> None:
        self._change(
            loop_id,
            lambda loop: loop.__replace__(
                stage="cancelled", cancelled_at=now, version=loop.version + 1, updated_at=now
            ),
        )

    def archive(self, loop_id: str, *, now: str) -> None:
        self._change(
            loop_id,
            lambda loop: loop.__replace__(
                archived_at=now, version=loop.version + 1, updated_at=now
            ),
        )

    def set_stage(self, loop_id: str, stage: str, *, now: str) -> None:
        self._change(loop_id, lambda loop: loop.__replace__(stage=stage, updated_at=now))

    def set_current_plan(self, loop_id: str, plan_id: str | None, *, now: str) -> None:
        self._change(
            loop_id, lambda loop: loop.__replace__(current_plan_id=plan_id, updated_at=now)
        )

    def clear_delivery_approvals(self, loop_id: str, *, now: str) -> None:
        self._change(
            loop_id,
            lambda loop: loop.__replace__(
                implementation_approval_id=None, qa_approval_id=None, updated_at=now
            ),
        )

    @staticmethod
    def _with_approval(loop: LoopsRow, column: ApprovalColumn, value: str | None) -> LoopsRow:
        match column:
            case "analysis_approval_id":
                return loop.__replace__(analysis_approval_id=value)
            case "roadmap_approval_id":
                return loop.__replace__(roadmap_approval_id=value)
            case "implementation_approval_id":
                return loop.__replace__(implementation_approval_id=value)
            case "qa_approval_id":
                return loop.__replace__(qa_approval_id=value)

    def clear_approvals(
        self, loop_id: str, columns: Sequence[ApprovalColumn], *, now: str
    ) -> None:
        if not columns:
            raise ConstraintError("an update without a column is not SQL")
        loop = self._state.loops.get(loop_id)
        if loop is None:
            return
        for column in columns:
            loop = self._with_approval(loop, column, None)
        self._state.loops[loop_id] = loop.__replace__(updated_at=now)

    def set_approval(
        self, loop_id: str, column: ApprovalColumn, approval_id: str, *, now: str
    ) -> None:
        self._change(
            loop_id,
            lambda loop: self._with_approval(loop, column, approval_id).__replace__(
                version=loop.version + 1, updated_at=now
            ),
        )

    def accept_delivery(
        self, loop_id: str, *, implementation_approval_id: str, qa_approval_id: str, now: str
    ) -> None:
        self._change(
            loop_id,
            lambda loop: loop.__replace__(
                implementation_approval_id=implementation_approval_id,
                qa_approval_id=qa_approval_id,
                version=loop.version + 1,
                updated_at=now,
            ),
        )

    def start_qa(
        self, loop_id: str, *, implementation_approval_id: str, cycle_id: str, now: str
    ) -> None:
        self._change(
            loop_id,
            lambda loop: loop.__replace__(
                implementation_approval_id=implementation_approval_id,
                active_qa_cycle_id=cycle_id,
                version=loop.version + 1,
                updated_at=now,
            ),
        )

    def set_active_qa_cycle(self, loop_id: str, cycle_id: str, *, now: str) -> None:
        self._change(
            loop_id, lambda loop: loop.__replace__(active_qa_cycle_id=cycle_id, updated_at=now)
        )

    def set_stops(self, loop_id: str, stops_json: str | None, *, now: str) -> None:
        self._change(loop_id, lambda loop: loop.__replace__(stops_json=stops_json, updated_at=now))

    def set_work_instruction(
        self, loop_id: str, work_instruction_json: str | None, *, now: str
    ) -> None:
        self._change(
            loop_id,
            lambda loop: loop.__replace__(
                work_instruction_json=work_instruction_json, updated_at=now
            ),
        )

    def bump_version(self, loop_id: str, *, now: str) -> None:
        self._change(
            loop_id, lambda loop: loop.__replace__(version=loop.version + 1, updated_at=now)
        )


def _loops_of(state: BoardState, loop_id: str | None) -> set[str]:
    """The Loops a query covers: one, or every Loop of the board (``IN (SELECT id FROM loops)``)."""
    return set(state.loops) if loop_id is None else {loop_id}


@dataclass(frozen=True, slots=True)
class _ActivePlan:
    """A Loop's active plan: its id and the Phase and Ticket ids its payload names."""

    id: str
    phase_ids: frozenset[str]
    ticket_ids: frozenset[str]

    def holds(self, plan_id: str, row_id: str, named: frozenset[str]) -> bool:
        """The SQL's ``plan_id = p.id OR id IN (... json_each(p.payload_json ...))``."""
        return plan_id == self.id or row_id in named


def _ids(values: JsonValue) -> list[dict[str, JsonValue]]:
    """The objects of a JSON list; anything else holds none."""
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, dict)]


def _active_plan(state: BoardState, loop_id: str) -> _ActivePlan | None:
    """The Loop's active plan, or None; its payload is read as the SQL's json_each reads it."""
    plan = next(
        (row for row in state.plans.values() if row.loop_id == loop_id and row.status == "active"),
        None,
    )
    if plan is None:
        return None
    payload: JsonValue = json.loads(plan.payload_json)
    phases = _ids(payload.get("phases") if isinstance(payload, dict) else None)
    tickets = [ticket for phase in phases for ticket in _ids(phase.get("tickets"))]
    return _ActivePlan(
        id=plan.id,
        phase_ids=frozenset(str(phase.get("id")) for phase in phases),
        ticket_ids=frozenset(str(ticket.get("id")) for ticket in tickets),
    )


def _active_phases(state: BoardState, loop_id: str) -> list[LoopPhasesRow]:
    active = _active_plan(state, loop_id)
    if active is None:
        return []
    return [
        phase
        for phase in state.phases.values()
        if phase.loop_id == loop_id and active.holds(phase.plan_id, phase.id, active.phase_ids)
    ]


def _active_items(state: BoardState, loop_id: str) -> list[LoopPlanItemsRow]:
    active = _active_plan(state, loop_id)
    if active is None:
        return []
    return [
        item
        for item in state.plan_items.values()
        if item.loop_id == loop_id and active.holds(item.plan_id, item.id, active.ticket_ids)
    ]


class FakeLoopDocumentRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def current_or_approved(self, loop_id: str | None) -> list[LoopDocumentsRow]:
        loops = _loops_of(self._state, loop_id)
        found = [
            row
            for row in self._state.documents
            if row.loop_id in loops and (row.is_current == 1 or row.is_approved == 1)
        ]
        return sorted(found, key=lambda row: (row.kind, row.revision_number))

    def _of(self, loop_id: str, kind: str) -> list[LoopDocumentsRow]:
        return [row for row in self._state.documents if (row.loop_id, row.kind) == (loop_id, kind)]

    def current(self, loop_id: str, kind: str) -> LoopDocumentsRow | None:
        return next((row for row in self._of(loop_id, kind) if row.is_current == 1), None)

    def holds(self, loop_id: str, kind: str, document_id: str) -> bool:
        return any(row.id == document_id for row in self._of(loop_id, kind))

    def count(self, loop_id: str, kind: str) -> int:
        return len(self._of(loop_id, kind))

    def page(self, loop_id: str, kind: str, *, limit: int, offset: int) -> list[LoopDocumentsRow]:
        found = sorted(self._of(loop_id, kind), key=lambda row: row.revision_number, reverse=True)
        return found[offset : offset + limit]

    def next_revision(self, loop_id: str, kind: str) -> int:
        return max((row.revision_number for row in self._of(loop_id, kind)), default=0) + 1

    def _change(
        self,
        matches: Callable[[LoopDocumentsRow], bool],
        change: Callable[[LoopDocumentsRow], LoopDocumentsRow],
    ) -> None:
        self._state.documents = [
            change(row) if matches(row) else row for row in self._state.documents
        ]

    def clear_current(self, loop_id: str, kind: str) -> None:
        self._change(
            lambda row: (row.loop_id, row.kind) == (loop_id, kind),
            lambda row: row.__replace__(is_current=0),
        )

    def withdraw_approval(self, loop_id: str, kind: str) -> None:
        self._change(
            lambda row: (row.loop_id, row.kind) == (loop_id, kind),
            lambda row: row.__replace__(is_approved=0),
        )

    def add(self, row: LoopDocumentsRow) -> None:
        for known in self._state.documents:
            if known.id == row.id or (known.loop_id, known.kind, known.revision_number) == (
                row.loop_id,
                row.kind,
                row.revision_number,
            ):
                raise ConstraintError(f"loop_documents {row.id} breaks the primary or a unique key")
        if row.loop_id not in self._state.loops:
            raise ConstraintError(f"loop_documents {row.id} names a Loop that does not exist")
        if row.author_actor_type not in ACTOR_TYPES:
            raise ConstraintError(f"loop_documents {row.id} breaks the CHECK of author type")
        source = row.source_info_revision_id
        if source is not None and all(known.id != source for known in self._state.documents):
            raise ConstraintError(f"loop_documents {row.id} names an Info revision that is gone")
        same_kind = self._of(row.loop_id, row.kind)
        if (row.is_current and any(known.is_current for known in same_kind)) or (
            row.is_approved and any(known.is_approved for known in same_kind)
        ):
            raise ConstraintError(f"loop_documents {row.id} is a second current or approved one")
        self._state.documents.append(row)

    def approve(self, document_id: str) -> None:
        row = next((known for known in self._state.documents if known.id == document_id), None)
        if row is not None and any(
            known.is_approved and known.id != document_id
            for known in self._of(row.loop_id, row.kind)
        ):
            raise ConstraintError(f"loop_documents {document_id} would be a second approved one")
        self._change(
            lambda row: row.id == document_id,
            lambda row: row.__replace__(is_approved=1, status="approved"),
        )

    def request_changes(self, document_id: str) -> None:
        self._change(
            lambda row: row.id == document_id,
            lambda row: row.__replace__(is_approved=0, status="changes_requested"),
        )


class FakeLoopApprovalRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def newest_first(self, loop_id: str | None) -> list[LoopApprovalsRow]:
        loops = _loops_of(self._state, loop_id)
        # ORDER BY created_at DESC, rowid DESC: newest insertion first, then a stable sort.
        found = [row for row in reversed(self._state.approvals) if row.loop_id in loops]
        return sorted(found, key=lambda row: row.created_at, reverse=True)

    def get(self, approval_id: str) -> LoopApprovalsRow | None:
        return next((row for row in self._state.approvals if row.id == approval_id), None)

    def add(self, row: LoopApprovalsRow) -> None:
        if self.get(row.id) is not None:
            raise ConstraintError(f"loop_approvals.id {row.id} exists")
        if row.loop_id not in self._state.loops:
            raise ConstraintError(f"loop_approvals {row.id} names a Loop that does not exist")
        self._state.approvals.append(row)

    def supersede_others(self, loop_id: str, scope: str, *, keep: str, now: str) -> None:
        self._state.approvals = [
            row.__replace__(superseded_at=now)
            if row.loop_id == loop_id
            and row.scope == scope
            and row.id != keep
            and row.superseded_at is None
            else row
            for row in self._state.approvals
        ]

    def supersede(self, approval_id: str, *, now: str) -> None:
        self._state.approvals = [
            row.__replace__(superseded_at=now) if row.id == approval_id else row
            for row in self._state.approvals
        ]


class FakeLoopPlanRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, plan_id: str) -> LoopPlansRow | None:
        return self._state.plans.get(plan_id)

    def active(self, loop_id: str) -> LoopPlansRow | None:
        return next(
            (
                plan
                for plan in self._state.plans.values()
                if plan.loop_id == loop_id and plan.status == "active"
            ),
            None,
        )

    def active_by_loop(self) -> dict[str, LoopPlansRow]:
        return {
            plan.loop_id: plan
            for plan in self._state.plans.values()
            if plan.status == "active" and plan.loop_id in self._state.loops
        }

    def phase_counts(self, loop_id: str | None) -> dict[str, int]:
        loops = _loops_of(self._state, loop_id)
        phases = [phase for loop in loops for phase in _active_phases(self._state, loop)]
        return dict(Counter(phase.loop_id for phase in phases))

    def ticket_totals(self, loop_id: str | None) -> dict[str, PlanTotals]:
        loops = _loops_of(self._state, loop_id)
        totals: dict[str, PlanTotals] = {}
        for item in [item for loop in loops for item in _active_items(self._state, loop)]:
            # LEFT JOIN cards: one row per card behind the item, or one row without a card.
            cards = [card for card in self._state.cards.values() if card.plan_item_id == item.id]
            done = sum(1 for card in cards if card.completed_at is not None)
            before = totals.get(item.loop_id, PlanTotals(total=0, completed=0))
            totals[item.loop_id] = PlanTotals(
                total=before.total + max(len(cards), 1), completed=before.completed + done
            )
        return totals

    def next_revision(self, loop_id: str) -> int:
        revisions = [
            plan.revision_number for plan in self._state.plans.values() if plan.loop_id == loop_id
        ]
        return max(revisions, default=0) + 1

    def add(self, row: LoopPlansRow) -> None:
        for plan in self._state.plans.values():
            if plan.id == row.id or (
                plan.loop_id == row.loop_id and plan.revision_number == row.revision_number
            ):
                raise ConstraintError(f"loop_plans {row.id} breaks the primary or a unique key")
        if row.loop_id not in self._state.loops:
            raise ConstraintError(f"loop_plans {row.id} names a Loop that does not exist")
        self._state.plans[row.id] = row

    def attach_revisions(
        self, plan_id: str, *, roadmap_ai_revision_id: str, roadmap_revision_id: str
    ) -> None:
        plan = self._state.plans.get(plan_id)
        if plan is not None:
            self._state.plans[plan_id] = plan.__replace__(
                roadmap_ai_revision_id=roadmap_ai_revision_id,
                roadmap_revision_id=roadmap_revision_id,
            )

    def activate(self, loop_id: str, plan_id: str, *, approval_id: str | None, now: str) -> None:
        for plan in list(self._state.plans.values()):
            if plan.loop_id == loop_id and plan.status == "active" and plan.id != plan_id:
                self._state.plans[plan.id] = plan.__replace__(
                    status="superseded", superseded_at=now
                )
        plan = self._state.plans.get(plan_id)
        if plan is None:
            return
        if plan.status != "active" and self.active(plan.loop_id) is not None:
            # ux_loop_plans_active: one active plan per Loop.
            raise ConstraintError(f"loop_plans {plan_id} would be a second active plan")
        self._state.plans[plan_id] = plan.__replace__(
            status="active",
            approval_id=approval_id,
            activated_at=plan.activated_at if plan.activated_at is not None else now,
        )

    def retire(self, loop_id: str, *, now: str) -> None:
        for plan in list(self._state.plans.values()):
            if plan.loop_id == loop_id and plan.status == "active":
                self._state.plans[plan.id] = plan.__replace__(
                    status="superseded", superseded_at=now
                )


class FakeLoopPhaseRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, loop_id: str, phase_id: str) -> LoopPhasesRow | None:
        phase = self._state.phases.get(phase_id)
        return phase if phase is not None and phase.loop_id == loop_id else None

    def of_active_plan(self, loop_id: str) -> list[LoopPhasesRow]:
        # ORDER BY number: ties keep insertion (rowid) order.
        return sorted(_active_phases(self._state, loop_id), key=lambda phase: phase.number)

    def of_active_plans(self, loop_ids: Sequence[str]) -> list[LoopPhasesRow]:
        # ORDER BY loop_id, number: ties keep insertion (rowid) order.
        phases = [phase for loop_id in loop_ids for phase in _active_phases(self._state, loop_id)]
        return sorted(phases, key=lambda phase: (phase.loop_id, phase.number))

    def _check_number(self, row: LoopPhasesRow) -> None:
        for phase in self._state.phases.values():
            if phase.id != row.id and (phase.plan_id, phase.number) == (row.plan_id, row.number):
                raise ConstraintError(f"loop_phases {row.id} repeats a number of its plan")

    def add(self, row: LoopPhasesRow) -> None:
        if row.id in self._state.phases:
            raise ConstraintError(f"loop_phases.id {row.id} exists")
        if row.loop_id not in self._state.loops:
            raise ConstraintError(f"loop_phases {row.id} names a Loop that does not exist")
        self._check_number(row)
        self._state.phases[row.id] = row

    def update(self, row: LoopPhasesRow) -> None:
        phase = self._state.phases.get(row.id)
        if phase is None:
            return
        self._check_number(row)
        self._state.phases[row.id] = phase.__replace__(
            plan_id=row.plan_id,
            number=row.number,
            name=row.name,
            objective=row.objective,
            entry_conditions_json=row.entry_conditions_json,
            exit_conditions_json=row.exit_conditions_json,
        )


class FakeLoopPlanItemRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, loop_id: str, item_id: str) -> LoopPlanItemsRow | None:
        item = self._state.plan_items.get(item_id)
        return item if item is not None and item.loop_id == loop_id else None

    def next_sequence(self, loop_id: str, phase_number: int) -> int:
        sequences = [
            item.ticket_sequence
            for item in self._state.plan_items.values()
            if item.loop_id == loop_id and item.phase_number == phase_number
        ]
        return max(sequences, default=0) + 1

    def _check_unique(self, row: LoopPlanItemsRow) -> None:
        for item in self._state.plan_items.values():
            if item.id == row.id:
                continue
            if item.key == row.key or (item.phase_id, item.ticket_sequence) == (
                row.phase_id,
                row.ticket_sequence,
            ):
                raise ConstraintError(f"loop_plan_items {row.id} repeats a key or a sequence")

    def add(self, row: LoopPlanItemsRow) -> None:
        if row.id in self._state.plan_items:
            raise ConstraintError(f"loop_plan_items.id {row.id} exists")
        if row.loop_id not in self._state.loops:
            raise ConstraintError(f"loop_plan_items {row.id} names a Loop that does not exist")
        self._check_unique(row)
        self._state.plan_items[row.id] = row

    def update(self, row: LoopPlanItemsRow) -> None:
        item = self._state.plan_items.get(row.id)
        if item is None:
            return
        changed = item.__replace__(
            plan_id=row.plan_id,
            phase_id=row.phase_id,
            phase_number=row.phase_number,
            title=row.title,
            objective=row.objective,
            instructions=row.instructions,
            required_actor=row.required_actor,
            execution_mode=row.execution_mode,
            priority=row.priority,
            acceptance_criteria_json=row.acceptance_criteria_json,
            expected_evidence_json=row.expected_evidence_json,
            human_action_reason=row.human_action_reason,
            human_instructions=row.human_instructions,
            summary=row.summary,
            workplace=row.workplace,
            waiting_for=row.waiting_for,
            waiting_reason=row.waiting_reason,
            face=row.face,
        )
        self._check_unique(changed)
        self._state.plan_items[row.id] = changed

    def approved_faces(self, limit: int) -> list[LoopPlanItemsRow]:
        plans = self._state.plans
        approvals = {row.id: row for row in self._state.approvals if row.decision == "approved"}

        def approval_of(item: LoopPlanItemsRow) -> LoopApprovalsRow | None:
            plan = plans.get(item.plan_id)
            return approvals.get(plan.approval_id or "") if plan is not None else None

        found = [
            (approval, item)
            for item in self._state.plan_items.values()
            if item.face and (approval := approval_of(item)) is not None
        ]
        # Newest approval first (created_at, then id, both descending), then in plan order.
        found.sort(key=lambda pair: (pair[1].phase_number, pair[1].ticket_sequence, pair[1].key))
        found.sort(key=lambda pair: (pair[0].created_at, pair[0].id), reverse=True)
        return [item for _, item in found[:limit]]

    def active_with_cards(self, loop_id: str) -> list[PlannedItem]:
        return _items_with_cards(self._state, [loop_id])

    def active_with_cards_of_loops(self, loop_ids: Sequence[str]) -> list[PlannedItem]:
        return _items_with_cards(self._state, sorted(set(loop_ids)))


def _items_with_cards(state: BoardState, loop_ids: Sequence[str]) -> list[PlannedItem]:
    """The active plan's items of each Loop in turn, by Phase number, Ticket sequence and key, each
    joined to its cards as ``active_with_cards`` reads them."""
    found: list[PlannedItem] = []
    for loop_id in loop_ids:
        items = sorted(
            _active_items(state, loop_id),
            key=lambda item: (item.phase_number, item.ticket_sequence, item.key),
        )
        for item in items:
            # LEFT JOIN cards: one row per card published from the item, or one without a card.
            cards = [card for card in state.cards.values() if card.plan_item_id == item.id]
            found += [
                PlannedItem(
                    item=item,
                    card_id=card.id,
                    completed_at=card.completed_at,
                    waiting_for=card.waiting_for,
                    workplace=card.workplace,
                )
                for card in cards
            ] or [PlannedItem(item=item, card_id=None, completed_at=None)]
    return found


class FakeLoopDependencyRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def for_loop(self, loop_id: str) -> list[LoopDependenciesRow]:
        return [edge for edge in self._state.dependencies if edge.loop_id == loop_id]

    def for_loops(self, loop_ids: Sequence[str]) -> list[LoopDependenciesRow]:
        # ORDER BY loop_id, rowid: the list keeps insertion order.
        edges = [edge for edge in self._state.dependencies if edge.loop_id in loop_ids]
        return sorted(edges, key=lambda edge: edge.loop_id)

    def clear(self, loop_id: str) -> None:
        self._state.dependencies = [
            edge for edge in self._state.dependencies if edge.loop_id != loop_id
        ]

    def add(self, row: LoopDependenciesRow) -> None:
        def edge(row: LoopDependenciesRow) -> tuple[str, str, str, str, str]:
            return row.plan_id, row.source_type, row.source_id, row.target_type, row.target_id

        # INSERT OR IGNORE: an edge the plan already has (or a repeated id) is not added again.
        for known in self._state.dependencies:
            if known.id == row.id or edge(known) == edge(row):
                return
        self._state.dependencies.append(row)


QA_OPEN = ("pending", "instructions_ready", "in_progress")


class FakeLoopQaRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def cycles(self, loop_id: str | None) -> list[LoopQaCyclesRow]:
        loops = _loops_of(self._state, loop_id)
        found = [cycle for cycle in self._state.qa_cycles.values() if cycle.loop_id in loops]
        return sorted(found, key=lambda cycle: cycle.cycle_number)

    def supersede_open(self, loop_id: str, *, now: str) -> None:
        for cycle in list(self._state.qa_cycles.values()):
            if cycle.loop_id == loop_id and cycle.status in QA_OPEN:
                self._state.qa_cycles[cycle.id] = cycle.__replace__(
                    status="superseded", updated_at=now
                )

    def add(self, row: LoopQaCyclesRow) -> None:
        if row.id in self._state.qa_cycles:
            raise ConstraintError(f"loop_qa_cycles.id {row.id} exists")
        if row.instruction_revision < 0:
            raise ConstraintError(f"loop_qa_cycles {row.id} breaks the CHECK of its revision")
        self._state.qa_cycles[row.id] = row

    def set_instructions(
        self,
        cycle_id: str,
        *,
        ai_json: str,
        human_json: str,
        revision: int,
        run_id: str | None,
        baseline: str,
        now: str,
    ) -> None:
        if run_id is not None and run_id not in self._state.generation_runs:
            raise ConstraintError(f"loop_qa_cycles {cycle_id} names a run that does not exist")
        if revision < 0:
            raise ConstraintError(f"loop_qa_cycles {cycle_id} breaks the CHECK of its revision")
        cycle = self._state.qa_cycles.get(cycle_id)
        if cycle is not None:
            self._state.qa_cycles[cycle_id] = cycle.__replace__(
                status="instructions_ready",
                ai_instructions_json=ai_json,
                human_instructions_json=human_json,
                instruction_revision=revision,
                generation_run_id=run_id,
                delivery_baseline=baseline,
                updated_at=now,
            )

    def mark_in_progress(self, cycle_id: str, *, now: str) -> None:
        cycle = self._state.qa_cycles.get(cycle_id)
        if cycle is not None:
            self._state.qa_cycles[cycle_id] = cycle.__replace__(
                status="in_progress", updated_at=now
            )

    def decide(self, cycle_id: str, *, status: str, actor_id: str, note: str, now: str) -> None:
        cycle = self._state.qa_cycles.get(cycle_id)
        if cycle is not None:
            self._state.qa_cycles[cycle_id] = cycle.__replace__(
                status=status,
                decided_at=now,
                decided_by_actor_id=actor_id,
                decision_note=note,
                updated_at=now,
            )

    def results(self, cycle_id: str) -> list[LoopQaResultsRow]:
        found = [row for row in self._state.qa_results if row.cycle_id == cycle_id]
        return sorted(found, key=lambda row: row.created_at)

    def add_result(self, row: LoopQaResultsRow) -> None:
        if row.cycle_id not in self._state.qa_cycles:
            raise ConstraintError("FOREIGN KEY constraint failed")
        self._state.qa_results.append(row)

    def approve_not_applicable(
        self, cycle_id: str, scenario_id: str, *, actor_id: str, note: str
    ) -> None:
        self._state.qa_results = [
            row.__replace__(disposition_approved_by_actor_id=actor_id, disposition_note=note)
            if row.cycle_id == cycle_id
            and row.scenario_id == scenario_id
            and row.status == "not_applicable"
            else row
            for row in self._state.qa_results
        ]


def _assigned_as_asked(card: CardsRow, assignee: AssigneeFilter | None) -> bool:
    match assignee:
        case "unassigned":
            return card.assignee_actor_id is None
        case AssignedTo(actor_id=actor_id):
            return card.assignee_actor_id == actor_id
        case None:
            return True


def _sort_value(card: CardsRow, sort: CardSort) -> tuple[int, int | str]:
    """SQLite's order of a column: NULL first, then numbers or text (BINARY, code point order)."""
    match sort:
        case "position":
            return 1, card.position
        case "created_at":
            return 1, card.created_at
        case "updated_at":
            return 1, card.updated_at
        case "title":
            return 1, card.title
        case "due_at":
            return (0, "") if card.due_at is None else (1, card.due_at)


def _first_list(state: BoardState, loop_id: str) -> ListsRow | None:
    """The Loop's first unarchived list by position and id, as ``_ACTIVE_FOR_LOOP`` orders them."""
    rows = [
        row for row in state.lists.values() if row.loop_id == loop_id and row.archived_at is None
    ]
    return min(rows, key=_display_order, default=None)


def _logged_on_card(state: BoardState, card_id: str, action: str, actor_id: str) -> list[str]:
    """When ``actor_id`` logged ``action`` on the card: the ``timestamp`` of each entry."""
    return [
        entry.timestamp
        for entry in state.activity
        if (entry.entity_type, entry.entity_id, entry.action, entry.actor_id)
        == ("card", card_id, action, actor_id)
    ]


def _reported_since(state: BoardState, card_id: str, actor_id: str, taken_at: str) -> bool:
    """The two ``NOT EXISTS``: the actor's comment, or a wait it set, at ``taken_at`` or later."""
    commented = any(
        row.card_id == card_id and row.actor_id == actor_id and row.created_at >= taken_at
        for row in state.comments.values()
    )
    waits = _logged_on_card(state, card_id, "card.wait_set", actor_id)
    return commented or any(timestamp >= taken_at for timestamp in waits)


def _takeable_loop(state: BoardState, card: CardsRow) -> LoopsRow | None:
    """The card's Loop when a move can have taken the card, else None: the ``WHERE`` that
    ``_UNREPORTED_BY`` and ``_UNREPORTED_SINCE`` share, without the activity log."""
    loop = state.loops.get(card.loop_id)
    if loop is None or card.completed_at is not None or card.archived_at is not None:
        return None
    if (loop.completed_at, loop.archived_at, loop.cancelled_at) != (None, None, None):
        return None
    first = _first_list(state, card.loop_id)
    if first is not None and card.list_id == first.id:  # c.list_id IS NOT (first list)
        return None
    return loop


def _first_key_moves(state: BoardState, card_id: str) -> dict[str, str]:
    """Each key's first ``card.moved`` on the card, by actor id: the ``taken`` rows of
    ``_UNREPORTED_SINCE`` (``actor_type = 'agent'``, ``GROUP BY c.id, a.actor_id``, ``MIN``)."""
    first: dict[str, str] = {}
    for entry in state.activity:
        if (entry.entity_type, entry.entity_id, entry.action, entry.actor_type) != (
            "card",
            card_id,
            "card.moved",
            "agent",
        ):
            continue
        known = first.get(entry.actor_id)
        if known is None or entry.timestamp < known:  # text, compared as SQLite's BINARY does
            first[entry.actor_id] = entry.timestamp
    return first


class FakeCardRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, card_id: str) -> CardsRow | None:
        return self._state.cards.get(card_id)

    def by_key(self, ticket_key: str) -> CardsRow | None:
        return next(
            (card for card in self._state.cards.values() if card.ticket_key == ticket_key), None
        )

    def by_key_any_case(self, ticket_key: str) -> CardsRow | None:
        # COLLATE NOCASE folds ASCII letters only, as ``lower`` does for the ASCII keys there are.
        wanted = ticket_key.lower()
        return next(
            (
                card
                for card in self._state.cards.values()
                if card.ticket_key is not None and card.ticket_key.lower() == wanted
            ),
            None,
        )

    def by_id_prefix(self, prefix: str) -> list[CardsRow]:
        found = (card for card in self._state.cards.values() if card.id.startswith(prefix))
        return sorted(found, key=lambda card: card.id)

    def _label_matches(self, card_id: str, label: str) -> bool:
        for link in self._state.card_labels:
            row = self._state.labels.get(link.label_id)
            if link.card_id == card_id and row is not None and label in {row.id, row.name}:
                return True
        return False

    def _matches(self, card: CardsRow, query: CardQuery) -> bool:
        pattern = f"%{query.contains}%"
        checks = (
            card.loop_id == query.loop_id,
            query.include_archived or card.archived_at is None,
            not query.list_id or card.list_id == query.list_id,
            not query.contains
            or like(card.title, pattern)
            or like(card.description, pattern),
            not query.label or self._label_matches(card.id, query.label),
            not query.priority or card.priority == query.priority,
            not query.due_before
            or (card.due_at is not None and card.due_at <= query.due_before),
            not query.overdue_at
            or (
                card.due_at is not None
                and card.due_at < query.overdue_at
                and card.completed_at is None
            ),
            query.completed is None or (card.completed_at is not None) == query.completed,
            _assigned_as_asked(card, query.assignee),
        )
        return all(checks)

    def count(self, query: CardQuery) -> int:
        return sum(1 for card in self._state.cards.values() if self._matches(card, query))

    def page(
        self, query: CardQuery, *, sort: CardSort, descending: bool, limit: int, offset: int
    ) -> list[CardsRow]:
        found = sorted(
            (card for card in self._state.cards.values() if self._matches(card, query)),
            key=lambda card: card.id,
        )
        found.sort(key=lambda card: _sort_value(card, sort), reverse=descending)
        return found[offset : offset + limit]

    def board_tickets(self, *, contains: str | None, limit: int) -> list[BoardTicket]:
        pattern = f"%{contains}%"
        found: list[BoardTicket] = []
        for card in self._state.cards.values():
            loop = self._state.loops.get(card.loop_id)
            if loop is None or card.archived_at is not None:
                continue
            if loop.completed_at is not None or loop.archived_at is not None:
                continue
            if contains and not (
                like(card.title, pattern)
                or (card.ticket_key is not None and like(card.ticket_key, pattern))
            ):
                continue
            found.append(
                BoardTicket(
                    card=card, loop_key=loop.key, loop_name=loop.name, loop_stage=loop.stage
                )
            )
        found.sort(
            key=lambda ticket: (
                self._state.loops[ticket.card.loop_id].sequence,
                ticket.card.position,
                ticket.card.id,
            )
        )
        return found[:limit]

    def unreported_by(self, actor_id: str) -> list[UnreportedTicket]:
        state = self._state
        found: list[UnreportedTicket] = []
        for card in state.cards.values():
            loop = _takeable_loop(state, card)
            if loop is None:
                continue
            moves = _logged_on_card(state, card.id, "card.moved", actor_id)
            if not moves:  # the inner JOIN activity_log: no move by the actor, no row
                continue
            taken_at = min(moves)  # MIN(a.timestamp): text, compared as SQLite's BINARY does
            if _reported_since(state, card.id, actor_id, taken_at):
                continue
            found.append(
                UnreportedTicket(
                    card=card,
                    loop_id=card.loop_id,
                    loop_key=loop.key,
                    loop_name=loop.name,
                    taken_at=taken_at,
                )
            )
        found.sort(key=lambda ticket: (ticket.taken_at, ticket.card.id))
        return found

    def unreported_since(self, card_ids: Sequence[str]) -> dict[str, str | None]:
        state = self._state
        found: dict[str, str | None] = dict.fromkeys(card_ids, None)
        for card_id in found:
            card = state.cards.get(card_id)  # an unknown id: no row, so None
            if card is None or _takeable_loop(state, card) is None:
                continue
            owed = [
                taken_at
                for actor_id, taken_at in _first_key_moves(state, card_id).items()
                if not _reported_since(state, card_id, actor_id, taken_at)
            ]
            found[card_id] = min(owed, default=None)  # the outer MIN(t.taken_at)
        return found

    def positions(self, list_id: str, *, exclude: str | None = None) -> list[tuple[str, int]]:
        found = [
            card
            for card in self._state.cards.values()
            if card.list_id == list_id and card.archived_at is None and card.id != exclude
        ]
        found.sort(key=lambda card: (card.position, card.id))
        return [(card.id, card.position) for card in found]

    def highest_position(self, list_id: str) -> int:
        cards = self._state.cards.values()
        return max((card.position for card in cards if card.list_id == list_id), default=0)

    def renumber(self, positions: Sequence[tuple[str, int]]) -> None:
        for card_id, position in positions:
            self._state.cards[card_id] = self._state.cards[card_id].__replace__(position=position)

    def add(self, row: CardsRow) -> None:
        if row.id in self._state.cards:
            raise ConstraintError(f"cards.id {row.id} exists")
        if row.list_id not in self._state.lists or row.loop_id not in self._state.loops:
            raise ConstraintError(f"cards {row.id} names a list or Loop that does not exist")
        if (
            row.kind not in CARD_KINDS
            or row.required_actor not in REQUIRED_ACTORS
            or row.execution_mode not in EXECUTION_MODES
        ):
            raise ConstraintError(f"cards {row.id} breaks a CHECK of kind, actor or mode")
        if not _assignee_type_holds(row.assignee_type) or row.version < 1:
            raise ConstraintError(f"cards {row.id} breaks a CHECK of assignee type or version")
        self._state.cards[row.id] = row

    def _change(self, card_id: str, change: Callable[[CardsRow], CardsRow]) -> None:
        card = self._state.cards.get(card_id)
        if card is not None:
            self._state.cards[card_id] = change(card)

    def update(self, card_id: str, changes: CardChanges) -> None:
        if not changes:
            raise ConstraintError("an update without a column is not SQL")
        if not _assignee_type_holds(changes.get("assignee_type")):
            raise ConstraintError(f"cards {card_id} breaks the CHECK of assignee type")
        self._change(card_id, lambda card: card.__replace__(**changes))

    def sync_plan_item(self, item: LoopPlanItemsRow, *, now: str, summary_basis: str) -> None:
        card = self._state.cards.get(item.id)
        if card is None or card.plan_item_id != item.id:
            return
        if item.summary:  # an empty plan summary keeps the card's, as the SQL CASE does
            card = card.__replace__(
                summary=item.summary, summary_source="plan", summary_basis_sha256=summary_basis
            )
        if item.face:  # and so does an empty plan face
            card = card.__replace__(face=item.face)
        self._state.cards[item.id] = card.__replace__(
            title=item.title,
            description=item.instructions,
            required_actor=item.required_actor,
            execution_mode=item.execution_mode,
            human_action_reason=item.human_action_reason,
            human_instructions=item.human_instructions,
            phase_id=item.phase_id,
            updated_at=now,
        )

    def move(self, card_id: str, list_id: str, position: int, *, now: str) -> None:
        self._change(
            card_id,
            lambda card: card.__replace__(
                list_id=list_id, position=position, version=card.version + 1, updated_at=now
            ),
        )

    def archive(self, card_id: str, *, now: str) -> None:
        self._change(
            card_id,
            lambda card: card.__replace__(
                archived_at=now, updated_at=now, version=card.version + 1
            ),
        )

    def restore(self, card_id: str, position: int, *, now: str) -> None:
        self._change(
            card_id,
            lambda card: card.__replace__(
                archived_at=None, position=position, updated_at=now, version=card.version + 1
            ),
        )

    def manual(self, loop_id: str) -> list[CardsRow]:
        return sorted(
            (
                card
                for card in self._state.cards.values()
                if card.loop_id == loop_id and card.kind == "manual"
            ),
            key=lambda card: (card.created_at, card.id),
        )

    def manual_of_loops(self, loop_ids: Sequence[str]) -> list[CardsRow]:
        return sorted(
            (
                card
                for card in self._state.cards.values()
                if card.loop_id in loop_ids and card.kind == "manual"
            ),
            key=lambda card: (card.loop_id, card.created_at, card.id),
        )

    def planned(self, loop_id: str) -> list[CardsRow]:
        return sorted(
            (
                card
                for card in self._state.cards.values()
                if card.loop_id == loop_id and card.plan_item_id is not None
            ),
            key=lambda card: (card.created_at, card.id),
        )

    def additions(self, card_ids: Sequence[str]) -> dict[str, int]:
        state = self._state
        found: dict[str, int] = {}
        for card_id in card_ids:
            found[card_id] = (
                sum(1 for row in state.comments.values() if row.card_id == card_id)
                + sum(1 for row in state.checklists.values() if row.card_id == card_id)
                + sum(1 for row in state.attachments.values() if row.card_id == card_id)
                + sum(1 for row in state.card_notes if row.card_id == card_id)
                + sum(1 for row in state.discussions.values() if row.card_id == card_id)
            )
        return found

    def delete(self, card_id: str) -> None:
        # ON DELETE CASCADE for the rows that name the card; SET NULL for a QA cycle's card.
        state = self._state
        state.cards.pop(card_id, None)
        state.card_labels = [row for row in state.card_labels if row.card_id != card_id]
        checklists = {row.id for row in state.checklists.values() if row.card_id == card_id}
        state.checklists = {
            key: row for key, row in state.checklists.items() if row.id not in checklists
        }
        state.checklist_items = {
            key: row
            for key, row in state.checklist_items.items()
            if row.checklist_id not in checklists
        }
        state.comments = {k: row for k, row in state.comments.items() if row.card_id != card_id}
        state.attachments = {
            key: row for key, row in state.attachments.items() if row.card_id != card_id
        }
        state.card_notes = [row for row in state.card_notes if row.card_id != card_id]
        state.returns = [row for row in state.returns if row.card_id != card_id]
        # A POC decision outlives the Ticket it was taken on and the one its feedback became.
        state.poc_decisions = [
            row.__replace__(
                card_id=None if row.card_id == card_id else row.card_id,
                feedback_card_id=(
                    None if row.feedback_card_id == card_id else row.feedback_card_id
                ),
            )
            for row in state.poc_decisions
        ]
        gone = {key for key, row in state.discussions.items() if row.card_id == card_id}
        state.discussions = {
            key: row for key, row in state.discussions.items() if key not in gone
        }
        # A read marker goes with its thread; a message that pointed at the card keeps its words.
        state.discussion_reads = {
            key: row for key, row in state.discussion_reads.items() if key[0] not in gone
        }
        state.discussion_reference = {
            key: row for key, row in state.discussion_reference.items() if key not in gone
        }
        state.discussion_messages = [
            row.__replace__(ref_card_id=None) if row.ref_card_id == card_id else row
            for row in state.discussion_messages
        ]
        state.qa_cycles = {
            key: row.__replace__(card_id=None) if row.card_id == card_id else row
            for key, row in state.qa_cycles.items()
        }

    def completed_tickets(self, loop_id: str) -> int:
        return sum(
            1
            for card in self._state.cards.values()
            if card.loop_id == loop_id
            and card.kind in {"ticket", "qa"}
            and card.completed_at is not None
        )

    def progress(self, loop_id: str | None) -> dict[str, TicketProgress]:
        loops = _loops_of(self._state, loop_id)
        # kind = 'manual' AND loop_id IN (SELECT id FROM loops WHERE current_plan_id IS NULL)
        planless = {row.id for row in self._state.loops.values() if row.current_plan_id is None}
        found: dict[str, TicketProgress] = {}
        for card in self._state.cards.values():
            counted = card.kind == "ticket" or (
                card.kind == "manual" and card.loop_id in planless
            )
            if card.loop_id not in loops or not counted:
                continue
            before = found.get(
                card.loop_id, TicketProgress(total=0, completed=0, archived_incomplete=0)
            )
            found[card.loop_id] = TicketProgress(
                total=before.total + 1,
                completed=before.completed + (card.completed_at is not None),
                archived_incomplete=before.archived_incomplete
                + (card.archived_at is not None and card.completed_at is None),
            )
        return found

    def labels(self, card_ids: Sequence[str]) -> dict[str, list[LabelsRow]]:
        found: dict[str, list[LabelsRow]] = {card_id: [] for card_id in card_ids}
        for link in self._state.card_labels:
            label = self._state.labels.get(link.label_id)
            if link.card_id in found and label is not None:
                found[link.card_id].append(label)
        return {card_id: sorted(rows, key=lambda row: row.name) for card_id, rows in found.items()}

    def set_labels(self, card_id: str, label_ids: Sequence[str]) -> None:
        kept = [link for link in self._state.card_labels if link.card_id != card_id]
        for label_id in label_ids:
            if label_id not in self._state.labels:
                raise ConstraintError(f"card_labels.label_id {label_id} does not exist")
            link = CardLabelsRow(card_id=card_id, label_id=label_id)
            if link not in kept:  # INSERT OR IGNORE
                kept.append(link)
        self._state.card_labels = kept

    def counts(self, card_ids: Sequence[str]) -> dict[str, CardCounts]:
        found: dict[str, CardCounts] = {}
        for card_id in card_ids:
            checklists = {
                row.id for row in self._state.checklists.values() if row.card_id == card_id
            }
            items = [
                item
                for item in self._state.checklist_items.values()
                if item.checklist_id in checklists
            ]
            found[card_id] = CardCounts(
                checklist_total=len(items),
                checklist_completed=sum(item.completed for item in items),
                comment_count=sum(
                    1 for comment in self._state.comments.values() if comment.card_id == card_id
                ),
            )
        return found


class FakeBoardIdempotencyRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, actor_id: str, key: str) -> IdempotencyRecordsRow | None:
        return self._state.idempotency.get((actor_id, key))

    def delete(self, actor_id: str, key: str) -> None:
        self._state.idempotency.pop((actor_id, key), None)

    def put(self, row: IdempotencyRecordsRow) -> None:
        # INSERT OR REPLACE: the record held for the same actor and key is replaced.
        self._state.idempotency[(row.actor_id, row.idempotency_key)] = row


def _matches(entry: ActivityLogRow, query: ActivityQuery) -> bool:
    return (
        query.get("entity_type", entry.entity_type) == entry.entity_type
        and query.get("entity_id", entry.entity_id) == entry.entity_id
        and query.get("actor_type", entry.actor_type) == entry.actor_type
        and query.get("action", entry.action) == entry.action
    )


class FakeActivityRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def add(self, entry: ActivityLogRow) -> None:
        if any(row.id == entry.id for row in self._state.activity):
            raise ConstraintError(f"activity_log.id {entry.id} exists")
        self._state.activity.append(entry)

    def _hidden(self, entry: ActivityLogRow, query: ActivityQuery) -> bool:
        """The SQL's ``private_reader`` filter: an entry about a private thread the reader takes
        no part in."""
        reader = query.get("private_reader")
        thread = self._state.discussions.get(entry.entity_id)
        if reader is None or entry.entity_type != "discussion" or thread is None:
            return False
        return thread.visibility == "private" and not any(
            p.discussion_id == thread.id and p.participant_id == reader
            for p in self._state.participants
        )

    def _kept(self, entry: ActivityLogRow, query: ActivityQuery) -> bool:
        return _matches(entry, query) and not self._hidden(entry, query)

    def count(self, query: ActivityQuery) -> int:
        return sum(1 for entry in self._state.activity if self._kept(entry, query))

    def page(self, query: ActivityQuery, *, limit: int, offset: int) -> list[ActivityLogRow]:
        found = [entry for entry in self._state.activity if self._kept(entry, query)]
        # ORDER BY timestamp DESC, id: the tie-break first, then the stable descending sort.
        found.sort(key=lambda entry: entry.id)
        found.sort(key=lambda entry: entry.timestamp, reverse=True)
        return found[offset : offset + limit]


class FakeLabelRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def all(self) -> list[LabelsRow]:
        return sorted(self._state.labels.values(), key=lambda row: row.name)

    def get(self, label_id: str) -> LabelsRow | None:
        return self._state.labels.get(label_id)

    def find(self, reference: str) -> LabelsRow | None:
        return next(
            (row for row in self._state.labels.values() if reference in {row.id, row.name}), None
        )

    def by_name(self, name: str) -> LabelsRow | None:
        return next((row for row in self._state.labels.values() if row.name == name), None)

    def _name_taken(self, name: str, *, other_than: str) -> bool:
        return any(
            label.name == name and label.id != other_than for label in self._state.labels.values()
        )

    def add(self, row: LabelsRow) -> None:
        if row.id in self._state.labels:
            raise ConstraintError(f"labels.id {row.id} exists")
        if self._name_taken(row.name, other_than=row.id):
            raise ConstraintError(f"labels.name {row.name} exists")
        self._state.labels[row.id] = row

    def update(self, label_id: str, changes: LabelChanges) -> None:
        if not changes:
            raise ConstraintError("an update without a column is not SQL")
        row = self._state.labels.get(label_id)
        if row is None:
            return
        if "name" in changes and self._name_taken(changes["name"], other_than=label_id):
            raise ConstraintError(f"labels.name {changes['name']} exists")
        self._state.labels[label_id] = row.__replace__(**changes)

    def delete(self, label_id: str) -> None:
        self._state.labels.pop(label_id, None)
        # ON DELETE CASCADE: the cards that carried the label lose it.
        self._state.card_labels = [
            link for link in self._state.card_labels if link.label_id != label_id
        ]


def _by_position(rows: Iterable[ChecklistsRow]) -> list[ChecklistsRow]:
    return sorted(rows, key=lambda row: (row.position, row.id))


def _items_by_position(rows: Iterable[ChecklistItemsRow]) -> list[ChecklistItemsRow]:
    return sorted(rows, key=lambda row: (row.position, row.id))


class FakeChecklistRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, checklist_id: str) -> ChecklistsRow | None:
        return self._state.checklists.get(checklist_id)

    def for_card(self, card_id: str) -> list[ChecklistsRow]:
        return _by_position(
            row for row in self._state.checklists.values() if row.card_id == card_id
        )

    def renumber(self, positions: Sequence[tuple[str, int]]) -> None:
        for checklist_id, position in positions:
            row = self._state.checklists.get(checklist_id)
            if row is not None:
                self._state.checklists[checklist_id] = row.__replace__(position=position)

    def add(self, row: ChecklistsRow) -> None:
        if row.id in self._state.checklists:
            raise ConstraintError(f"checklists.id {row.id} exists")
        if row.card_id not in self._state.cards:
            raise ConstraintError(f"checklists.card_id {row.card_id} does not exist")
        self._state.checklists[row.id] = row

    def rename(self, checklist_id: str, title: str) -> None:
        row = self._state.checklists.get(checklist_id)
        if row is not None:
            self._state.checklists[checklist_id] = row.__replace__(title=title)

    def delete(self, checklist_id: str) -> None:
        self._state.checklists.pop(checklist_id, None)
        # ON DELETE CASCADE: the items go with their checklist.
        self._state.checklist_items = {
            item_id: item
            for item_id, item in self._state.checklist_items.items()
            if item.checklist_id != checklist_id
        }


class FakeChecklistItemRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, item_id: str) -> ChecklistItemsRow | None:
        return self._state.checklist_items.get(item_id)

    def for_card(self, card_id: str) -> list[ChecklistItemsRow]:
        # The JOIN: items whose checklist belongs to the card.
        checklists = {
            row.id for row in self._state.checklists.values() if row.card_id == card_id
        }
        return _items_by_position(
            item
            for item in self._state.checklist_items.values()
            if item.checklist_id in checklists
        )

    def for_checklist(self, checklist_id: str) -> list[ChecklistItemsRow]:
        return _items_by_position(
            item
            for item in self._state.checklist_items.values()
            if item.checklist_id == checklist_id
        )

    def renumber(self, positions: Sequence[tuple[str, int]]) -> None:
        for item_id, position in positions:
            row = self._state.checklist_items.get(item_id)
            if row is not None:
                self._state.checklist_items[item_id] = row.__replace__(position=position)

    def add(self, row: ChecklistItemsRow) -> None:
        if row.id in self._state.checklist_items:
            raise ConstraintError(f"checklist_items.id {row.id} exists")
        if row.checklist_id not in self._state.checklists:
            raise ConstraintError(
                f"checklist_items.checklist_id {row.checklist_id} does not exist"
            )
        self._state.checklist_items[row.id] = row

    def update(self, item_id: str, changes: ChecklistItemChanges) -> None:
        if not changes:
            raise ConstraintError("an update without a column is not SQL")
        row = self._state.checklist_items.get(item_id)
        if row is not None:
            self._state.checklist_items[item_id] = row.__replace__(**changes)

    def delete(self, item_id: str) -> None:
        self._state.checklist_items.pop(item_id, None)


class FakeCommentRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, comment_id: str) -> CommentsRow | None:
        return self._state.comments.get(comment_id)

    def for_card(self, card_id: str) -> list[CommentsRow]:
        # ORDER BY created_at, rowid: a stable sort over the insertion (rowid) order.
        return sorted(
            (row for row in self._state.comments.values() if row.card_id == card_id),
            key=lambda row: row.created_at,
        )

    def add(self, row: CommentsRow) -> None:
        if row.id in self._state.comments:
            raise ConstraintError(f"comments.id {row.id} exists")
        if row.card_id not in self._state.cards:
            raise ConstraintError(f"comments.card_id {row.card_id} does not exist")
        self._state.comments[row.id] = row

    def edit(
        self, comment_id: str, content: str, *, now: str, human_content: str | None = None
    ) -> None:
        row = self._state.comments.get(comment_id)
        if row is not None:
            self._state.comments[comment_id] = row.__replace__(
                content=content, human_content=human_content, updated_at=now
            )

    def delete(self, comment_id: str) -> None:
        self._state.comments.pop(comment_id, None)


class FakeAttachmentRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def live(self, *, card_id: str | None) -> list[AttachmentsRow]:
        # ORDER BY created_at; equal times keep the insertion (rowid) order.
        return sorted(
            (
                row
                for row in self._state.attachments.values()
                if row.deleted_at is None and (card_id is None or row.card_id == card_id)
            ),
            key=lambda row: row.created_at,
        )

    def get_live(self, attachment_id: str) -> AttachmentsRow | None:
        row = self._state.attachments.get(attachment_id)
        return row if row is not None and row.deleted_at is None else None

    def live_size(self) -> int:
        return sum(
            row.size_bytes for row in self._state.attachments.values() if row.deleted_at is None
        )

    def add(self, row: AttachmentsRow) -> None:
        if row.id in self._state.attachments:
            raise ConstraintError(f"attachments.id {row.id} exists")
        if any(
            other.stored_filename == row.stored_filename
            for other in self._state.attachments.values()
        ):
            raise ConstraintError(f"attachments.stored_filename {row.stored_filename} exists")
        if row.card_id is not None and row.card_id not in self._state.cards:
            raise ConstraintError(f"attachments.card_id {row.card_id} does not exist")
        self._state.attachments[row.id] = row

    def mark_deleted(self, attachment_id: str, *, now: str) -> None:
        row = self._state.attachments.get(attachment_id)
        if row is not None:
            self._state.attachments[attachment_id] = row.__replace__(deleted_at=now)


_FTS_PHRASE = re.compile(r'"([^"]*)"\*')
_FTS_TOKEN = re.compile(r"[^\W_]+")


def _fts_tokens(text: str) -> list[str]:
    """FTS5's unicode61 tokenizer, closely enough: runs of letters and digits, case-folded."""
    return [token.casefold() for token in _FTS_TOKEN.findall(text)]


def fts_matches(expression: str, card: CardsRow) -> bool:
    """FTS5 ``MATCH`` for the expressions ``search_query.fts_query`` writes: prefix phrases joined
    by AND. A phrase matches consecutive tokens of the title or of the description, the last one by
    prefix; a phrase without a token matches nothing, and an expression without a phrase is a
    syntax error, as SQLite answers."""
    phrases = _FTS_PHRASE.findall(expression)
    if not phrases:
        raise ValueError('fts5: syntax error near ""')
    columns = [_fts_tokens(card.title), _fts_tokens(card.description)]
    return all(_phrase_in(_fts_tokens(phrase), columns) for phrase in phrases)


def _phrase_in(phrase: list[str], columns: list[list[str]]) -> bool:
    if not phrase:
        return False
    *exact, prefix = phrase
    for tokens in columns:
        for start in range(len(tokens) - len(phrase) + 1):
            window = tokens[start : start + len(phrase)]
            if window[:-1] == exact and window[-1].startswith(prefix):
                return True
    return False


class FakeCardSearchRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def _label_matches(self, card_id: str, label: str) -> bool:
        for link in self._state.card_labels:
            row = self._state.labels.get(link.label_id)
            if link.card_id == card_id and row is not None and label in {row.id, row.name}:
                return True
        return False

    def _matches(self, card: CardsRow, search: CardSearch) -> bool:
        if search.match is not None:
            text_matches = fts_matches(search.match, card)
        elif search.contains is not None:
            pattern = f"%{search.contains}%"
            text_matches = like(card.title, pattern) or like(card.description, pattern)
        else:
            text_matches = True
        checks = (
            card.loop_id == search.loop_id,
            text_matches,
            search.include_archived or card.archived_at is None,
            search.priority is None or card.priority == search.priority,
            search.label is None or self._label_matches(card.id, search.label),
            search.completed is None or (card.completed_at is not None) == search.completed,
            search.overdue_at is None
            or (
                card.due_at is not None
                and card.due_at < search.overdue_at
                and card.completed_at is None
            ),
            search.list_id is None or card.list_id == search.list_id,
        )
        return all(checks)

    def count(self, search: CardSearch) -> int:
        return sum(1 for card in self._state.cards.values() if self._matches(card, search))

    def page(self, search: CardSearch, *, limit: int, offset: int) -> list[CardsRow]:
        found = [card for card in self._state.cards.values() if self._matches(card, search)]
        # ORDER BY updated_at DESC, id: the tie-break first, then the stable descending sort.
        found.sort(key=lambda card: card.id)
        found.sort(key=lambda card: card.updated_at, reverse=True)
        return found[offset : offset + limit]

    def _found_in(self, card: CardsRow, needle: str) -> FoundIn | None:
        if needle in nocase(card.title):
            return "title"
        if needle in nocase(card.description):
            return "description"
        if any(
            comment.card_id == card.id and needle in nocase(comment.content)
            for comment in self._state.comments.values()
        ):
            return "comment"
        return None

    def mentioning(
        self, text: str, *, exclude: Sequence[str], limit: int
    ) -> list[MentioningCard]:
        needle = nocase(text)
        found: list[MentioningCard] = []
        for card in self._state.cards.values():
            loop = self._state.loops.get(card.loop_id)
            found_in = self._found_in(card, needle)
            if card.id in exclude or loop is None or found_in is None:
                continue
            found.append(MentioningCard(card=card, loop=loop, found_in=found_in))
        found.sort(key=lambda entry: entry.card.id)
        found.sort(key=lambda entry: entry.card.updated_at, reverse=True)
        return found[:limit]


class FakeBoardMetadataRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def claim(self, board_id: str, *, now: str) -> None:
        if self._state.metadata is not None:
            self._state.metadata = self._state.metadata.__replace__(id=board_id, updated_at=now)


class FakeLoopDefaultsRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self) -> BoardLoopDefaultsRow | None:
        return self._state.loop_defaults

    def add(self, row: BoardLoopDefaultsRow) -> None:
        if row.id != 1:
            raise ConstraintError("board_loop_defaults holds one row, id 1")
        if self._state.loop_defaults is not None:
            raise ConstraintError("board_loop_defaults.id 1 exists")
        self._state.loop_defaults = row


class FakeCounterRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def counts(self) -> BoardCounts:
        return BoardCounts(
            loops=sum(
                1
                for loop in self._state.loops.values()
                if loop.archived_at is None and loop.completed_at is None
            ),
            lists=sum(1 for row in self._state.lists.values() if row.archived_at is None),
            cards=sum(1 for card in self._state.cards.values() if card.archived_at is None),
        )


class FakeLoopAgentRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def for_loop(self, loop_id: str) -> dict[str, str]:
        return {
            row.purpose: row.agent_id
            for (owner, _), row in self._state.loop_agents.items()
            if owner == loop_id
        }

    def agent_for(self, loop_id: str, purpose: str) -> str | None:
        row = self._state.loop_agents.get((loop_id, purpose))
        return None if row is None else row.agent_id

    def replace(self, loop_id: str, purpose: str, agent_id: str | None, *, now: str) -> None:
        if loop_id not in self._state.loops:
            # The table's foreign key: a preference names a Loop of this board.
            raise ConstraintError("FOREIGN KEY constraint failed")
        self._state.loop_agents.pop((loop_id, purpose), None)
        if agent_id:
            self._state.loop_agents[(loop_id, purpose)] = LoopAgentPreferencesRow(
                loop_id=loop_id, purpose=purpose, agent_id=agent_id, updated_at=now
            )


def _next_seq(rows: Iterable[CardEventsRow] | Iterable[DiscussionEventsRow]) -> int:
    return max((row.seq for row in rows), default=0) + 1


class FakeEventRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def add_discussion_event(self, discussion_id: str, event: NewEvent) -> int:
        if discussion_id not in self._state.discussions:
            raise ConstraintError("FOREIGN KEY constraint failed")
        seq = _next_seq(self._state.discussion_events)
        self._state.discussion_events.append(
            DiscussionEventsRow(seq=seq, discussion_id=discussion_id, **event)
        )
        return seq

    def add_card_event(self, card_id: str, event: NewEvent) -> int:
        if card_id not in self._state.cards:
            raise ConstraintError("FOREIGN KEY constraint failed")
        seq = _next_seq(self._state.card_events)
        self._state.card_events.append(CardEventsRow(seq=seq, card_id=card_id, **event))
        return seq

    def discussion_events(
        self, discussion_id: str, *, after: int, limit: int
    ) -> list[DiscussionEventsRow]:
        found = [
            row
            for row in self._state.discussion_events
            if row.discussion_id == discussion_id and row.seq > after
        ]
        return sorted(found, key=lambda row: row.seq)[:limit]

    def card_events(self, card_id: str, *, after: int, limit: int) -> list[CardEventsRow]:
        found = [
            row
            for row in self._state.card_events
            if row.card_id == card_id and row.seq > after
        ]
        return sorted(found, key=lambda row: row.seq)[:limit]

    def message_events(self, discussion_id: str, message_id: str) -> list[DiscussionEventsRow]:
        found = [
            row
            for row in self._state.discussion_events
            if row.discussion_id == discussion_id
            and _payload_message_id(row.payload_json) == message_id
        ]
        return sorted(found, key=lambda row: row.seq)

    def set_payload(self, seq: int, payload_json: str) -> None:
        for index, row in enumerate(self._state.discussion_events):
            if row.seq == seq:
                self._state.discussion_events[index] = row.__replace__(payload_json=payload_json)
                return


def _payload_message_id(payload_json: str) -> object:
    """``json_extract(payload_json, '$.message_id')``: ``None`` when the payload is not a JSON
    object."""
    try:
        payload: JsonValue = json.loads(payload_json)
    except ValueError:
        return None
    return payload.get("message_id") if isinstance(payload, dict) else None


class FakeBoardRepositories:
    def __init__(self, state: BoardState) -> None:
        self._state = state
        # Typed as the Protocols: pyright proves each fake implements its repository here.
        self.lists: ListRepository = FakeListRepository(state)
        self.loops: LoopRepository = FakeLoopRepository(state)
        self.activity: ActivityRepository = FakeActivityRepository(state)
        self.labels: LabelRepository = FakeLabelRepository(state)
        self.counters: CounterRepository = FakeCounterRepository(state)
        self.metadata: BoardMetadataRepository = FakeBoardMetadataRepository(state)
        self.loop_defaults: LoopDefaultsRepository = FakeLoopDefaultsRepository(state)
        self.cards: CardRepository = FakeCardRepository(state)
        self.documents: LoopDocumentRepository = FakeLoopDocumentRepository(state)
        self.approvals: LoopApprovalRepository = FakeLoopApprovalRepository(state)
        self.plans: LoopPlanRepository = FakeLoopPlanRepository(state)
        self.phases: LoopPhaseRepository = FakeLoopPhaseRepository(state)
        self.plan_items: LoopPlanItemRepository = FakeLoopPlanItemRepository(state)
        self.dependencies: LoopDependencyRepository = FakeLoopDependencyRepository(state)
        self.qa: LoopQaRepository = FakeLoopQaRepository(state)
        self.idempotency: BoardIdempotencyRepository = FakeBoardIdempotencyRepository(state)
        self.checklists: ChecklistRepository = FakeChecklistRepository(state)
        self.checklist_items: ChecklistItemRepository = FakeChecklistItemRepository(state)
        self.comments: CommentRepository = FakeCommentRepository(state)
        self.card_notes: CardNoteRepository = FakeCardNoteRepository(state.card_notes, state.cards)
        self.notes: LoopNoteRepository = FakeLoopNoteRepository(state.notes)
        self.poc_decisions: PocDecisionRepository = FakePocDecisionRepository(state)
        self.reference: BoardReferenceRepository = FakeBoardReferenceRepository(state)
        self.returns: TicketReturnRepository = FakeTicketReturnRepository(state)
        self.attachments: AttachmentRepository = FakeAttachmentRepository(state)
        self.search: CardSearchRepository = FakeCardSearchRepository(state)
        self.loop_agents: LoopAgentRepository = FakeLoopAgentRepository(state)
        self.events: EventRepository = FakeEventRepository(state)
        self.threads: DiscussionThreadRepository = FakeDiscussionThreadRepository(state)
        self.messages: DiscussionMessageRepository = FakeDiscussionMessageRepository(state)
        self.reads: DiscussionReadRepository = FakeDiscussionReadRepository(state)
        self.participants: DiscussionParticipantRepository = (
            FakeDiscussionParticipantRepository(state)
        )
        self.votes: DiscussionVoteRepository = FakeDiscussionVoteRepository(state)
        self.runs: DiscussionRunRepository = FakeDiscussionRunRepository(state)
        self.rounds: DiscussionRoundRepository = FakeDiscussionRoundRepository(state)
        self.outcomes: DiscussionOutcomeRepository = FakeDiscussionOutcomeRepository(state)
        self.mention_jobs: MentionJobRepository = FakeMentionJobRepository(state)
        self.generation_runs: GenerationRunRepository = FakeGenerationRunRepository(state)
        self.archive: LoopArchiveRepository = FakeLoopArchiveRepository(state)
        self.history: LoopHistoryRepository = FakeLoopHistoryRepository(state)
        self.savepoints = 0

    @contextmanager
    def savepoint(self) -> Generator[None]:
        """A savepoint keeps its writes when the block ends normally; when it raises, only its own
        writes are undone and the exception goes on."""
        snapshot = self._state.snapshot()
        self.savepoints += 1
        try:
            yield
        except BaseException:
            self._state.restore(snapshot)
            raise


class FakeBoardUnitOfWork:
    """Commits a writer that ends normally, rolls back one that raises; a reader never commits."""

    def __init__(
        self,
        state: BoardState,
        *,
        databases: Collection[str] = (BOARD_ID,),
        unavailable: Collection[str] = (),
        unreadable: Collection[str] = (),
    ) -> None:
        self.state = state
        self.databases = set(databases)
        # Boards whose schema is being repaired: opening one answers 503, as the manager does.
        self.unavailable = set(unavailable)
        # Boards whose file SQLite refuses (not a database, or damaged): 503, not retryable.
        self.unreadable = set(unreadable)
        self.commits = 0
        self.rollbacks = 0

    def exists(self, board_id: str) -> bool:
        return board_id in self.databases

    def _open(self, board_id: str) -> BoardState:
        if board_id not in self.databases:
            raise NotFound("Board database not found")
        if board_id in self.unavailable:
            raise ServiceUnavailable(
                "Board schema is not at the current revision", code="board_schema_outdated"
            )
        if board_id in self.unreadable:
            raise BoardUnreadable("Board database cannot be read")
        return self.state.snapshot()

    @contextmanager
    def reader(self, board_id: str) -> Generator[FakeBoardRepositories]:
        snapshot = self._open(board_id)
        try:
            yield FakeBoardRepositories(self.state)
        finally:
            self.state.restore(snapshot)

    @contextmanager
    def writer(self, board_id: str) -> Generator[FakeBoardRepositories]:
        snapshot = self._open(board_id)
        try:
            yield FakeBoardRepositories(self.state)
        except BaseException:
            self.state.restore(snapshot)
            self.rollbacks += 1
            raise
        self.commits += 1


def board_unit_of_work(state: BoardState) -> BoardUnitOfWork:
    """The fake as the Protocol a service takes; pyright proves the contract."""
    return FakeBoardUnitOfWork(state)


@dataclass(slots=True)
class FakeBoardChecks:
    """The registry side of a board as BoardService answers it: registered, and taking writes."""

    unregistered: frozenset[str] = frozenset()
    archived: frozenset[str] = frozenset()
    global_boards: frozenset[str] = frozenset()
    """The board ids BoardService would answer as the global board."""
    workflow_modes: Mapping[str, str] = field(default_factory=dict[str, str])
    default_execution_policies: Mapping[str, str] = field(default_factory=dict[str, str])
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def _row(self, board_id: str) -> BoardsRow:
        mode = self.workflow_modes.get(board_id, "strict")
        policy = (
            self.default_execution_policies.get(board_id, "analysis_gate")
            if mode == "fasttrack"
            else "analysis_gate"
        )
        return BoardsRow(
            id=board_id,
            name=f"Board {board_id}",
            description="",
            status="archived" if board_id in self.archived else "active",
            created_at=CREATED,
            updated_at=CREATED,
            archived_at=CREATED if board_id in self.archived else None,
            schema_version=1,
            schema_revision=None,
            is_global=1 if board_id in self.global_boards else 0,
            workflow_mode=mode,
            default_execution_policy=policy,
        )

    def require_row(self, board_id: str) -> BoardsRow:
        self.calls.append(("require_row", board_id))
        if board_id in self.unregistered:
            raise NotFound("Board not found")
        return self._row(board_id)

    def ensure_active(self, board_id: str) -> BoardsRow:
        self.calls.append(("ensure_active", board_id))
        if board_id in self.unregistered:
            raise NotFound("Board not found")
        if board_id in self.archived:
            raise Conflict("Board is archived", code="board_archived")
        return self._row(board_id)

    def require_project_board(self, board_id: str, action: str) -> BoardsRow:
        self.calls.append(("require_project_board", board_id))
        if board_id in self.unregistered:
            raise NotFound("Board not found")
        if board_id in self.global_boards:
            raise Conflict(
                "The global threads board is not a project board, so this is not possible on it",
                code=GLOBAL_BOARD_RESERVED,
                details={"board_id": board_id, "action": action},
            )
        return self._row(board_id)
