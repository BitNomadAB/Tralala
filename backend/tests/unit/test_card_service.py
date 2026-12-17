"""CardService's rules on an in-memory board: ownership, versions, plan scope, completion gates,
labels, assignees, ordering, the lists, the replayed keys, a key's report before its next move and
the mark a Ticket answers while a key that took it has not reported.

The service runs its real code; the repositories, both units of work, the registry checks, the plan
views, the clock and the id source are the typed fakes in ``tests/unit/fakes``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailure, VersionConflict
from app.db.generated.board import (
    CardLabelsRow,
    CardsRow,
    ChecklistItemsRow,
    ChecklistsRow,
    CommentsRow,
    LabelsRow,
    LoopsRow,
)
from app.repositories.cards import AssignedTo
from app.schemas.cards import BulkCardCreate, CardCreate, CardMove, CardUpdate
from app.services.cards import NEW_LABEL_COLOR, CardEntry, CardService
from app.services.cards_filters import CardFilters
from tests.unit.fakes.board import (
    BOARD_ID,
    CREATED,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    FakeCardRepository,
    activity_row,
    card_row,
    comment_row,
    list_row,
    loop_row,
    plan_row,
    qa_cycle_row,
)
from tests.unit.fakes.plans import (
    BLOCKER,
    CONFIRMATION,
    FakePlanViews,
    plan_views,
    readiness_item,
)
from tests.unit.fakes.registry import (
    FakeRegistryUnitOfWork,
    RegistryState,
    actor_row,
    agent_row,
)

NOW = datetime(2026, 11, 3, 10, 0, tzinfo=UTC)
STAMP = "2026-11-03T10:00:00Z"
LOOP = "loop-a"
OTHER = "loop-b"
SCOPES = frozenset({"cards:read", "cards:write"})
HUMAN = ActorContext(
    actor_id="actor-1", actor_type="user", actor_name="Ada", scopes=SCOPES, request_id="req-1"
)
AGENT = ActorContext(actor_id="agent-1", actor_type="agent", actor_name="Bot", scopes=SCOPES)
READER = ActorContext(
    actor_id="actor-2", actor_type="user", actor_name="Reader", scopes=frozenset({"cards:read"})
)


class Ids:
    """new-1, new-2, ... in call order; ``clash`` hands out an id that is already taken once."""

    def __init__(self) -> None:
        self.issued = 0
        self.clash: dict[int, str] = {}

    def __call__(self) -> str:
        self.issued += 1
        return self.clash.pop(self.issued, f"new-{self.issued}")


@dataclass(slots=True)
class World:
    state: BoardState
    store: FakeBoardUnitOfWork
    checks: FakeBoardChecks
    views: FakePlanViews
    registry: RegistryState
    ids: Ids
    service: CardService

    def card(self, card_id: str) -> CardsRow:
        return self.state.cards[card_id]

    def actions(self) -> list[tuple[str, str]]:
        return [(entry.action, entry.entity_id) for entry in self.state.activity]


def world(settings: Settings, loop: LoopsRow | None = None) -> World:
    """Loop ``LOOP`` with lists todo (1024), doing (2048) and an archived one; Loop ``OTHER``
    with list elsewhere; labels Bug and Idea; a person, an agent and a disabled agent."""
    state = BoardState()
    state.loops = {
        LOOP: loop or loop_row(LOOP, stage="draft"),
        OTHER: loop_row(OTHER).__replace__(sequence=2, key="L-2"),
    }
    state.lists = {
        "todo": list_row("todo", LOOP, 1024, name="Todo"),
        "doing": list_row("doing", LOOP, 2048, name="Doing"),
        "shelf": list_row("shelf", LOOP, 3072, name="Shelf", archived_at=CREATED),
        "elsewhere": list_row("elsewhere", OTHER, 1024),
    }
    state.labels = {
        "bug": LabelsRow(id="bug", name="Bug", color="#ff0000"),
        "idea": LabelsRow(id="idea", name="Idea", color="#00ff00"),
    }
    registry = RegistryState()
    registry.actors = {
        "person": actor_row("person", name="Grace"),
        "gone": actor_row("gone", name="Gone", disabled_at=CREATED),
    }
    registry.agents = {
        "helper": agent_row("helper", name="Helper"),
        "asleep": agent_row("asleep", name="Asleep", enabled=False),
    }
    store = FakeBoardUnitOfWork(state)
    checks = FakeBoardChecks()
    views = FakePlanViews()
    ids = Ids()
    service = CardService(
        settings,
        checks,
        store,
        FakeRegistryUnitOfWork(registry),
        plans=plan_views(views),
        clock=lambda: NOW,
        new_id=ids,
    )
    return World(state, store, checks, views, registry, ids, service)


def put(w: World, card: CardsRow) -> CardsRow:
    w.state.cards[card.id] = card
    return card


# --- reads ----------------------------------------------------------------------------------------


def test_an_entry_is_the_row_its_labels_counts_and_readiness_in_the_former_key_order(
    settings: Settings,
) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP).__replace__(required_actor="human"))
    w.state.card_labels = [CardLabelsRow(card_id="c", label_id=label) for label in ("idea", "bug")]
    w.state.checklists = {"ch": ChecklistsRow(id="ch", card_id="c", title="Steps", position=1)}
    w.state.checklist_items = {
        "i1": ChecklistItemsRow(id="i1", checklist_id="ch", text="a", completed=1, position=1),
        "i2": ChecklistItemsRow(id="i2", checklist_id="ch", text="b", completed=0, position=2),
    }
    w.state.comments = {
        "m": CommentsRow(
            id="m",
            card_id="c",
            actor_id="a",
            content="x",
            created_at=CREATED,
            updated_at=CREATED,
            human_content=None,
        )
    }
    entry = w.service.get(BOARD_ID, loop_id=LOOP, card_id="c")
    assert list(entry)[:2] == ["id", "list_id"]
    assert list(entry)[-26:] == [
        "workplace",
        "waiting_for",
        "waiting_reason",
        "waiting_set_at",
        "waiting_set_by",
        "waiting_stop",
        "board_id",
        "labels",
        "checklist_total",
        "checklist_completed",
        "comment_count",
        "human_action_required",
        "ready",
        "blockers",
        "awaiting_confirmation",
        "confirmations",
        "downstream_phase_numbers",
        "acceptance_criteria",
        "expected_evidence",
        "phase_number",
        "state",
        "needs_person",
        "unreported_since",
        "returned",
        "read_only",
        "can_comment",
    ]
    assert entry["returned"] is None
    assert entry["labels"] == [
        {"id": "bug", "name": "Bug", "color": "#ff0000"},
        {"id": "idea", "name": "Idea", "color": "#00ff00"},
    ]
    assert (entry["checklist_total"], entry["checklist_completed"], entry["comment_count"]) == (
        2,
        1,
        1,
    )
    assert entry["human_action_required"] is True
    assert (entry["ready"], entry["blockers"], entry["phase_number"]) == (True, [], None)
    assert w.views.calls == []


def test_a_planned_loop_decorates_each_card_from_its_planned_ticket(settings: Settings) -> None:
    w = world(settings, loop_row(LOOP, stage="ready").__replace__(current_plan_id="p"))
    put(w, card_row("t", "todo", LOOP).__replace__(required_actor="human"))
    put(w, card_row("m", "todo", LOOP).__replace__(required_actor="human", completed_at=STAMP))
    w.views.items = [readiness_item("t", ready=False, blockers=(BLOCKER,), phase_number=2)]
    w.views.items.append(readiness_item(None))
    manual, planned = w.service.list(
        BOARD_ID, loop_id=LOOP, filters=CardFilters(), limit=50, offset=0
    )[0]
    assert (planned["ready"], planned["blockers"], planned["phase_number"]) == (False, [BLOCKER], 2)
    assert planned["human_action_required"] is False
    assert planned["acceptance_criteria"] == ["it works"]
    assert planned["downstream_phase_numbers"] == [2]
    assert (manual["ready"], manual["human_action_required"]) == (True, False)
    assert w.views.calls == [("readiness", LOOP, "ready")]


@pytest.mark.parametrize(
    ("loop", "read_only"),
    [
        (loop_row(LOOP, stage="in_progress"), False),
        (loop_row(LOOP, stage="completed", completed_at=CREATED), True),
        (loop_row(LOOP, stage="cancelled").__replace__(cancelled_at=CREATED), True),
        (loop_row(LOOP, stage="in_progress").__replace__(archived_at=CREATED), True),
    ],
)
def test_a_ticket_read_says_whether_it_takes_changes_and_comments(
    settings: Settings, loop: LoopsRow, read_only: bool
) -> None:
    """A Ticket of a completed, cancelled or archived Loop is read-only, yet takes a comment while
    its board is in use (AGENTS.md rule 11b); on an archived board it takes neither."""
    w = world(settings, loop)
    put(w, card_row("c", "todo", LOOP))
    entry = w.service.get(BOARD_ID, loop_id=LOOP, card_id="c")
    assert (entry["read_only"], entry["can_comment"]) == (read_only, True)
    (listed,), _ = w.service.list(BOARD_ID, loop_id=LOOP, filters=CardFilters(), limit=50, offset=0)
    assert (listed["read_only"], listed["can_comment"]) == (read_only, True)
    w.checks.archived = frozenset({BOARD_ID})
    entry = w.service.get(BOARD_ID, loop_id=LOOP, card_id="c")
    assert (entry["read_only"], entry["can_comment"]) == (True, False)


def test_reads_check_the_loop_the_card_and_its_owner(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP))
    with pytest.raises(NotFound) as loop:
        w.service.get(BOARD_ID, loop_id="missing", card_id="c")
    assert loop.value.code == "loop_not_found"
    with pytest.raises(NotFound, match="Card not found"):
        w.service.get(BOARD_ID, loop_id=LOOP, card_id="missing")
    with pytest.raises(Conflict) as mismatch:
        w.service.get(BOARD_ID, loop_id=OTHER, card_id="c")
    assert mismatch.value.code == "loop_mismatch"
    assert mismatch.value.details == {"loop_id": OTHER, "ticket_loop_id": LOOP}
    with pytest.raises(Conflict):
        w.service.require_membership(BOARD_ID, loop_id=OTHER, card_id="c")
    w.service.require_membership(BOARD_ID, loop_id=LOOP, card_id="c")
    w.checks.unregistered = frozenset({BOARD_ID})
    with pytest.raises(NotFound, match="Board not found"):
        w.service.get(BOARD_ID, loop_id=LOOP, card_id="c")


def test_a_ticket_is_located_by_its_id_alone(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP))
    loop_id, record = w.service.locate(BOARD_ID, card_id="c")
    assert loop_id == LOOP
    assert record["version"] == 1
    assert "labels" not in record
    with pytest.raises(NotFound, match="Ticket not found"):
        w.service.locate(BOARD_ID, card_id="missing")
    put(w, card_row("orphan", "todo", "gone"))
    with pytest.raises(NotFound, match="Ticket not found"):
        w.service.locate(BOARD_ID, card_id="orphan")


def _cards(w: World) -> None:
    put(w, card_row("a", "todo", LOOP).__replace__(title="Write docs", priority="high"))
    put(
        w,
        card_row("b", "todo", LOOP).__replace__(
            title="Fix_100% bug",
            description="about DOCS",
            position=2048,
            due_at="2026-10-01T00:00:00Z",
            assignee_actor_id="person",
        ),
    )
    put(
        w,
        card_row("c", "doing", LOOP).__replace__(
            title="Third", due_at="2026-12-01T00:00:00Z", completed_at=STAMP, position=1024
        ),
    )
    put(w, card_row("d", "doing", LOOP, archived_at=CREATED).__replace__(title="Old"))
    put(w, card_row("x", "elsewhere", OTHER).__replace__(title="Write docs elsewhere"))
    w.state.card_labels = [CardLabelsRow(card_id="a", label_id="bug")]


def _ids(w: World, filters: CardFilters) -> list[str]:
    entries, total = w.service.list(BOARD_ID, loop_id=LOOP, filters=filters, limit=50, offset=0)
    assert total == len(entries)
    return [entry["id"] for entry in entries]


def test_the_list_filters_by_each_field_of_the_query(settings: Settings) -> None:
    w = world(settings)
    _cards(w)
    assert _ids(w, CardFilters()) == ["a", "c", "b"]
    assert _ids(w, CardFilters(include_archived=True)) == ["a", "c", "d", "b"]
    assert _ids(w, CardFilters(list_id="doing")) == ["c"]
    assert _ids(w, CardFilters(contains="docs")) == ["a", "b"]
    assert _ids(w, CardFilters(contains="100%")) == ["b"]
    assert _ids(w, CardFilters(contains="_")) == ["a", "c", "b"]
    assert _ids(w, CardFilters(label="Bug")) == ["a"]
    assert _ids(w, CardFilters(label="bug")) == ["a"]
    assert _ids(w, CardFilters(priority="high")) == ["a"]
    assert _ids(w, CardFilters(due_before="2026-10-15")) == ["b"]
    assert _ids(w, CardFilters(overdue=True)) == ["b"]
    assert _ids(w, CardFilters(completed=True)) == ["c"]
    assert _ids(w, CardFilters(completed=False)) == ["a", "b"]
    assert _ids(w, CardFilters(assignee=AssignedTo("person"))) == ["b"]
    assert _ids(w, CardFilters(assignee="unassigned")) == ["a", "c"]


def test_the_list_sorts_by_an_allowed_column_and_pages_after_counting(settings: Settings) -> None:
    w = world(settings)
    _cards(w)
    assert _ids(w, CardFilters(sort="title")) == ["b", "c", "a"]
    assert _ids(w, CardFilters(sort="title", descending=True)) == ["a", "c", "b"]
    assert _ids(w, CardFilters(sort="due_at")) == ["a", "b", "c"]
    assert _ids(w, CardFilters(sort="due_at", descending=True)) == ["c", "b", "a"]
    page, total = w.service.list(BOARD_ID, loop_id=LOOP, filters=CardFilters(), limit=1, offset=1)
    assert ([entry["id"] for entry in page], total) == (["c"], 3)


def test_a_due_filter_must_be_a_date_and_a_blank_one_matches_nothing(settings: Settings) -> None:
    w = world(settings)
    _cards(w)
    with pytest.raises(ValidationFailure):
        _ids(w, CardFilters(due_before="soon"))
    blank = CardFilters(due_before="  ")
    assert w.service.list(BOARD_ID, loop_id=LOOP, filters=blank, limit=50, offset=0) == ([], 0)
    with pytest.raises(NotFound):
        w.service.list(BOARD_ID, loop_id="missing", filters=blank, limit=50, offset=0)


def test_the_board_list_shows_open_loops_cards_with_the_loop_that_owns_them(
    settings: Settings,
) -> None:
    w = world(settings)
    _cards(w)
    w.state.loops["done"] = loop_row("done", completed_at=STAMP).__replace__(sequence=3, key="D")
    w.state.loops["shelved"] = loop_row("shelved", archived_at=STAMP).__replace__(
        sequence=4, key="S"
    )
    put(w, card_row("in-done", "todo", "done"))
    put(w, card_row("in-shelved", "todo", "shelved"))
    w.state.cards["x"] = w.card("x").__replace__(ticket_key="KEY-9", position=1)
    tickets = w.service.list_board_tickets(BOARD_ID)
    assert [ticket["id"] for ticket in tickets] == ["a", "c", "b", "x"]
    assert list(tickets[0])[-8:] == [
        "loop_key",
        "loop_name",
        "loop_stage",
        "board_id",
        "labels",
        "checklist_total",
        "checklist_completed",
        "comment_count",
    ]
    assert (tickets[3]["loop_key"], tickets[3]["loop_name"]) == ("L-2", "Loop loop-b")
    assert [ticket["id"] for ticket in w.service.list_board_tickets(BOARD_ID, q="key-")] == ["x"]
    assert [ticket["id"] for ticket in w.service.list_board_tickets(BOARD_ID, limit=2)] == [
        "a",
        "c",
    ]


# --- create ---------------------------------------------------------------------------------------


def test_a_new_card_goes_to_the_end_of_its_list_with_its_labels(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("a", "todo", LOOP))
    payload = CardCreate(
        list_id="todo",
        title="New",
        priority="high",
        due_at="2026-11-10",
        labels=["Idea", "bug", " ", "fresh", "Idea", "idea"],
    )
    entry, replayed = w.service.create(HUMAN, BOARD_ID, loop_id=LOOP, payload=payload)
    assert replayed is False
    card = w.card("new-1")
    assert (card.position, card.priority, card.due_at, card.version) == (
        2048,
        "high",
        "2026-11-10T00:00:00Z",
        1,
    )
    assert (card.kind, card.required_actor, card.execution_mode) == ("manual", "any", "normal")
    assert (card.created_at, card.updated_at, card.loop_id) == (STAMP, STAMP, LOOP)
    assert w.state.labels["new-2"] == LabelsRow(id="new-2", name="fresh", color=NEW_LABEL_COLOR)
    assert [link.label_id for link in w.state.card_labels] == ["idea", "bug", "new-2"]
    assert isinstance(entry, dict)
    assert w.actions() == [("card.created", "new-1")]
    assert json.loads(w.state.activity[0].changes_json) == {
        "title": "New",
        "list_id": "todo",
        "loop_id": LOOP,
    }
    assert w.state.activity[0].id == "new-3"


def test_a_new_card_is_refused_where_it_cannot_belong(settings: Settings) -> None:
    w = world(settings)
    with pytest.raises(Conflict) as other:
        w.service.create(
            HUMAN, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="elsewhere", title="x")
        )
    assert (other.value.code, other.value.details) == ("loop_mismatch", {"list_id": "elsewhere"})
    for list_id in ("shelf", "missing"):
        with pytest.raises(ValidationFailure) as invalid:
            w.service.create(
                HUMAN, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id=list_id, title="x")
            )
        assert invalid.value.details == {"list_id": list_id}
    with pytest.raises(Forbidden):
        w.service.create(
            READER, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="todo", title="x")
        )
    assert w.state.cards == {}
    assert w.store.commits == 0


@pytest.mark.parametrize(
    ("loop", "code", "message"),
    [
        (
            loop_row(LOOP, stage="replanning").__replace__(current_plan_id="p"),
            "plan_change_required",
            "This Loop's plan is not executing; amend the plan or wait for it to run",
        ),
        (
            loop_row(LOOP, stage="roadmap_review").__replace__(current_plan_id="p"),
            "plan_change_required",
            "This Loop's plan is not executing; amend the plan or wait for it to run",
        ),
        (
            loop_row(LOOP, completed_at=STAMP),
            "loop_read_only",
            "This Loop is completed and read-only",
        ),
        (
            loop_row(LOOP, stage="completed"),
            "loop_read_only",
            "This Loop is completed and read-only",
        ),
        (loop_row(LOOP, archived_at=STAMP), "loop_read_only", "This Loop is not editable"),
        (loop_row(LOOP, cancelled_at=STAMP), "loop_read_only", "This Loop is not editable"),
    ],
)
def test_a_planned_or_finished_loop_takes_no_new_card(
    settings: Settings, loop: LoopsRow, code: str, message: str
) -> None:
    w = world(settings, loop)
    payload = CardCreate(list_id="todo", title="x")
    with pytest.raises(Conflict) as refused:
        w.service.create(HUMAN, BOARD_ID, loop_id=LOOP, payload=payload)
    assert (refused.value.code, refused.value.message) == (code, message)
    with pytest.raises(Conflict):
        w.service.bulk_create(
            HUMAN, BOARD_ID, loop_id=LOOP, payload=BulkCardCreate(cards=[payload])
        )
    assert w.state.cards == {}


@pytest.mark.parametrize("stage", ["ready", "in_progress", "awaiting_qa"])
def test_an_executing_loop_takes_unplanned_work_keyed_after_every_earlier_one(
    settings: Settings, stage: str
) -> None:
    w = world(settings, loop_row(LOOP, stage=stage).__replace__(current_plan_id="p"))
    first, _ = w.service.create(
        HUMAN, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="todo", title="One")
    )
    second, _ = w.service.create(
        HUMAN, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="todo", title="Two")
    )
    assert (first["ticket_key"], second["ticket_key"]) == ("L-1-UNP-001", "L-1-UNP-002")
    assert {w.card(str(first["id"])).kind, w.card(str(second["id"])).kind} == {"manual"}
    # An archived one keeps its key, so the next never reuses it.
    w.service.archive(HUMAN, BOARD_ID, loop_id=LOOP, card_id=str(second["id"]))
    third, _ = w.service.create(
        HUMAN, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="todo", title="Three")
    )
    assert third["ticket_key"] == "L-1-UNP-003"


def test_a_loop_without_a_plan_keys_its_tickets_and_leaves_an_older_one_without_a_key(
    settings: Settings,
) -> None:
    w = world(settings)
    assert w.state.loops[LOOP].current_plan_id is None
    # Added before such a Loop's Tickets got keys: it gets none afterwards and takes no number.
    older = put(w, card_row("older", "todo", LOOP).__replace__(kind="manual"))
    first, _ = w.service.create(
        HUMAN, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="todo", title="One")
    )
    second, _ = w.service.create(
        AGENT, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="todo", title="Two")
    )
    assert (first["ticket_key"], second["ticket_key"]) == ("L-1-UNP-001", "L-1-UNP-002")
    assert {w.card(str(first["id"])).kind, w.card(str(second["id"])).kind} == {"manual"}
    assert w.card("older") == older
    # An archived one keeps its number, and a bulk request numbers after it.
    w.service.archive(HUMAN, BOARD_ID, loop_id=LOOP, card_id=str(second["id"]))
    bulk = BulkCardCreate(cards=[CardCreate(list_id="todo", title="Three")])
    w.service.bulk_create(HUMAN, BOARD_ID, loop_id=LOOP, payload=bulk)
    assert {card.title: card.ticket_key for card in w.state.cards.values()} == {
        "Card older": None,
        "One": "L-1-UNP-001",
        "Two": "L-1-UNP-002",
        "Three": "L-1-UNP-003",
    }


def test_a_loop_without_a_plan_follows_its_tickets_through_its_stage(settings: Settings) -> None:
    w = world(settings)
    assert w.state.loops[LOOP].stage == "draft"
    # A worker key adds a Ticket to a Loop without a plan as before.
    entry, _ = w.service.create(
        AGENT, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="todo", title="Fix")
    )
    card_id = str(entry["id"])
    assert (w.state.loops[LOOP].stage, w.state.loops[LOOP].updated_at) == ("ready", STAMP)
    w.service.update(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id=card_id,
        payload=CardUpdate(version=1, completed=True),
    )
    assert w.state.loops[LOOP].stage == "in_progress"
    # Archiving the only one takes the Loop back to the stage its documents give.
    w.service.archive(HUMAN, BOARD_ID, loop_id=LOOP, card_id=card_id)
    assert w.state.loops[LOOP].stage == "draft"
    w.service.restore(HUMAN, BOARD_ID, loop_id=LOOP, card_id=card_id)
    assert w.state.loops[LOOP].stage == "in_progress"
    assert w.card(card_id).version == 4
    w.service.update(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id=card_id,
        payload=CardUpdate(version=4, completed=False),
    )
    assert w.state.loops[LOOP].stage == "ready"
    assert w.store.rollbacks == 0


def test_a_bulk_request_puts_a_loop_without_a_plan_under_way(settings: Settings) -> None:
    w = world(settings)
    failing = BulkCardCreate(cards=[CardCreate(list_id="elsewhere", title="Wrong loop")])
    w.service.bulk_create(HUMAN, BOARD_ID, loop_id=LOOP, payload=failing)
    assert w.state.loops[LOOP].stage == "draft"
    payload = BulkCardCreate(
        cards=[CardCreate(list_id="todo", title="One"), CardCreate(list_id="doing", title="Two")]
    )
    w.service.bulk_create(HUMAN, BOARD_ID, loop_id=LOOP, payload=payload)
    assert w.state.loops[LOOP].stage == "ready"


def test_a_planned_loops_stage_does_not_follow_its_manual_tickets(settings: Settings) -> None:
    # Were the stage computed here, the fakes (no active plan, no documents) would make it ready.
    w = world(settings, loop_row(LOOP, stage="in_progress").__replace__(current_plan_id="p"))
    entry, _ = w.service.create(
        HUMAN, BOARD_ID, loop_id=LOOP, payload=CardCreate(list_id="todo", title="Extra")
    )
    w.service.bulk_create(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        payload=BulkCardCreate(cards=[CardCreate(list_id="todo", title="More")]),
    )
    w.service.archive(HUMAN, BOARD_ID, loop_id=LOOP, card_id=str(entry["id"]))
    w.service.restore(HUMAN, BOARD_ID, loop_id=LOOP, card_id=str(entry["id"]))
    assert (w.state.loops[LOOP].stage, w.state.loops[LOOP].updated_at) == ("in_progress", CREATED)


def test_a_replayed_card_key_answers_the_stored_card(settings: Settings) -> None:
    w = world(settings)
    payload = CardCreate(list_id="todo", title="Once")
    first, _ = w.service.create(HUMAN, BOARD_ID, loop_id=LOOP, payload=payload, idempotency_key="k")
    again, replayed = w.service.create(
        HUMAN, BOARD_ID, loop_id=LOOP, payload=payload, idempotency_key="k"
    )
    assert replayed is True
    assert again == json.loads(json.dumps(first))
    assert len(w.state.cards) == 1
    with pytest.raises(Conflict) as reused:
        w.service.create(
            HUMAN, BOARD_ID, loop_id=LOOP, payload=CardCreate(
                list_id="todo", title="Twice"
            ), idempotency_key="k"
        )
    assert reused.value.code == "idempotency_key_reused"


def test_a_bulk_request_keeps_the_cards_that_work_and_reports_the_others(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    w = world(settings)
    # The third card's new label gets an id that is taken: SQLite would refuse the row after the
    # card itself was written, and the savepoint undoes that card only.
    w.ids.clash = {4: "bug"}
    payload = BulkCardCreate(
        cards=[
            CardCreate(list_id="todo", title="One"),
            CardCreate(list_id="elsewhere", title="Wrong loop"),
            CardCreate(list_id="todo", title="Broken", labels=["brand-new"]),
            CardCreate(list_id="doing", title="Two"),
        ]
    )
    with caplog.at_level(logging.ERROR, logger="tralala.cards"):
        result, replayed = w.service.bulk_create(HUMAN, BOARD_ID, loop_id=LOOP, payload=payload)
    assert replayed is False
    assert isinstance(result, dict)
    assert [card.title for card in w.state.cards.values()] == ["One", "Two"]
    assert "brand-new" not in {label.name for label in w.state.labels.values()}
    assert result["failed"] == [
        {"index": 1, "code": "card_create_failed", "message": "The column belongs to another Loop"},
        {"index": 2, "code": "card_create_failed", "message": "Card could not be created"},
    ]
    assert [action for action, _ in w.actions()] == ["card.created", "card.created"]
    assert "bulk_card_create_failed" in caplog.text
    limited = world(settings.model_copy(update={"bulk_limit": 3}))
    with pytest.raises(ValidationFailure) as limit:
        limited.service.bulk_create(HUMAN, BOARD_ID, loop_id=LOOP, payload=payload)
    assert limit.value.details == {"limit": 3}
    assert limited.state.cards == {}


def test_a_replayed_bulk_key_answers_the_stored_result(settings: Settings) -> None:
    w = world(settings)
    payload = BulkCardCreate(cards=[CardCreate(list_id="todo", title="One")])
    first, _ = w.service.bulk_create(
        HUMAN, BOARD_ID, loop_id=LOOP, payload=payload, idempotency_key="b"
    )
    again, replayed = w.service.bulk_create(
        HUMAN, BOARD_ID, loop_id=LOOP, payload=payload, idempotency_key="b"
    )
    assert replayed is True
    assert again == json.loads(json.dumps(first))
    assert len(w.state.cards) == 1


# --- update ---------------------------------------------------------------------------------------


def test_an_update_writes_the_changed_fields_and_logs_them_in_order(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP).__replace__(due_at="2026-11-01T00:00:00Z"))
    w.state.card_labels = [CardLabelsRow(card_id="c", label_id="bug")]
    update = CardUpdate(
        version=1,
        title="Renamed",
        description="Text",
        priority="low",
        due_at="2026-11-20",
        labels=["Idea"],
    )
    entry = w.service.update(HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=update)
    card = w.card("c")
    assert (card.title, card.description, card.priority, card.due_at) == (
        "Renamed",
        "Text",
        "low",
        "2026-11-20T00:00:00Z",
    )
    assert (card.version, card.updated_at) == (2, STAMP)
    assert [label["name"] for label in entry["labels"]] == ["Idea"]
    assert json.loads(w.state.activity[0].changes_json) == {
        "title": {"before": "Card c", "after": "Renamed"},
        "description": {"changed": True},
        "priority": {"before": "medium", "after": "low"},
        "due_at": {"before": "2026-11-01T00:00:00Z", "after": "2026-11-20T00:00:00Z"},
        "labels": {"after": ["Idea"]},
    }
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=2, clear_due_at=True)
    )
    assert w.card("c").due_at is None
    assert w.card("c").version == 3


def test_an_update_that_changes_nothing_writes_nothing_and_labels_alone_keep_the_version(
    settings: Settings,
) -> None:
    w = world(settings, loop_row(LOOP, stage="planning"))
    put(w, card_row("c", "todo", LOOP))
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, title="Card c")
    )
    assert w.card("c").version == 1
    assert w.state.activity == []
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, labels=["Bug"])
    )
    assert w.card("c").version == 1
    assert w.actions() == [("card.updated", "c")]
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, title="Renamed")
    )
    assert w.state.loops[LOOP].stage == "planning"


def test_an_update_checks_the_version_the_owner_and_a_read_only_loop(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP))
    with pytest.raises(VersionConflict) as stale:
        w.service.update(
            HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=2, title="x")
        )
    assert stale.value.details == {"expected_version": 2, "current_version": 1}
    assert stale.value.message == "Card was modified by another actor"
    w.state.cards["c"] = w.card("c").__replace__(version=3)
    with pytest.raises(VersionConflict):
        w.service.update(
            HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, title="x")
        )
    w.state.cards["c"] = w.card("c").__replace__(version=1)
    with pytest.raises(Conflict) as mismatch:
        w.service.update(
            HUMAN, BOARD_ID, loop_id=OTHER, card_id="c", payload=CardUpdate(version=1, title="x")
        )
    assert mismatch.value.code == "loop_mismatch"
    w.state.loops[LOOP] = loop_row(LOOP, completed_at=STAMP)
    with pytest.raises(Conflict) as done:
        w.service.update(
            HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, title="x")
        )
    assert done.value.code == "loop_read_only"
    assert w.card("c").title == "Card c"


def test_the_approved_work_definition_is_not_edited_through_a_card(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("t", "todo", LOOP, plan_item_id="item").__replace__(ticket_key="K-1"))
    for update, field in (
        (CardUpdate(version=1, title="Other"), "title"),
        (CardUpdate(version=1, description="Other"), "description"),
    ):
        with pytest.raises(Conflict) as refused:
            w.service.update(HUMAN, BOARD_ID, loop_id=LOOP, card_id="t", payload=update)
        assert refused.value.code == "plan_change_required"
        assert refused.value.details == {"field": field, "ticket_key": "K-1"}
    w.service.update(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id="t",
        payload=CardUpdate(version=1, title="Card t", priority="low"),
    )
    assert w.card("t").priority == "low"


def test_completion_places_the_ticket_once_and_reopening_returns_it(settings: Settings) -> None:
    w = world(settings)
    w.state.lists["done"] = list_row("done", LOOP, 4096, name="Done")
    w.state.lists["doing"] = list_row("doing", LOOP, 2048, name="In Progress")
    put(w, card_row("c", "todo", LOOP))
    put(w, card_row("first", "done", LOOP).__replace__(position=23))
    w.service.update(
        AGENT, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, completed=True)
    )
    assert (w.card("c").list_id, w.card("c").position, w.card("c").version) == ("done", 1047, 2)
    assert w.card("first").completed_at is None
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=2, completed=False)
    )
    assert (w.card("c").list_id, w.card("c").completed_at) == ("doing", None)


def test_done_in_another_loop_or_archived_does_not_move_work(settings: Settings) -> None:
    w = world(settings)
    for key in ("elsewhere", "shelf"):
        w.state.lists[key] = w.state.lists[key].__replace__(name="Done")
    put(w, card_row("c", "todo", LOOP))
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, completed=True)
    )
    assert w.card("c").list_id == "todo"


@pytest.mark.parametrize("done", [True, False])
def test_qa_is_decided_only_through_the_cycle(settings: Settings, done: bool) -> None:
    w = world(settings)
    put(w, card_row("q", "todo", LOOP).__replace__(kind="qa", completed_at=None if done else STAMP))
    with pytest.raises(Conflict, match="Review QA"):
        w.service.update(
            HUMAN,
            BOARD_ID,
            loop_id=LOOP,
            card_id="q",
            payload=CardUpdate(version=1, completed=done),
        )
    assert w.card("q").version == 1


def test_completing_a_card_without_a_plan_records_it_and_refreshes_the_stage(
    settings: Settings,
) -> None:
    w = world(settings, loop_row(LOOP, stage="planning"))
    put(w, card_row("c", "todo", LOOP))
    put(w, card_row("h", "todo", LOOP).__replace__(required_actor="human"))
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, completed=True)
    )
    assert (w.card("c").completed_at, w.card("c").human_confirmed_at) == (STAMP, None)
    assert w.state.loops[LOOP].stage == "draft"
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="h", payload=CardUpdate(version=1, completed=True)
    )
    card = w.card("h")
    assert (card.completed_at, card.human_confirmed_at, card.human_confirmed_by_actor_id) == (
        STAMP,
        STAMP,
        "actor-1",
    )
    assert json.loads(w.state.activity[-1].changes_json) == {
        "completed": {"before": False, "after": True},
        "human_confirmation": {"actor_id": "actor-1"},
    }
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="h", payload=CardUpdate(version=2, completed=True)
    )
    w.service.update(
        AGENT, BOARD_ID, loop_id=LOOP, card_id="h", payload=CardUpdate(version=2, completed=True)
    )
    assert w.card("h").version == 2


def test_completion_faces_the_human_the_archive_the_stage_and_readiness_gates(
    settings: Settings,
) -> None:
    w = world(settings, loop_row(LOOP, stage="draft").__replace__(current_plan_id="p"))
    put(w, card_row("h", "todo", LOOP).__replace__(required_actor="human", ticket_key="K-1"))
    put(w, card_row("t", "todo", LOOP, plan_item_id="item").__replace__(ticket_key="K-2"))
    put(w, card_row("old", "todo", LOOP, archived_at=CREATED))
    complete = CardUpdate(version=1, completed=True)
    with pytest.raises(Conflict) as archived:
        w.service.update(HUMAN, BOARD_ID, loop_id=LOOP, card_id="old", payload=complete)
    assert (archived.value.code, archived.value.details) == (
        "ticket_blocked",
        {"ticket_id": "old"},
    )
    with pytest.raises(Conflict) as stage:
        w.service.update(HUMAN, BOARD_ID, loop_id=LOOP, card_id="t", payload=complete)
    assert stage.value.code == "approval_required"
    with pytest.raises(Conflict) as manual:
        w.service.update(HUMAN, BOARD_ID, loop_id=LOOP, card_id="h", payload=complete)
    assert manual.value.code == "approval_required"
    w.state.loops[LOOP] = w.state.loops[LOOP].__replace__(stage="ready")
    with pytest.raises(Forbidden) as agent:
        w.service.update(AGENT, BOARD_ID, loop_id=LOOP, card_id="h", payload=complete)
    assert agent.value.code == "human_action_required"
    w.views.items = [readiness_item("t", ready=False, blockers=(BLOCKER,))]
    with pytest.raises(Conflict) as blocked:
        w.service.update(HUMAN, BOARD_ID, loop_id=LOOP, card_id="t", payload=complete)
    assert blocked.value.code == "ticket_blocked"
    assert blocked.value.details == {"blockers": [BLOCKER], "ticket_key": "K-2"}
    assert all(card.completed_at is None for card in w.state.cards.values())
    w.views.items = [readiness_item("t")]
    w.service.update(AGENT, BOARD_ID, loop_id=LOOP, card_id="t", payload=complete)
    assert w.card("t").completed_at == STAMP


def test_a_ticket_held_up_only_by_a_person_s_confirmation_is_ready_and_may_be_completed(
    settings: Settings,
) -> None:
    w = world(settings, loop_row(LOOP, stage="ready").__replace__(current_plan_id="p"))
    put(w, card_row("t", "todo", LOOP, plan_item_id="item").__replace__(ticket_key="K-2"))
    put(w, card_row("u", "todo", LOOP, plan_item_id="item-u").__replace__(ticket_key="K-3"))
    held = readiness_item("t", ready=False, blockers=(BLOCKER,), confirmations=(CONFIRMATION,))
    w.views.items = [held, readiness_item("u", ready=False, blockers=(BLOCKER,))]
    entry = w.service.get(BOARD_ID, loop_id=LOOP, card_id="t")
    assert (entry["state"], entry["ready"], entry["blockers"]) == ("ready", False, [BLOCKER])
    assert (entry["awaiting_confirmation"], entry["confirmations"]) == (True, [CONFIRMATION])
    # A key completes it, and a person may do the same on another one.
    done = w.service.update(
        AGENT, BOARD_ID, loop_id=LOOP, card_id="t", payload=CardUpdate(version=1, completed=True)
    )
    assert w.card("t").completed_at == STAMP
    # Done, awaiting confirmation: the entry keeps the mark and has no state.
    w.views.items[0] = readiness_item(
        "t",
        ready=False,
        blockers=(BLOCKER,),
        confirmations=(CONFIRMATION,),
        completed_at=STAMP,
    )
    entry = w.service.get(BOARD_ID, loop_id=LOOP, card_id="t")
    assert (entry["state"], entry["awaiting_confirmation"]) == (None, True)
    assert entry["confirmations"] == [CONFIRMATION]
    assert done["completed_at"] == STAMP
    # Real ordering still refuses, and a wait still wins over the mark. (A completion refreshes
    # the stage, which on this board without approvals leaves delivery; set it back.)
    w.state.loops[LOOP] = w.state.loops[LOOP].__replace__(stage="ready")
    with pytest.raises(Conflict) as blocked:
        w.service.update(
            HUMAN,
            BOARD_ID,
            loop_id=LOOP,
            card_id="u",
            payload=CardUpdate(version=1, completed=True),
        )
    assert blocked.value.code == "ticket_blocked"
    w.views.items[1] = readiness_item(
        "u", ready=False, blockers=(BLOCKER,), confirmations=(CONFIRMATION,)
    )
    w.state.cards["u"] = w.card("u").__replace__(waiting_for="decision", waiting_reason="Which?")
    with pytest.raises(Conflict) as waiting:
        w.service.update(
            HUMAN,
            BOARD_ID,
            loop_id=LOOP,
            card_id="u",
            payload=CardUpdate(version=1, completed=True),
        )
    assert waiting.value.code == "ticket_waiting"
    w.state.cards["u"] = w.card("u").__replace__(waiting_for="nothing", waiting_reason="")
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="u", payload=CardUpdate(version=1, completed=True)
    )
    assert w.card("u").completed_at == STAMP


def test_reopening_work_supersedes_open_qa_and_clears_the_delivery_approvals(
    settings: Settings,
) -> None:
    loop = loop_row(LOOP, stage="awaiting_qa").__replace__(
        implementation_approval_id="impl", qa_approval_id="qa", analysis_approval_id="an"
    )
    w = world(settings, loop)
    put(
        w,
        card_row("c", "todo", LOOP).__replace__(
            completed_at=CREATED, human_confirmed_at=CREATED, human_confirmed_by_actor_id="p"
        ),
    )
    w.state.qa_cycles = {
        "open": qa_cycle_row("open", LOOP, 2, status="in_progress"),
        "done": qa_cycle_row("done", LOOP, 1, status="rejected"),
        "other": qa_cycle_row("other", OTHER, 1, status="pending"),
    }
    w.state.plans = {"p": plan_row("p", LOOP)}
    w.service.update(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", payload=CardUpdate(version=1, completed=False)
    )
    card = w.card("c")
    assert (card.completed_at, card.human_confirmed_at, card.human_confirmed_by_actor_id) == (
        None,
        None,
        None,
    )
    statuses = {cycle.id: cycle.status for cycle in w.state.qa_cycles.values()}
    assert statuses == {"open": "superseded", "done": "rejected", "other": "pending"}
    assert w.state.qa_cycles["open"].updated_at == STAMP
    after = w.state.loops[LOOP]
    assert (after.implementation_approval_id, after.qa_approval_id) == (None, None)
    assert after.analysis_approval_id == "an"
    assert after.stage == "replanning"
    assert w.actions() == [("loop.reopened_work", "c"), ("card.updated", "c")]
    system = w.state.activity[0]
    assert (system.actor_id, system.actor_type, system.request_id) == ("system", "system", None)
    assert json.loads(system.changes_json) == {"revalidation_required": True}


@pytest.mark.parametrize(
    ("assignee", "expected"),
    [
        ("person", ("person", "user", "Grace")),
        ("helper", ("helper", "agent", "Helper")),
    ],
)
def test_a_person_or_an_enabled_agent_can_be_assigned(
    settings: Settings, assignee: str, expected: tuple[str, str, str]
) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP))
    w.service.update(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id="c",
        payload=CardUpdate(version=1, assignee_actor_id=assignee),
    )
    card = w.card("c")
    assert (card.assignee_actor_id, card.assignee_type, card.assignee_name) == expected
    assert (card.assigned_at, card.assigned_by_actor_id, card.version) == (STAMP, "actor-1", 2)
    assert json.loads(w.state.activity[0].changes_json) == {
        "assignee": {
            "before": None,
            "after": expected[0],
            "name": expected[2],
            "type": expected[1],
        }
    }
    w.service.update(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id="c",
        payload=CardUpdate(version=2, assignee_actor_id=assignee),
    )
    assert w.card("c").version == 2
    w.service.update(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id="c",
        payload=CardUpdate(version=2, clear_assignee=True),
    )
    card = w.card("c")
    assert (card.assignee_actor_id, card.assignee_type, card.assigned_at, card.version) == (
        None,
        None,
        None,
        3,
    )


@pytest.mark.parametrize(
    ("assignee", "message"),
    [
        ("asleep", "Agent is disabled and cannot be assigned"),
        ("gone", "Assignee must be a human user or a registered agent"),
        ("nobody", "Assignee must be a human user or a registered agent"),
    ],
)
def test_a_disabled_or_unknown_assignee_is_refused(
    settings: Settings, assignee: str, message: str
) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP))
    with pytest.raises(ValidationFailure) as refused:
        w.service.update(
            HUMAN,
            BOARD_ID,
            loop_id=LOOP,
            card_id="c",
            payload=CardUpdate(version=1, assignee_actor_id=assignee),
        )
    assert (refused.value.message, refused.value.details) == (
        message,
        {"assignee_actor_id": assignee},
    )
    assert w.card("c").assignee_actor_id is None


# --- move, archive, restore -----------------------------------------------------------------------


def test_a_move_places_the_card_and_renumbers_when_no_gap_is_left(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("a", "todo", LOOP).__replace__(position=1))
    put(w, card_row("b", "todo", LOOP).__replace__(position=2))
    put(w, card_row("m", "doing", LOOP))
    entry = w.service.move(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id="m",
        payload=CardMove(version=1, list_id="todo", position=1),
    )
    positions = {card.id: (card.list_id, card.position) for card in w.state.cards.values()}
    assert positions == {"a": ("todo", 1024), "b": ("todo", 2048), "m": ("todo", 1536)}
    assert (entry["version"], entry["updated_at"]) == (2, STAMP)
    assert w.card("a").version == 1
    assert json.loads(w.state.activity[0].changes_json) == {
        "from_list_id": "doing",
        "to_list_id": "todo",
        "position": 1,
    }
    w.service.move(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id="m",
        payload=CardMove(version=2, list_id="todo", position=99),
    )
    assert w.card("m").position == 3072


def test_a_move_inside_the_same_list_leaves_the_card_out_of_its_neighbours(
    settings: Settings,
) -> None:
    w = world(settings)
    put(w, card_row("a", "todo", LOOP))
    put(w, card_row("b", "todo", LOOP).__replace__(position=2048))
    w.service.move(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id="a",
        payload=CardMove(version=1, list_id="todo", position=1),
    )
    assert (w.card("a").position, w.card("b").position) == (3072, 2048)


def test_a_move_stays_inside_its_loop_and_checks_the_version(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP))
    with pytest.raises(Conflict) as other:
        w.service.move(
            HUMAN,
            BOARD_ID,
            loop_id=LOOP,
            card_id="c",
            payload=CardMove(version=1, list_id="elsewhere", position=0),
        )
    assert (other.value.code, other.value.details) == ("loop_mismatch", {"target_loop_id": OTHER})
    for list_id in ("shelf", "missing"):
        with pytest.raises(ValidationFailure):
            w.service.move(
                HUMAN,
                BOARD_ID,
                loop_id=LOOP,
                card_id="c",
                payload=CardMove(version=1, list_id=list_id, position=0),
            )
    with pytest.raises(VersionConflict):
        w.service.move(
            HUMAN,
            BOARD_ID,
            loop_id=LOOP,
            card_id="c",
            payload=CardMove(version=5, list_id="doing", position=0),
        )
    assert w.card("c").list_id == "todo"


def test_archive_and_restore_are_idempotent_and_restore_appends(settings: Settings) -> None:
    w = world(settings)
    put(w, card_row("c", "todo", LOOP, plan_item_id="item").__replace__(completed_at=CREATED))
    put(w, card_row("d", "todo", LOOP).__replace__(position=4096))
    entry = w.service.archive(HUMAN, BOARD_ID, loop_id=LOOP, card_id="c")
    assert (entry["archived_at"], entry["version"]) == (STAMP, 2)
    w.service.archive(HUMAN, BOARD_ID, loop_id=LOOP, card_id="c")
    assert json.loads(w.state.activity[0].changes_json) == {
        "completed": True,
        "still_required": True,
    }
    entry = w.service.restore(HUMAN, BOARD_ID, loop_id=LOOP, card_id="c")
    assert (entry["archived_at"], entry["position"], entry["version"]) == (None, 5120, 3)
    w.service.restore(HUMAN, BOARD_ID, loop_id=LOOP, card_id="c")
    assert w.actions() == [("card.archived", "c"), ("card.restored", "c")]
    w.service.archive(HUMAN, BOARD_ID, loop_id=LOOP, card_id="d")
    assert json.loads(w.state.activity[-1].changes_json) == {
        "completed": False,
        "still_required": False,
    }
    w.state.loops[LOOP] = loop_row(LOOP, cancelled_at=STAMP)
    for change in (w.service.archive, w.service.restore):
        with pytest.raises(Conflict) as refused:
            change(HUMAN, BOARD_ID, loop_id=LOOP, card_id="c")
        assert refused.value.code == "loop_read_only"
    with pytest.raises(Forbidden):
        w.service.archive(READER, BOARD_ID, loop_id=LOOP, card_id="c")


# --- a key reports before it takes another Ticket -------------------------------------------------

KEY = ActorContext(
    actor_id="key-1", actor_type="agent", actor_name="Key", scopes=SCOPES, credential_id="cred-1"
)
OTHER_KEY = ActorContext(
    actor_id="key-2", actor_type="agent", actor_name="Second", scopes=SCOPES, credential_id="cred-2"
)
REPORT = "A comment, a wait or a completion on the Ticket since you took it"


def taken(settings: Settings, by: ActorContext = KEY) -> World:
    """``by`` took ``a`` (L-1-001) from Todo to Doing; ``b`` (L-1-002) waits in Todo and a
    person's ``c`` is in Doing; Review is a third column after Doing."""
    w = world(settings)
    w.state.lists["review"] = list_row("review", LOOP, 4096, name="Review")
    put(w, card_row("a", "todo", LOOP).__replace__(ticket_key="L-1-001", title="Read the log"))
    put(w, card_row("b", "todo", LOOP).__replace__(ticket_key="L-1-002", position=2048))
    put(w, card_row("c", "doing", LOOP))
    take(w, by, "a")
    return w


