"""Sending a Ticket's work back on the fakes: only a signed-in person, only from the Loop's review
column, with a reason; a completed Ticket is reopened, moved to the first column, the reason is
commented and recorded, the wait is left alone, and completing the Ticket again closes the return.

The service runs its real code; the repositories, both units of work, the registry checks, the plan
views, the clock and the id source are the typed fakes in ``tests/unit/fakes``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailure, VersionConflict
from app.db.generated.board import CardsRow, LoopsRow
from app.schemas.cards import CardUpdate
from app.services.cards import CardService
from app.services.ticket_completion import confirm_delivery
from app.services.ticket_returns import (
    NOT_IN_REVIEW,
    REASON_REQUIRED,
    REASON_TOO_LONG,
    RETURN_REASON_MAX_CHARS,
    TicketReturnService,
    return_comment,
)
from tests.unit.fakes.board import (
    BOARD_ID,
    CREATED,
    BoardState,
    FakeBoardChecks,
    FakeBoardRepositories,
    FakeBoardUnitOfWork,
    card_row,
    list_row,
    loop_row,
    plan_row,
    qa_cycle_row,
)
from tests.unit.fakes.plans import FakePlanViews, plan_views
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
STAMP = "2026-12-14T10:00:00Z"
LOOP = "loop-a"
OTHER = "loop-b"
REASON = "The empty list still shows an error."
SCOPES = frozenset({"cards:read", "cards:write"})
HUMAN = ActorContext(actor_id="actor-1", actor_type="user", actor_name="Ada", scopes=SCOPES)
AGENT = ActorContext(actor_id="agent-1", actor_type="agent", actor_name="Bot", scopes=SCOPES)
# A person's own key: a user identity, but it came through a key.
PERSONS_KEY = ActorContext(
    actor_id="actor-1",
    actor_type="user",
    actor_name="Ada",
    scopes=SCOPES,
    credential_id="cred-1",
)
READER = ActorContext(
    actor_id="actor-2", actor_type="user", actor_name="Reader", scopes=frozenset({"cards:read"})
)


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"new-{self.issued}"


@dataclass(slots=True)
class World:
    state: BoardState
    store: FakeBoardUnitOfWork
    cards: CardService
    service: TicketReturnService

    def card(self, card_id: str) -> CardsRow:
        return self.state.cards[card_id]

    def actions(self) -> list[str]:
        return [entry.action for entry in self.state.activity]


def world(settings: Settings, loop: LoopsRow | None = None) -> World:
    """Loop ``LOOP`` with Backlog, Todo, Review (marked) and Done; Loop ``OTHER`` with its own
    Review; Ticket ``c`` completed in Review."""
    state = BoardState()
    state.loops = {
        LOOP: loop or loop_row(LOOP, stage="in_progress"),
        OTHER: loop_row(OTHER).__replace__(sequence=2, key="L-2"),
    }
    state.lists = {
        "backlog": list_row("backlog", LOOP, 1024, name="Backlog"),
        "todo": list_row("todo", LOOP, 2048, name="Todo"),
        "review": list_row("review", LOOP, 3072, name="Review", is_review=True),
        "done": list_row("done", LOOP, 4096, name="Done"),
        "elsewhere": list_row("elsewhere", OTHER, 1024, name="Review", is_review=True),
    }
    state.cards = {
        "c": card_row("c", "review", LOOP).__replace__(completed_at=CREATED),
        "b": card_row("b", "backlog", LOOP).__replace__(position=1024),
    }
    store = FakeBoardUnitOfWork(state)
    checks = FakeBoardChecks()
    ids = Ids()
    cards = CardService(
        settings,
        checks,
        store,
        FakeRegistryUnitOfWork(RegistryState()),
        plans=plan_views(FakePlanViews()),
        clock=lambda: NOW,
        new_id=ids,
    )
    service = TicketReturnService(checks, store, cards, clock=lambda: NOW, new_id=ids)
    return World(state, store, cards, service)


def send_back(w: World, actor: ActorContext = HUMAN, **overrides: object) -> None:
    card_id = str(overrides.get("card_id", "c"))
    loop_id = str(overrides.get("loop_id", LOOP))
    version = overrides.get("version", w.card(card_id).version if card_id in w.state.cards else 1)
    reason = str(overrides.get("reason", REASON))
    assert isinstance(version, int)
    w.service.return_ticket(
        actor, BOARD_ID, loop_id=loop_id, card_id=card_id, version=version, reason=reason
    )


# --- who and where -------------------------------------------------------------------------------


@pytest.mark.parametrize("actor", [AGENT, PERSONS_KEY])
def test_a_key_is_refused_as_a_persons_decision(settings: Settings, actor: ActorContext) -> None:
    w = world(settings)
    before = w.card("c")
    with pytest.raises(Forbidden) as refused:
        send_back(w, actor)
    assert refused.value.code == "human_action_required"
    assert w.card("c") == before
    assert w.state.returns == []
    assert w.store.commits == 0


def test_a_person_without_the_write_scope_is_refused(settings: Settings) -> None:
    w = world(settings)
    with pytest.raises(Forbidden):
        send_back(w, READER)
    assert w.state.returns == []


@pytest.mark.parametrize("reason", ["", "   ", "\n\t"])
def test_a_blank_reason_is_refused(settings: Settings, reason: str) -> None:
    w = world(settings)
    with pytest.raises(ValidationFailure) as refused:
        send_back(w, reason=reason)
    assert refused.value.status_code == 422
    assert refused.value.code == REASON_REQUIRED
    assert w.state.returns == []


def test_a_reason_over_the_limit_is_refused_and_one_at_it_is_kept_trimmed(
    settings: Settings,
) -> None:
    w = world(settings)
    with pytest.raises(ValidationFailure) as refused:
        send_back(w, reason="x" * (RETURN_REASON_MAX_CHARS + 1))
    assert refused.value.code == REASON_TOO_LONG
    send_back(w, reason=f"  {'x' * RETURN_REASON_MAX_CHARS}  ")
    assert w.state.returns[0].reason == "x" * RETURN_REASON_MAX_CHARS


@pytest.mark.parametrize("column", ["backlog", "todo", "done"])
def test_a_ticket_outside_the_review_column_is_refused(settings: Settings, column: str) -> None:
    w = world(settings)
    w.state.cards["c"] = w.card("c").__replace__(list_id=column)
    with pytest.raises(Conflict) as refused:
        send_back(w)
    assert refused.value.code == NOT_IN_REVIEW
    details = refused.value.details
    assert details is not None
    assert (details["list_id"], details["review_list_id"]) == (column, "review")
    assert w.state.returns == []


def test_a_loop_without_a_marked_review_column_refuses(settings: Settings) -> None:
    w = world(settings)
    w.state.lists["review"] = w.state.lists["review"].__replace__(is_review=0)
    with pytest.raises(Conflict) as refused:
        send_back(w)
    assert refused.value.code == NOT_IN_REVIEW
    details = refused.value.details
    assert details is not None and details["review_list_id"] is None


def test_a_review_column_named_done_never_takes_a_return(settings: Settings) -> None:
    w = world(settings)
    w.state.lists["review"] = w.state.lists["review"].__replace__(is_review=0)
    w.state.lists["done"] = w.state.lists["done"].__replace__(is_review=1)
    w.state.cards["c"] = w.card("c").__replace__(list_id="done")
    with pytest.raises(Conflict) as refused:
        send_back(w)
    assert refused.value.code == NOT_IN_REVIEW


def test_an_archived_ticket_or_a_qa_task_is_refused(settings: Settings) -> None:
    w = world(settings)
    w.state.cards["c"] = w.card("c").__replace__(archived_at=CREATED)
    with pytest.raises(Conflict) as archived:
        send_back(w)
    assert archived.value.code == NOT_IN_REVIEW
    w.state.cards["c"] = w.card("c").__replace__(archived_at=None, kind="qa")
    with pytest.raises(Conflict) as qa:
        send_back(w)
    assert qa.value.code == "qa_decision_required"


def test_the_wrong_loop_an_old_version_and_an_unknown_ticket_are_refused(
    settings: Settings,
) -> None:
    w = world(settings)
    with pytest.raises(Conflict) as mismatch:
        send_back(w, loop_id=OTHER)
    assert mismatch.value.code == "loop_mismatch"
    with pytest.raises(VersionConflict) as stale:
        send_back(w, version=w.card("c").version + 1)
    assert stale.value.code == "version_conflict"
    with pytest.raises(NotFound):
        send_back(w, card_id="missing", version=1)
    assert w.state.returns == []


OPEN_LOOP = loop_row(LOOP, stage="in_progress")


@pytest.mark.parametrize(
    "loop",
    [
        OPEN_LOOP.__replace__(completed_at=CREATED, stage="completed"),
        OPEN_LOOP.__replace__(cancelled_at=CREATED),
        OPEN_LOOP.__replace__(archived_at=CREATED),
    ],
)
def test_a_read_only_loop_refuses(settings: Settings, loop: LoopsRow) -> None:
    w = world(settings, loop)
    with pytest.raises(Conflict) as refused:
        send_back(w)
    assert refused.value.code == "loop_read_only"


# --- what a return does --------------------------------------------------------------------------


def test_a_completed_ticket_in_review_is_reopened_moved_commented_and_recorded(
    settings: Settings,
) -> None:
    loop = loop_row(LOOP, stage="awaiting_qa").__replace__(
        implementation_approval_id="impl", qa_approval_id="qa", analysis_approval_id="an"
    )
    w = world(settings, loop)
    w.state.cards["c"] = w.card("c").__replace__(
        human_confirmed_at=CREATED, human_confirmed_by_actor_id="p"
    )
    w.state.qa_cycles = {"open": qa_cycle_row("open", LOOP, 1, status="in_progress")}
    w.state.plans = {"p": plan_row("p", LOOP)}
    version = w.card("c").version
    entry = w.service.return_ticket(
        HUMAN, BOARD_ID, loop_id=LOOP, card_id="c", version=version, reason=f"  {REASON}  "
    )
    card = w.card("c")
    assert (card.completed_at, card.human_confirmed_at, card.human_confirmed_by_actor_id) == (
        None,
        None,
        None,
    )
    # The end of the first column.
    assert card.list_id == "backlog"
    assert card.position > w.card("b").position
    assert card.version > version
    assert entry["list_id"] == "backlog" and entry["version"] == card.version
    # The QA prepared against the old work is superseded and the delivery approvals cleared.
    assert w.state.qa_cycles["open"].status == "superseded"
    after = w.state.loops[LOOP]
    assert (after.implementation_approval_id, after.qa_approval_id) == (None, None)
    assert after.analysis_approval_id == "an"
    (returned,) = w.state.returns
    assert (
        returned.card_id,
        returned.loop_id,
        returned.from_list_id,
        returned.reason,
        returned.actor_id,
        returned.actor_name,
        returned.created_at,
        returned.resolved_at,
    ) == ("c", LOOP, "review", REASON, "actor-1", "Ada", STAMP, None)
    (comment,) = w.state.comments.values()
    assert (comment.card_id, comment.actor_id, comment.created_at) == ("c", "actor-1", STAMP)
    assert comment.content == return_comment("Review", "Backlog", REASON)
    assert REASON in comment.content
    assert w.actions() == ["loop.reopened_work", "card.updated", "card.returned"]
    logged = json.loads(w.state.activity[-1].changes_json)
    assert logged == {
        "return_id": returned.id,
        "comment_id": comment.id,
        "from_list_id": "review",
        "to_list_id": "backlog",
        "reopened": True,
    }
    assert w.store.commits == 1


def test_an_open_ticket_in_review_moves_back_without_a_reopening(settings: Settings) -> None:
    w = world(settings)
    w.state.cards["c"] = w.card("c").__replace__(completed_at=None)
    w.state.qa_cycles = {"open": qa_cycle_row("open", LOOP, 1, status="in_progress")}
    send_back(w)
    assert w.card("c").list_id == "backlog"
    assert w.state.qa_cycles["open"].status == "in_progress"
    assert w.actions() == ["card.returned"]
    assert json.loads(w.state.activity[-1].changes_json)["reopened"] is False


def test_a_return_leaves_the_wait_alone(settings: Settings) -> None:
    w = world(settings)
    w.state.cards["c"] = w.card("c").__replace__(
        completed_at=None,
        waiting_for="information",
        waiting_reason="Which browsers count",
        waiting_set_at=CREATED,
        waiting_set_by="actor-1",
        waiting_stop="Sent outside",
    )
    before = w.card("c")
    send_back(w)
    after = w.card("c")
    assert (
        after.waiting_for,
        after.waiting_reason,
        after.waiting_set_at,
        after.waiting_set_by,
        after.waiting_stop,
    ) == (
        before.waiting_for,
        before.waiting_reason,
        before.waiting_set_at,
        before.waiting_set_by,
        before.waiting_stop,
    )


def test_completing_the_ticket_again_resolves_its_open_return(settings: Settings) -> None:
    w = world(settings)
    send_back(w)
    assert w.state.returns[0].resolved_at is None
    w.cards.update(
        HUMAN,
        BOARD_ID,
        loop_id=LOOP,
        card_id="c",
        payload=CardUpdate(version=w.card("c").version, completed=True),
    )
    assert w.state.returns[0].resolved_at == STAMP
    assert FakeBoardRepositories(w.state).returns.open_for("c") is None


def test_a_persons_confirmation_of_a_human_ticket_resolves_its_return(settings: Settings) -> None:
    w = world(settings)
    w.state.cards["c"] = w.card("c").__replace__(completed_at=None)
    send_back(w)
    repos = FakeBoardRepositories(w.state)
    confirm_delivery(repos, w.card("c"), "actor-1", "2026-12-15T10:00:00Z")
    assert w.state.returns[0].resolved_at == "2026-12-15T10:00:00Z"


def test_sending_a_ticket_back_again_closes_the_earlier_return(settings: Settings) -> None:
    w = world(settings)
    send_back(w)
    w.state.cards["c"] = w.card("c").__replace__(list_id="review")
    send_back(w, reason="Still failing on the empty list.")
    first, second = w.state.returns
    assert first.resolved_at == STAMP
    assert (second.reason, second.resolved_at) == ("Still failing on the empty list.", None)
    assert len(w.state.comments) == 2
