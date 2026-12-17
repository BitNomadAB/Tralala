"""Closing a Loop says, for each open delivery Ticket, whether it is done: the ones a person calls
done (``completed_tickets``) are completed by the acceptance, whatever the plan's order, and the
rest are left (``accept_unfinished``). Calling Tickets done is a signed-in person's own session
only: every context that came through a key is refused, the editor form and a Fasttrack key
included, and both keep what they could do before."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.context import DECIDE_SCOPE, ActorContext, EditorDecision
from app.core.errors import Conflict, Forbidden
from app.schemas.loop_qa import ImplementationAcceptance
from app.services.loop_qa import LoopQaService
from app.services.plan_views import OpenDeliveryTicket
from tests.unit.fakes.board import BOARD_ID, BoardState, card_row, list_row
from tests.unit.test_loop_qa_service import (
    ADA,
    BOT,
    LOOP,
    NOW,
    SCOPES,
    UNFINISHED,
    UNP_OPEN,
    accept,
    actions,
    make,
    make_without_plan,
)

SECOND: OpenDeliveryTicket = {
    "id": "t-2",
    "ticket_key": "L-1-P01-002",
    "title": "Card t-2",
    "completed_at": None,
    "archived_at": NOW,
}
"""The Ticket ``second_ticket`` adds, as the service names it."""


def second_ticket(state: BoardState) -> None:
    """A second open delivery Ticket that everything stops from an ordinary completion: only a
    person can do it, it waits for an answer and it is archived. And a Done column, so a
    completion has somewhere to put a Ticket."""
    state.lists["list-done"] = list_row("list-done", LOOP, 2, name="Done")
    state.cards["t-2"] = card_row("t-2", "list-a", LOOP, archived_at=NOW).__replace__(
        kind="ticket",
        ticket_key="L-1-P01-002",
        required_actor="human",
        waiting_for="decision",
        waiting_reason="Which one?",
    )


def nothing_written(state: BoardState) -> None:
    assert (state.approvals, state.activity, state.qa_cycles, state.history) == ([], [], {}, {})
    assert state.cards["t-1"].completed_at is None
    assert state.loops[LOOP].version == 1


def editor_form_key() -> ActorContext:
    """The owner's context built for an answer given in the editor's form (``ask_person``)."""
    return ActorContext(
        actor_id="actor-1",
        actor_type="user",
        actor_name="Ada",
        scopes=SCOPES | {DECIDE_SCOPE},
        credential_id="key-ed",
        editor_decision=EditorDecision(credential_id="key-ed", key_name="Laptop"),
    )


def fasttrack_key() -> ActorContext:
    """The owner's context built for a daily decision through ``fasttrack_decide``."""
    return editor_form_key().__replace__(
        credential_id="key-ft",
        editor_decision=EditorDecision(
            credential_id="key-ft", key_name="Desktop", channel="fasttrack_key"
        ),
    )


def changes_of(state: BoardState, card_id: str) -> dict[str, object]:
    (entry,) = [row for row in state.activity if row.entity_id == card_id]
    loaded: dict[str, object] = json.loads(entry.changes_json)
    return loaded


# --- a person ------------------------------------------------------------------------------------


def test_the_tickets_a_person_calls_done_are_completed_by_the_acceptance(tmp_path: Path) -> None:
    service, state, generation = make(tmp_path, open_ticket=True)
    second_ticket(state)
    versions =(state.cards["t-1"].version, state.cards["t-2"].version)
    result = accept(service, completed_tickets=["t-2", "t-1"])
    first, second = state.cards["t-1"], state.cards["t-2"]
    # The plain Ticket is completed and goes where a completion puts it.
    assert (first.completed_at, first.version, first.list_id) == (NOW, versions[0] + 1, "list-done")
    assert (first.human_confirmed_at, first.human_confirmed_by_actor_id) == (None, None)
    # What the person says stands past the wait and the archive, and their word confirms a
    # Ticket only a person can do. The archived one stays where it is, its wait as it was.
    assert (second.completed_at, second.version, second.list_id) == (
        NOW,
        versions[1] + 1,
        "list-a",
    )
    assert (second.human_confirmed_at, second.human_confirmed_by_actor_id) == (NOW, "actor-1")
    assert (second.waiting_for, second.archived_at) == ("decision", NOW)
    assert changes_of(state, "t-1") == {
        "completed": {"before": False, "after": True},
        "list_id": {"before": "list-a", "after": "list-done"},
        "at_acceptance": True,
    }
    assert changes_of(state, "t-2") == {
        "completed": {"before": False, "after": True},
        "at_acceptance": True,
        "human_confirmation": {"actor_id": "actor-1"},
        "waiting_for": "decision",
    }
    (decision,) = state.approvals
    assert json.loads(decision.revisions_json) == {
        "qa_status": "not_tested",
        "attestation": {},
        "completed": ["L-1-P01-001", "L-1-P01-002"],
    }
    # The decision is bound to the Tickets as it left them.
    assert json.loads(json.loads(decision.source_hashes_json)["delivery_baseline"]) == [
        {"completed_at": NOW, "ticket_key": "L-1-P01-001"},
        {"completed_at": NOW, "ticket_key": "L-1-P01-002"},
    ]
    assert actions(state) == [
        "card.updated",
        "card.updated",
        "loop.accepted_as_done",
        "loop.qa_cycle_created",
        "loop.implementation_accepted",
    ]
    named = state.activity[2]
    assert (named.actor_id, json.loads(named.changes_json)) == (
        "actor-1",
        {"tickets": ["L-1-P01-001", "L-1-P01-002"]},
    )
    assert generation.started == [("actor-1", BOARD_ID, LOOP, "qa")]
    # The answer names them as they were when the person called them done.
    assert (result["completed"], result["unfinished"]) == ([UNFINISHED, SECOND], [])