def take(w: World, actor: ActorContext, card_id: str, list_id: str = "doing") -> CardEntry:
    """``actor`` moves the card to ``list_id`` at its current version."""
    move = CardMove(version=w.card(card_id).version, list_id=list_id, position=0)
    return w.service.move(actor, BOARD_ID, loop_id=LOOP, card_id=card_id, payload=move)


def test_a_key_is_refused_another_ticket_while_one_it_took_has_no_report(
    settings: Settings,
) -> None:
    w = taken(settings)
    before = (w.card("b"), list(w.state.activity), w.store.commits)
    with pytest.raises(Conflict) as refused:
        take(w, KEY, "b")
    error = refused.value
    assert (error.status_code, error.code, error.retryable) == (409, "report_required", False)
    assert error.message == "Report on the Tickets you took before you take another one"
    assert error.details == {
        "tickets": [
            {
                "id": "a",
                "key": "L-1-001",
                "title": "Read the log",
                "loop_id": LOOP,
                "loop_key": "L-1",
                "taken_at": STAMP,
            }
        ],
        "report": REPORT,
    }
    # Nothing is written: b keeps its column and version, and no activity entry is added.
    assert (w.card("b"), w.state.activity, w.store.commits) == before
    assert (w.card("b").list_id, w.card("b").version) == ("todo", 1)
    # A comment the key wrote before it took the Ticket is no report on it.
    w.state.comments["early"] = comment_row("early", "a", actor_id=KEY.actor_id)
    with pytest.raises(Conflict, match="Report on the Tickets"):
        take(w, KEY, "b", "review")


