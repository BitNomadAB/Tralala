"""The card routes answer declared field lists (TH040-UNP-009, SE038): each answer about a Ticket
is built field by field by its service on the fakes, its route's ``DeclaredOutModel`` declares every
field it answered before (``OLD_CARD_FIELDS``, what ``CardOut`` declared, plus every key its
``TypedDict`` gave, which the open model let through), a field nobody declared never passes, and
what a service gives only sometimes stays out when it is not given, as before."""

from __future__ import annotations

import json
from typing import Final

from pydantic import BaseModel

from app.core.config import Settings
from app.db.generated.board import LabelsRow
from app.repositories.cards import CardCounts
from app.schemas.cards import (
    BlockerOut,
    BoardTicketOut,
    BulkCreateResult,
    BulkFailureOut,
    CardOut,
    ConfirmationOut,
    SearchHitOut,
    TicketFaceOut,
    TicketReturnedOut,
)
from app.schemas.common import DeclaredOutModel
from app.schemas.subresources import ChecklistItemOut, ChecklistOut, CommentOut, LabelOut
from app.services.cards_views import (
    BoardTicketEntry,
    BulkFailure,
    BulkResult,
    CardEntry,
    ReturnedView,
    card_entry,
)
from app.services.checklists import ChecklistEntry, ChecklistItemEntry
from app.services.comments import CommentEntry
from app.services.labels import LabelEntry
from app.services.plan_views import Blocker, Confirmation
from app.services.search import SearchHit, search_hit
from app.services.ticket_face import FaceView
from tests.unit.fakes.board import BOARD_ID, card_row, loop_row
from tests.unit.fakes.plans import BLOCKER, CONFIRMATION, readiness_item
from tests.unit.test_ticket_face_cards import LOOP, world

SECRET = "an internal field nobody declared"
# Every field ``CardOut`` declared before SE038, each answered with its default when a service
# left it out: the answers about a Ticket keep every one of them.
OLD_CARD_FIELDS: Final = frozenset(
    {
        "acceptance_criteria",
        "archived_at",
        "assigned_at",
        "assigned_by_actor_id",
        "assignee_actor_id",
        "assignee_name",
        "assignee_type",
        "blockers",
        "board_id",
        "checklist_completed",
        "checklist_total",
        "comment_count",
        "completed_at",
        "created_at",
        "description",
        "downstream_phase_numbers",
        "due_at",
        "execution_mode",
        "expected_evidence",
        "face",
        "human_action_reason",
        "human_action_required",
        "human_confirmed_at",
        "human_confirmed_by_actor_id",
        "human_instructions",
        "id",
        "kind",
        "labels",
        "list_id",
        "loop_id",
        "needs_person",
        "phase_id",
        "phase_number",
        "plan_item_id",
        "position",
        "priority",
        "ready",
        "required_actor",
        "returned",
        "state",
        "summary",
        "summary_source",
        "summary_stale",
        "ticket_key",
        "title",
        "unreported_since",
        "updated_at",
        "version",
        "waiting_for",
        "waiting_reason",
        "waiting_set_at",
        "waiting_set_by",
        "waiting_stop",
        "workplace",
    }
)
# What ``BoardTicketOut`` declared besides.
OLD_BOARD_TICKET_FIELDS: Final = frozenset({"loop_key", "loop_name"})
# What a Ticket's model declares for every Ticket since a Ticket says what it takes: a Loop's
# Ticket reads and writes answer them, the board-wide list and the search their defaults.
TAKES_FIELDS: Final = frozenset({"read_only", "can_comment"})
# The keys each ``TypedDict`` marks ``NotRequired``: the module's postponed annotations keep
# ``__optional_keys__`` from telling them apart, so they are named here, as the models name them.
CARD_INCLUDES: Final = frozenset({"checklists", "comments"})
SEARCH_EXTRAS: Final = frozenset({"board_name"})
BLOCKER_EXTRAS: Final = frozenset({"phase_number", "name", "key", "title"})


def _declared(model: type[BaseModel], keys: set[str] | frozenset[str]) -> None:
    assert issubclass(model, DeclaredOutModel), model
    assert set(model.model_fields) == set(keys), model


def _passes(model: type[BaseModel], answer: object) -> dict[str, object]:
    """What the route answers for ``answer``, widened by a field nobody declared."""
    assert isinstance(answer, dict)
    dumped = model.model_validate({**answer, "internal": SECRET}).model_dump()
    assert SECRET not in json.dumps(dumped)
    return dumped