def test_one_acceptance_completes_some_tickets_and_leaves_the_rest_not_done(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path, open_ticket=True)
    second_ticket(state)
    record = accept(
        service,
        qa_status="passed",
        attestation={"scope": "the export", "results": "all passed"},
        completed_tickets=["t-2"],
        accept_unfinished=True,
        unfinished_ids=["t-1"],
    )
    assert state.loops[LOOP].completed_at == NOW
    assert (state.cards["t-1"].completed_at, state.cards["t-2"].completed_at) == (None, NOW)
    assert (record["completed"], record["unfinished"]) == ([SECOND], [UNFINISHED])
    (stored,) = state.history.values()
    envelope = json.loads(stored.envelope_json)
    assert {
        ticket["key"]: ticket["disposition"] for ticket in envelope["delivery"]["tickets"]
    } == {"L-1-P01-001": "not_done", "L-1-P01-002": "completed"}
    implementation = next(
        entry for entry in envelope["human_decisions"] if entry["scope"] == "implementation"
    )
    decided = implementation["revisions"]
    assert (decided["completed"], decided["unfinished"]) == (["L-1-P01-002"], ["L-1-P01-001"])
    assert [
        entry["changes"]["tickets"]
        for entry in envelope["activity"]
        if entry["action"] in {"loop.accepted_as_done", "loop.accepted_unfinished"}
    ] == [["L-1-P01-002"], ["L-1-P01-001"]]


def test_a_person_calls_the_open_tickets_of_a_loop_without_a_plan_done(tmp_path: Path) -> None:
    service, state, _, _ = make_without_plan(tmp_path, open_ticket=True)
    record = accept(service, completed_tickets=["u-2"])
    assert state.loops[LOOP].completed_at == NOW
    assert state.cards["u-2"].completed_at == NOW
    (decision,) = state.approvals
    assert json.loads(decision.revisions_json) == {
        "without_plan": True,
        "completed": ["L-1-UNP-002"],
    }
    assert actions(state) == ["card.updated", "loop.accepted_as_done", "loop.completed"]
    (stored,) = state.history.values()
    envelope = json.loads(stored.envelope_json)
    assert {
        ticket["key"]: ticket["disposition"] for ticket in envelope["delivery"]["tickets"]
    } == {"L-1-UNP-001": "completed", "L-1-UNP-002": "completed", "L-1-UNP-003": "archived"}
    assert (record["completed"], record["unfinished"]) == ([UNP_OPEN], [])