def test_the_moves_own_checks_answer_before_the_report(settings: Settings) -> None:
    w = taken(settings)
    with pytest.raises(VersionConflict):
        w.service.move(
            KEY,
            BOARD_ID,
            loop_id=LOOP,
            card_id="b",
            payload=CardMove(version=5, list_id="doing", position=0),
        )
    with pytest.raises(Conflict) as other:
        take(w, KEY, "b", "elsewhere")
    assert other.value.code == "loop_mismatch"
    with pytest.raises(ValidationFailure):
        take(w, KEY, "b", "shelf")
    w.state.loops[LOOP] = loop_row(LOOP, cancelled_at=STAMP)
    with pytest.raises(Conflict) as closed:
        take(w, KEY, "b")
    assert closed.value.code == "loop_read_only"


def test_a_key_moves_the_ticket_it_took_again_and_puts_any_ticket_back_in_the_first_column(
    settings: Settings,
) -> None:
    w = taken(settings)
    take(w, KEY, "a", "review")  # the same Ticket again, to another column
    take(w, KEY, "a")
    take(w, KEY, "c", "todo")  # a person's Ticket put back where work waits
    assert (w.card("a").list_id, w.card("c").list_id) == ("doing", "todo")
    assert [entry["id"] for entry in w.service.unreported(BOARD_ID, KEY)] == ["a"]
    # Putting its own Ticket back means it no longer holds one, so it may take the next.
    take(w, KEY, "a", "todo")
    take(w, KEY, "b")
    assert [entry["id"] for entry in w.service.unreported(BOARD_ID, KEY)] == ["b"]