def _blocked_card() -> CardEntry:
    """A planned Ticket held up by a human-only Ticket a person has not confirmed."""
    item = readiness_item("t", ready=False, blockers=(BLOCKER,), confirmations=(CONFIRMATION,))
    return card_entry(
        BOARD_ID,
        card_row("t", "todo", LOOP, plan_item_id="item-t").__replace__(ticket_key="K-1"),
        [LabelsRow(id="bug", name="Bug", color="#ff0000")],
        CardCounts(checklist_total=1, checklist_completed=0, comment_count=2),
        item,
        loop_closed=False,
        read_only=False,
        can_comment=True,
    )


def test_a_ticket_answers_every_field_it_answered_before_and_nothing_undeclared() -> None:
    entry = _blocked_card()
    every = set(CardEntry.__required_keys__)
    assert set(entry) == every - CARD_INCLUDES
    _declared(CardOut, OLD_CARD_FIELDS | every)
    assert CardOut.given_only == CARD_INCLUDES
    dumped = _passes(CardOut, entry)
    assert dumped == entry
    # A blocker answers what it carries; what a Ticket's blocker leaves out stays out.
    assert dumped["blockers"] == [BLOCKER]
    assert "checklists" not in dumped and "comments" not in dumped


def test_a_ticket_read_with_its_checklists_and_comments_answers_them(settings: Settings) -> None:
    w = world(settings)
    entry: CardEntry = w.card.get(BOARD_ID, loop_id=LOOP, card_id="t")
    entry["checklists"] = []
    entry["comments"] = []
    assert _passes(CardOut, entry) == entry


def test_the_board_s_tickets_answer_what_they_answered_before(settings: Settings) -> None:
    w = world(settings)
    w.state.loops[LOOP] = loop_row(LOOP, stage="ready").__replace__(key="L-1", name="Sign-in")
    (entry,) = w.card.list_board_tickets(BOARD_ID)
    assert set(entry) == set(BoardTicketEntry.__required_keys__)
    before = OLD_CARD_FIELDS | OLD_BOARD_TICKET_FIELDS | set(BoardTicketEntry.__required_keys__)
    _declared(BoardTicketOut, before | TAKES_FIELDS)
    dumped = _passes(BoardTicketOut, entry)
    # The readiness a board-wide list leaves out is answered with its defaults, as before; what
    # only the read of one Ticket carries is not added to it.
    assert set(dumped) == before | TAKES_FIELDS
    assert (dumped["ready"], dumped["blockers"], dumped["state"]) == (True, [], None)
    assert (dumped["read_only"], dumped["can_comment"]) == (False, True)
    assert {name: dumped[name] for name in entry} == entry


def test_a_search_hit_answers_what_it_answered_before() -> None:
    hit = search_hit(
        BOARD_ID,
        loop_row(LOOP).__replace__(key="L-1", name="Sign-in"),
        card_row("t", "todo", LOOP),
        [],
        CardCounts(checklist_total=0, checklist_completed=0, comment_count=0),
        None,
    )
    every = set(SearchHit.__required_keys__)
    assert set(hit) == every - SEARCH_EXTRAS
    _declared(SearchHitOut, OLD_CARD_FIELDS | every | TAKES_FIELDS)
    assert SearchHitOut.given_only == SEARCH_EXTRAS
    dumped = _passes(SearchHitOut, hit)
    # Only the search across boards names the board; the search of one Loop never did.
    assert set(dumped) == (OLD_CARD_FIELDS | every | TAKES_FIELDS) - SEARCH_EXTRAS
    assert (dumped["read_only"], dumped["can_comment"]) == (False, True)
    assert {name: dumped[name] for name in hit} == hit
    named: SearchHit = {**hit, "board_name": "Shop"}
    assert _passes(SearchHitOut, named)["board_name"] == "Shop"


def test_the_parts_of_a_ticket_and_the_bulk_answer_declare_their_fields() -> None:
    _declared(BlockerOut, set(Blocker.__required_keys__))
    assert BlockerOut.given_only == BLOCKER_EXTRAS
    phase: Blocker = {"type": "phase", "id": "phase-1", "reason": "phase_incomplete", "name": "P1"}
    assert BlockerOut.model_validate(phase).model_dump() == phase
    _declared(ConfirmationOut, Confirmation.__required_keys__)
    _declared(TicketFaceOut, FaceView.__required_keys__)
    _declared(TicketReturnedOut, ReturnedView.__required_keys__)
    _declared(LabelOut, LabelEntry.__required_keys__)
    _declared(ChecklistOut, ChecklistEntry.__required_keys__)
    _declared(ChecklistItemOut, ChecklistItemEntry.__required_keys__)
    _declared(CommentOut, CommentEntry.__required_keys__)
    _declared(BulkCreateResult, BulkResult.__required_keys__)
    _declared(BulkFailureOut, BulkFailure.__required_keys__)
    result: BulkResult = {
        "created": [_blocked_card()],
        "failed": [{"index": 1, "code": "validation_failed", "message": "Title is required"}],
    }
    assert BulkCreateResult.model_validate(result).model_dump() == result