# --- one coherent answer -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"completed_tickets": ["t-2"]},
        {"completed_tickets": ["t-1"], "accept_unfinished": True, "unfinished_ids": []},
        {"completed_tickets": ["t-1", "t-2", "t-3"]},
        {"completed_tickets": ["t-1", "t-2", "x-1"]},
        {"completed_tickets": ["t-1", "t-2", "u-1"]},
        {"completed_tickets": ["t-1"], "accept_unfinished": False, "unfinished_ids": ["t-2"]},
    ],
    ids=[
        "one-left-out",
        "one-left-out-beside-the-ones-left",
        "one-completed-already",
        "another-loops-ticket",
        "work-outside-the-plan",
        "left-without-accept-unfinished",
    ],
)
def test_done_and_not_done_must_together_be_the_open_tickets(
    tmp_path: Path, fields: dict[str, object]
) -> None:
    service, state, generation = make(tmp_path, open_ticket=True)
    second_ticket(state)
    state.cards["t-3"] = card_row("t-3", "list-a", LOOP).__replace__(
        kind="ticket", ticket_key="L-1-P01-003", completed_at=NOW
    )
    state.cards["x-1"] = card_row("x-1", "list-x", "loop-x").__replace__(kind="ticket")
    state.cards["u-1"] = card_row("u-1", "list-a", LOOP).__replace__(kind="manual")
    with pytest.raises(Conflict) as refused:
        accept(service, **fields)
    # The person is shown the Tickets not done now, and nothing was written.
    assert refused.value.code == "unfinished_changed"
    assert refused.value.details == {"open": [UNFINISHED, SECOND]}
    nothing_written(state)
    assert state.cards["t-2"].completed_at is None
    assert generation.started == []


def test_a_ticket_is_either_done_or_not_done() -> None:
    with pytest.raises(ValidationError):
        ImplementationAcceptance(
            version=1, completed_tickets=["t-1"], accept_unfinished=True, unfinished_ids=["t-1"]
        )
    assert ImplementationAcceptance(version=1).completed_tickets == []


# --- every context that came through a key -------------------------------------------------------


def _refused(
    service: LoopQaService, actor: ActorContext, payload: ImplementationAcceptance
) -> None:
    with pytest.raises(Forbidden) as refused:
        service.accept_implementation(actor, BOARD_ID, loop_id=LOOP, payload=payload)
    assert refused.value.code == "human_action_required"


def _person_key(row: ActorContext) -> ActorContext:
    """A person's own key without a delegated decision: what an ordinary token request is."""
    return row.__replace__(credential_id="key-1", scopes=SCOPES | {DECIDE_SCOPE})


@pytest.mark.parametrize(
    "actor",
    [BOT, BOT.__replace__(credential_id="key-1"), _person_key(ADA)],
    ids=["agent", "agent-key", "persons-own-key"],
)
def test_an_ordinary_key_is_refused_as_before(tmp_path: Path, actor: ActorContext) -> None:
    service, state, _ = make(tmp_path, open_ticket=True)
    _refused(service, actor, ImplementationAcceptance(version=1, completed_tickets=["t-1"]))
    _refused(service, actor, ImplementationAcceptance(version=1))
    nothing_written(state)


def test_the_editor_form_cannot_call_tickets_done(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path, open_ticket=True)
    _refused(
        service, editor_form_key(), ImplementationAcceptance(version=1, completed_tickets=["t-1"])
    )
    nothing_written(state)


def test_the_editor_form_accepts_the_implementation_as_before(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    result = service.accept_implementation(
        editor_form_key(), BOARD_ID, loop_id=LOOP, payload=ImplementationAcceptance(version=1)
    )
    assert (result["finalized"], result["completed"], result["unfinished"]) == (False, [], [])
    assert len(state.qa_cycles) == 1
    (decision,) = state.approvals
    assert "completed" not in json.loads(decision.revisions_json)


def test_a_fasttrack_key_cannot_call_tickets_done(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path, open_ticket=True, workflow_mode="fasttrack")
    closing = {"version": 1, "qa_status": "fasttrack_verified"}
    _refused(
        service,
        fasttrack_key(),
        ImplementationAcceptance.model_validate({**closing, "completed_tickets": ["t-1"]}),
    )
    nothing_written(state)
    # Without plan the same: the key closes such a Loop, but never by calling its Tickets done.
    service, state, _, _ = make_without_plan(tmp_path, open_ticket=True, workflow_mode="fasttrack")
    named = ImplementationAcceptance(version=1, completed_tickets=["u-2"])
    _refused(service, fasttrack_key(), named)
    assert (state.approvals, state.activity, state.history) == ([], [], {})
    assert state.cards["u-2"].completed_at is None


def test_a_fasttrack_key_closes_the_loop_as_before(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path, open_ticket=True, workflow_mode="fasttrack")
    record = service.accept_implementation(
        fasttrack_key(),
        BOARD_ID,
        loop_id=LOOP,
        payload=ImplementationAcceptance(
            version=1,
            qa_status="fasttrack_verified",
            accept_unfinished=True,
            unfinished_ids=["t-1"],
        ),
    )
    assert state.loops[LOOP].completed_at == NOW
    assert (record["completed"], record["unfinished"]) == ([], [UNFINISHED])
    assert state.cards["t-1"].completed_at is None