# A person is never refused, credential or not; an internal role agent (AGENT) has none.
PERSON_WITH_CREDENTIAL = ActorContext(
    actor_id="actor-3", actor_type="user", actor_name="Ida", scopes=SCOPES, credential_id="cred-3"
)


@pytest.mark.parametrize(
    "mover",
    [HUMAN, PERSON_WITH_CREDENTIAL, AGENT],
    ids=["person", "person-with-credential", "agent-without-credential"],
)
def test_a_person_and_an_actor_without_a_credential_are_never_refused(
    settings: Settings, mover: ActorContext
) -> None:
    w = taken(settings, by=mover)
    take(w, mover, "b")
    take(w, mover, "c", "review")
    assert [w.card(card).list_id for card in ("a", "b", "c")] == ["doing", "doing", "review"]
    assert w.service.unreported(BOARD_ID, mover) == []


@pytest.mark.parametrize("report", ["comment", "wait", "completion"])
def test_a_comment_a_wait_or_a_completion_since_the_move_lets_the_next_move_go(
    settings: Settings, report: str
) -> None:
    w = taken(settings)
    if report == "comment":  # in the second of the move: times are whole seconds
        w.state.comments["m"] = comment_row("m", "a", actor_id=KEY.actor_id, created_at=STAMP)
    elif report == "wait":
        w.state.activity.append(
            activity_row("w", "card.wait_set", "a", actor_id=KEY.actor_id, timestamp=STAMP)
        )
    else:
        w.service.update(
            KEY, BOARD_ID, loop_id=LOOP, card_id="a", payload=CardUpdate(version=2, completed=True)
        )
    take(w, KEY, "b")
    assert w.card("b").list_id == "doing"
    assert [entry["id"] for entry in w.service.unreported(BOARD_ID, KEY)] == ["b"]


def test_another_keys_tickets_without_a_report_do_not_hold_a_key_back(
    settings: Settings,
) -> None:
    w = taken(settings)
    # The second key's comment on a is no report for the first key.
    w.state.comments["m"] = comment_row("m", "a", actor_id=OTHER_KEY.actor_id, created_at=STAMP)
    take(w, OTHER_KEY, "b")
    assert w.card("b").list_id == "doing"
    with pytest.raises(Conflict) as refused:
        take(w, KEY, "c", "review")
    assert refused.value.code == "report_required"
    assert [entry["id"] for entry in w.service.unreported(BOARD_ID, OTHER_KEY)] == ["b"]


def test_unreported_names_a_keys_tickets_oldest_first_and_checks_the_board(
    settings: Settings,
) -> None:
    w = taken(settings)
    w.state.activity.append(
        activity_row("early", "card.moved", "c", actor_id=KEY.actor_id, timestamp=CREATED)
    )
    assert w.service.unreported(BOARD_ID, KEY) == [
        {
            "id": "c",
            "key": None,
            "title": "Card c",
            "loop_id": LOOP,
            "loop_key": "L-1",
            "taken_at": CREATED,
        },
        {
            "id": "a",
            "key": "L-1-001",
            "title": "Read the log",
            "loop_id": LOOP,
            "loop_key": "L-1",
            "taken_at": STAMP,
        },
    ]
    assert w.service.unreported(BOARD_ID, OTHER_KEY) == []
    w.checks.unregistered = frozenset({BOARD_ID})
    with pytest.raises(NotFound):
        w.service.unreported(BOARD_ID, HUMAN)


# --- the mark on the board: when a key took a Ticket it has not reported on -----------------------


def record_unreported_reads(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The card ids of each ``unreported_since`` read the service makes, in call order."""
    asked: list[list[str]] = []
    read = FakeCardRepository.unreported_since

    def recorded(self: FakeCardRepository, card_ids: Sequence[str]) -> dict[str, str | None]:
        asked.append(list(card_ids))
        return read(self, card_ids)

    monkeypatch.setattr(FakeCardRepository, "unreported_since", recorded)
    return asked


def test_get_and_list_answer_when_a_key_took_a_ticket_with_one_read_per_listing(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = taken(settings)
    asked = record_unreported_reads(monkeypatch)
    assert w.service.get(BOARD_ID, loop_id=LOOP, card_id="a")["unreported_since"] == STAMP
    entries, _ = w.service.list(BOARD_ID, loop_id=LOOP, filters=CardFilters(), limit=50, offset=0)
    assert {entry["id"]: entry["unreported_since"] for entry in entries} == {
        "a": STAMP,
        "b": None,
        "c": None,
    }
    # One read for the Ticket, and one for all the listed Tickets, never one per Ticket.
    assert asked == [["a"], [entry["id"] for entry in entries]]
    # The key's comment is its report: the next read answers no mark.
    w.state.comments["m"] = comment_row("m", "a", actor_id=KEY.actor_id, created_at=STAMP)
    assert w.service.get(BOARD_ID, loop_id=LOOP, card_id="a")["unreported_since"] is None


def test_a_keys_move_answers_the_mark_and_a_persons_move_does_not(settings: Settings) -> None:
    w = taken(settings, by=HUMAN)
    assert w.service.get(BOARD_ID, loop_id=LOOP, card_id="a")["unreported_since"] is None
    assert take(w, KEY, "b")["unreported_since"] == STAMP
    # The Ticket the key completes is no longer marked; a completion is a report.
    done = w.service.update(
        KEY, BOARD_ID, loop_id=LOOP, card_id="b", payload=CardUpdate(version=2, completed=True)
    )
    assert done["unreported_since"] is None
