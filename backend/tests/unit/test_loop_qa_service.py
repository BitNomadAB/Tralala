"""LoopQaService on the in-memory fakes: accepting implementation opens one QA cycle with its Task
and asks for instructions, instructions and results move the cycle on, and only a complete,
human-accepted cycle finalizes the Loop."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import JsonValue, ValidationError

from app.core.context import DECIDE_SCOPE, ActorContext, EditorDecision
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailure, VersionConflict
from app.db.generated.board import PocDecisionsRow
from app.schemas.loop_generation import GenerationRequest
from app.schemas.loop_qa import (
    ImplementationAcceptance,
    QaDecision,
    QaInstructions,
    QaResultSubmission,
)
from app.services.loop_history import LoopHistoryService
from app.services.loop_links import LoopWorkflowLinks
from app.services.loop_qa import LoopQaService, render_qa_task
from app.services.loop_qa_acceptance import check_unfinished_seen, outside_plan_seen
from app.services.plan_views import (
    OpenDeliveryTicket,
    UnplannedTicket,
    open_delivery,
    unplanned_tickets,
)
from tests.unit.clocks import clock_at
from tests.unit.decision_questions import LAPTOP, changes, question_row, through
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    card_row,
    list_row,
    loop_row,
    phase_row,
    plan_row,
)
from tests.unit.fakes.loop_links import WorkflowCalls
from tests.unit.test_loop_history_service import Files, Ids, Index

NOW = "2026-11-03T10:00:00Z"
MOMENT = datetime(2026, 11, 3, 10, 0, tzinfo=UTC)
LOOP = "loop-a"
SCOPES = frozenset({"loops:review", "loops:write", "loops:generate"})
ADA = ActorContext(actor_id="actor-1", actor_type="user", actor_name="Ada", scopes=SCOPES)
BOT = ActorContext(actor_id="bot", actor_type="agent", actor_name="Bot", scopes=SCOPES)

UNFINISHED = {
    "id": "t-1",
    "ticket_key": "L-1-P01-001",
    "title": "Card t-1",
    "completed_at": None,
    "archived_at": None,
}
"""The delivery Ticket ``make(open_ticket=True)`` leaves open, as the service names it."""

INSTRUCTIONS = QaInstructions.model_validate(
    {
        "summary": "Check the export",
        "scenarios": [
            {
                "id": "S1",
                "title": "Export works",
                "kind": "happy_path",
                "steps_ai": ["Call the export"],
                "steps_human": ["Click Export"],
                "expected_result": "A file is written",
            },
            {
                "id": "S2",
                "title": "Bad input is refused",
                "kind": "failure_path",
                "steps_human": ["Upload a broken file"],
                "expected_result": "An error is shown",
            },
        ],
    }
)


class Generation:
    def __init__(self) -> None:
        self.started: list[tuple[str, str, str, str]] = []

    def __call__(
        self, actor: ActorContext, board_id: str, loop_id: str, request: GenerationRequest
    ) -> None:
        self.started.append((actor.actor_id, board_id, loop_id, request.purpose))


def make(
    tmp_path: Path,
    *,
    open_ticket: bool = False,
    qa_phase: bool = False,
    workflow_mode: str = "strict",
) -> tuple[LoopQaService, BoardState, Generation]:
    state = BoardState()
    state.loops[LOOP] = loop_row(LOOP, stage="in_progress").__replace__(current_plan_id="plan-1")
    state.plans["plan-1"] = plan_row("plan-1", LOOP)
    state.phases["phase-1"] = phase_row("phase-1", LOOP, "plan-1", 1)
    if qa_phase:
        state.phases["phase-qa"] = phase_row("phase-qa", LOOP, "plan-1", 2).__replace__(
            is_qa_phase=1
        )
    state.lists["list-a"] = list_row("list-a", LOOP, 1)
    state.cards["t-1"] = card_row("t-1", "list-a", LOOP).__replace__(
        kind="ticket", ticket_key="L-1-P01-001", completed_at=None if open_ticket else NOW
    )
    store = FakeBoardUnitOfWork(state)
    ids = Ids()
    boards = FakeBoardChecks(workflow_modes={BOARD_ID: workflow_mode})
    history = LoopHistoryService(
        boards, store, Files(tmp_path), Index(), clock=clock_at(NOW), new_id=ids
    )
    links = LoopWorkflowLinks()
    generation = Generation()
    service = LoopQaService(
        boards,
        store,
        history,
        links,
        idempotency_ttl_seconds=3600,
        clock=lambda: MOMENT,
        new_id=ids,
    )
    links.bind(
        start_generation=generation,
        apply_qa_instructions=service.apply_instructions,
        start_human_view=WorkflowCalls().start_human_view,
    )
    return service, state, generation


def accept(service: LoopQaService, **fields: object) -> Mapping[str, object]:
    payload = ImplementationAcceptance.model_validate({"version": 1, **fields})
    return service.accept_implementation(ADA, BOARD_ID, loop_id=LOOP, payload=payload)


def actions(state: BoardState) -> list[str]:
    return [entry.action for entry in state.activity]


# --- accepting implementation -----------------------------------------------------------------


def test_accepting_implementation_opens_a_qa_cycle_with_its_task(tmp_path: Path) -> None:
    service, state, generation = make(tmp_path)
    result = accept(service, note="done")
    (cycle,) = state.qa_cycles.values()
    task = state.cards[cycle.card_id or ""]
    (qa_phase,) = [phase for phase in state.phases.values() if phase.is_qa_phase == 1]
    loop = state.loops[LOOP]
    assert (cycle.cycle_number, cycle.status, cycle.instruction_revision) == (1, "pending", 0)
    assert (qa_phase.name, qa_phase.number, qa_phase.plan_id) == ("Verification", 2, "plan-1")
    assert (task.kind, task.required_actor, task.priority, task.position) == (
        "qa",
        "human",
        "none",
        2048,
    )
    assert (task.title, task.ticket_key, task.phase_id) == (
        "QA — Loop loop-a",
        "L-1-QA02-001",
        qa_phase.id,
    )
    assert task.plan_revision_id == "plan-1"
    assert json.loads(cycle.delivery_baseline) == [
        {"completed_at": NOW, "ticket_key": "L-1-P01-001"}
    ]
    assert loop.active_qa_cycle_id == cycle.id
    assert loop.version == 2
    (decision,) = state.approvals
    assert (decision.scope, decision.decision, decision.feedback) == (
        "implementation",
        "approved",
        "done",
    )
    assert loop.implementation_approval_id == decision.id
    assert actions(state) == ["loop.qa_cycle_created", "loop.implementation_accepted"]
    assert generation.started == [("actor-1", BOARD_ID, LOOP, "qa")]
    assert (result["id"], result["finalized"], result["stage"]) == (cycle.id, False, loop.stage)
    assert result["results"] == []
    assert "ai_instructions_json" not in result


def test_a_second_acceptance_reuses_the_open_cycle(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path, qa_phase=True)
    accept(service)
    # The fakes hold no planning documents, so the refreshed stage is not an execution stage.
    state.loops[LOOP] = state.loops[LOOP].__replace__(stage="awaiting_qa")
    payload = ImplementationAcceptance(version=2)
    service.accept_implementation(ADA, BOARD_ID, loop_id=LOOP, payload=payload)
    assert len(state.qa_cycles) == 1
    assert [card.kind for card in state.cards.values()].count("qa") == 1
    assert [phase.id for phase in state.phases.values() if phase.is_qa_phase == 1] == ["phase-qa"]


def test_open_delivery_tickets_block_acceptance(tmp_path: Path) -> None:
    service, state, generation = make(tmp_path, open_ticket=True)
    with pytest.raises(Conflict) as refused:
        accept(service)
    assert refused.value.code == "ticket_blocked"
    assert refused.value.details == {"open": [UNFINISHED]}
    assert state.qa_cycles == {}
    assert state.approvals == []
    assert generation.started == []


def test_a_person_may_accept_the_implementation_without_the_unfinished_tickets(
    tmp_path: Path,
) -> None:
    service, state, generation = make(tmp_path, open_ticket=True)
    result = accept(
        service, accept_unfinished=True, unfinished_ids=["t-1"], note="the rest is dropped"
    )
    # The Ticket is left as it was: accepting never completes it.
    assert state.cards["t-1"].completed_at is None
    (cycle,) = state.qa_cycles.values()
    (decision,) = state.approvals
    assert (decision.scope, decision.decision) == ("implementation", "approved")
    # The decision and the Loop's activity name what was left unfinished.
    assert json.loads(decision.revisions_json) == {
        "qa_status": "not_tested",
        "attestation": {},
        "unfinished": ["L-1-P01-001"],
    }
    assert actions(state) == [
        "loop.accepted_unfinished",
        "loop.qa_cycle_created",
        "loop.implementation_accepted",
    ]
    named = state.activity[0]
    assert (named.actor_id, json.loads(named.changes_json)) == (
        "actor-1",
        {"tickets": ["L-1-P01-001"]},
    )
    assert json.loads(cycle.delivery_baseline) == [
        {"completed_at": None, "ticket_key": "L-1-P01-001"}
    ]
    assert generation.started == [("actor-1", BOARD_ID, LOOP, "qa")]
    assert (result["finalized"], result["unfinished"]) == (False, [UNFINISHED])


def test_accepting_without_unfinished_tickets_names_none_when_all_are_done(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path)
    result = accept(service, accept_unfinished=True, unfinished_ids=[])
    (decision,) = state.approvals
    assert json.loads(decision.revisions_json) == {"qa_status": "not_tested", "attestation": {}}
    assert actions(state) == ["loop.qa_cycle_created", "loop.implementation_accepted"]
    assert result["unfinished"] == []


@pytest.mark.parametrize(
    "seen",
    [[], ["t-1", "t-2"], ["t-2"]],
    ids=["one-more-is-open", "one-was-completed", "another-is-open"],
)
def test_accepting_without_the_unfinished_tickets_is_refused_when_they_changed(
    tmp_path: Path, seen: list[str]
) -> None:
    service, state, generation = make(tmp_path, open_ticket=True)
    with pytest.raises(Conflict) as refused:
        accept(service, accept_unfinished=True, unfinished_ids=seen)
    # The person is shown the Tickets that are not done now and decides on those.
    assert refused.value.code == "unfinished_changed"
    assert refused.value.details == {"open": [UNFINISHED]}
    assert (state.approvals, state.activity, state.qa_cycles) == ([], [], {})
    assert state.loops[LOOP].version == 1
    assert generation.started == []


def test_accepting_without_the_unfinished_tickets_takes_the_list_in_any_order(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path, open_ticket=True)
    state.cards["t-2"] = card_row("t-2", "list-a", LOOP).__replace__(
        kind="ticket", ticket_key="L-1-P01-002", completed_at=None
    )
    result = accept(service, accept_unfinished=True, unfinished_ids=["t-2", "t-1", "t-2"])
    (decision,) = state.approvals
    assert json.loads(decision.revisions_json)["unfinished"] == ["L-1-P01-001", "L-1-P01-002"]
    second = {**UNFINISHED, "id": "t-2", "ticket_key": "L-1-P01-002", "title": "Card t-2"}
    assert result["unfinished"] == [UNFINISHED, second]


def test_accepting_without_the_unfinished_tickets_names_the_ones_seen() -> None:
    with pytest.raises(ValidationError):
        ImplementationAcceptance(version=1, accept_unfinished=True)
    # Without accept_unfinished the list is not needed, and it is not read.
    assert ImplementationAcceptance(version=1).unfinished_ids is None


def test_leaving_tickets_unfinished_is_a_persons_decision(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path, open_ticket=True)
    payload = ImplementationAcceptance(version=1, accept_unfinished=True, unfinished_ids=["t-1"])
    with pytest.raises(Forbidden) as refused:
        service.accept_implementation(BOT, BOARD_ID, loop_id=LOOP, payload=payload)
    assert refused.value.code == "human_action_required"
    assert state.approvals == []
    assert state.activity == []


def test_an_external_qa_pass_completes_the_loop_past_its_unfinished_tickets(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path, open_ticket=True)
    state.cards["t-2"] = card_row("t-2", "list-a", LOOP).__replace__(
        kind="ticket", ticket_key="L-1-P01-002", completed_at=NOW
    )
    attestation = {"scope": "the export", "results": "all passed"}
    record = accept(
        service,
        qa_status="passed",
        attestation=attestation,
        accept_unfinished=True,
        unfinished_ids=["t-1"],
    )
    loop = state.loops[LOOP]
    assert loop.completed_at == NOW
    assert record["unfinished"] == [UNFINISHED]
    # Completing the Loop does not complete the Ticket: it stays not done, and so reads not_done.
    assert state.cards["t-1"].completed_at is None
    (stored,) = state.history.values()
    envelope = json.loads(stored.envelope_json)
    assert {
        ticket["key"]: ticket["disposition"] for ticket in envelope["delivery"]["tickets"]
    } == {"L-1-P01-001": "not_done", "L-1-P01-002": "completed"}
    # The snapshot holds the decision that left it, and the activity that names it.
    implementation = next(
        entry for entry in envelope["human_decisions"] if entry["scope"] == "implementation"
    )
    assert implementation["revisions"]["unfinished"] == ["L-1-P01-001"]
    assert [
        entry["changes"]
        for entry in envelope["activity"]
        if entry["action"] == "loop.accepted_unfinished"
    ] == [{"tickets": ["L-1-P01-001"]}]


def test_unplanned_work_never_blocks_acceptance_and_the_answer_names_what_is_open(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path)
    state.cards["u-1"] = card_row("u-1", "list-a", LOOP).__replace__(
        kind="manual", ticket_key="L-1-UNP-001", title="Rename the export"
    )
    state.cards["u-2"] = card_row("u-2", "list-a", LOOP).__replace__(
        kind="manual", ticket_key="L-1-UNP-002", completed_at=NOW
    )
    result = accept(service)
    assert result["unplanned_open"] == [
        {
            "id": "u-1",
            "key": "L-1-UNP-001",
            "title": "Rename the export",
            "completed_at": None,
            "archived_at": None,
            "workplace": "unknown",
            "waiting_for": "nothing",
            "state": "ready",
        }
    ]
    assert len(state.qa_cycles) == 1


PLAN_OPEN: OpenDeliveryTicket = {
    "id": "t-1",
    "ticket_key": "L-1-P01-001",
    "title": "Card t-1",
    "completed_at": None,
    "archived_at": None,
}
OUTSIDE_OPEN: UnplannedTicket = {
    "id": "u-1",
    "key": "L-1-UNP-001",
    "title": "Rename the export",
    "completed_at": None,
    "archived_at": None,
    "workplace": "unknown",
    "waiting_for": "nothing",
    "state": "ready",
}


def test_a_close_that_names_the_tickets_outside_the_plan_leaves_the_plan_check_its_own() -> None:
    payload = ImplementationAcceptance(
        version=1, accept_unfinished=True, unfinished_ids=["t-1", "u-1"]
    )
    settling = outside_plan_seen([PLAN_OPEN], [OUTSIDE_OPEN], payload)
    assert settling.unfinished_ids == ["t-1"]
    assert settling.accept_unfinished
    # The plan's own check sees exactly its own open Ticket named, and lets it be left.
    assert check_unfinished_seen([PLAN_OPEN], settling) == []
    assert payload.unfinished_ids == ["t-1", "u-1"]


@pytest.mark.parametrize(
    "payload",
    [
        ImplementationAcceptance(version=1),
        ImplementationAcceptance(version=1, accept_unfinished=True, unfinished_ids=["t-1"]),
    ],
    ids=["nothing-named", "only-the-plans"],
)
def test_a_close_that_leaves_out_a_ticket_outside_the_plan_is_refused_with_both_kinds(
    payload: ImplementationAcceptance,
) -> None:
    with pytest.raises(Conflict) as caught:
        outside_plan_seen([PLAN_OPEN], [OUTSIDE_OPEN], payload)
    assert caught.value.code == "unfinished_changed"
    assert caught.value.details == {
        "open": [
            PLAN_OPEN,
            {
                "id": "u-1",
                "ticket_key": "L-1-UNP-001",
                "title": "Rename the export",
                "completed_at": None,
                "archived_at": None,
            },
        ]
    }


def test_a_persons_close_with_an_open_ticket_outside_the_plan_is_unchanged(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path, workflow_mode="fasttrack")
    state.cards["u-1"] = card_row("u-1", "list-a", LOOP).__replace__(
        kind="manual", ticket_key="L-1-UNP-001", title="Rename the export"
    )
    record = accept(service, qa_status="fasttrack_verified")
    assert record["qa_status"] == "fasttrack_verified"
    assert record["unplanned_open"] == [OUTSIDE_OPEN]
    assert state.cards["u-1"].completed_at is None
    # Only a close through a Fasttrack key names them, so only it records them.
    (decision,) = [row for row in state.approvals if row.scope == "implementation"]
    assert "unfinished_outside_plan" not in json.loads(decision.revisions_json)


def test_acceptance_without_an_active_plan_needs_approval(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    state.plans.clear()
    with pytest.raises(Conflict) as refused:
        accept(service)
    assert refused.value.code == "approval_required"
    assert state.qa_cycles == {}


def test_an_acceptance_without_a_column_for_the_qa_task_is_refused(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    state.lists.clear()
    with pytest.raises(Conflict) as refused:
        accept(service)
    assert refused.value.code == "loop_required"
    assert state.qa_cycles == {}


def test_acceptance_is_a_human_decision_on_the_current_version(tmp_path: Path) -> None:
    service, _, _ = make(tmp_path)
    with pytest.raises(Forbidden) as refused:
        service.accept_implementation(
            BOT, BOARD_ID, loop_id=LOOP, payload=ImplementationAcceptance(version=1)
        )
    assert refused.value.code == "human_action_required"
    with pytest.raises(VersionConflict):
        accept(service, version=3)


def test_the_right_to_decide_in_the_editor_does_not_let_a_key_accept(tmp_path: Path) -> None:
    """The right alone opens nothing: a key that holds it is refused as every key is."""
    service, state, _ = make(tmp_path)
    key = BOT.__replace__(scopes=SCOPES | {DECIDE_SCOPE}, credential_id="key-1")
    with pytest.raises(Forbidden) as refused:
        service.accept_implementation(
            key, BOARD_ID, loop_id=LOOP, payload=ImplementationAcceptance(version=1)
        )
    assert refused.value.code == "human_action_required"
    assert state.qa_cycles == {}


def test_an_external_qa_pass_finalizes_the_loop(tmp_path: Path) -> None:
    service, state, generation = make(tmp_path)
    attestation = {"scope": "the export", "results": "all passed"}
    record = accept(service, qa_status="passed", attestation=attestation)
    loop = state.loops[LOOP]
    implementation, qa = state.approvals
    assert (implementation.scope, qa.scope) == ("implementation", "qa")
    assert loop.qa_approval_id == qa.id
    assert loop.implementation_approval_id == implementation.id
    assert loop.completed_at == NOW
    (stored,) = state.history.values()
    assert record["id"] == stored.id
    assert state.qa_cycles == {}
    assert generation.started == []


def test_an_external_qa_pass_needs_an_attestation(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    with pytest.raises(Exception) as refused:
        accept(service, qa_status="passed", attestation={"scope": "the export"})
    assert "attestation" in str(refused.value)
    assert state.history == {}


# --- instructions and results -----------------------------------------------------------------


def test_submitted_instructions_fill_both_views_and_the_task(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    accept(service)
    (cycle,) = state.qa_cycles.values()
    task_version = state.cards[cycle.card_id or ""].version
    entry = service.submit_instructions(BOT, BOARD_ID, loop_id=LOOP, payload=INSTRUCTIONS)
    (cycle,) = state.qa_cycles.values()
    task = state.cards[cycle.card_id or ""]
    assert (cycle.status, cycle.instruction_revision) == ("instructions_ready", 1)
    assert task.description == render_qa_task(INSTRUCTIONS, 1)
    assert task.version == task_version + 1
    ai_view = json.loads(cycle.ai_instructions_json)
    human_view = json.loads(cycle.human_instructions_json)
    assert entry["ai_instructions"] == ai_view
    assert entry["human_instructions"] == human_view
    assert [scenario["id"] for scenario in ai_view["scenarios"]] == ["S1", "S2"]
    assert ai_view["provenance"]["agent_id"] == "bot"
    assert "provenance" not in human_view
    assert service.get_instructions(cycle) is not None


def test_submitted_instructions_name_no_generation_run(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    accept(service)
    service.submit_instructions(BOT, BOARD_ID, loop_id=LOOP, payload=INSTRUCTIONS)
    (cycle,) = state.qa_cycles.values()
    assert cycle.generation_run_id is None


def test_results_move_the_cycle_into_progress(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    accept(service)
    service.submit_instructions(ADA, BOARD_ID, loop_id=LOOP, payload=INSTRUCTIONS)
    payload = QaResultSubmission.model_validate(
        {"results": [{"scenario_id": "S1", "status": "passed", "evidence": "log"}]}
    )
    entry = service.submit_results(BOT, BOARD_ID, loop_id=LOOP, payload=payload)
    (cycle,) = state.qa_cycles.values()
    (result,) = state.qa_results
    assert cycle.status == "in_progress"
    assert (result.actor_id, result.instruction_revision, result.tested_baseline) == (
        "bot",
        1,
        cycle.delivery_baseline,
    )
    assert entry["results"] == [
        {
            "id": result.id,
            "cycle_id": cycle.id,
            "scenario_id": "S1",
            "status": "passed",
            "reason": "",
            "evidence": "log",
            "actor_id": "bot",
            "actor_type": "agent",
            "actor_name": "Bot",
            "tested_baseline": cycle.delivery_baseline,
            "instruction_revision": 1,
            "disposition_approved_by_actor_id": None,
            "disposition_note": "",
            "created_at": NOW,
        }
    ]
    assert actions(state)[-1] == "loop.qa_results_recorded"


def test_results_need_an_open_cycle(tmp_path: Path) -> None:
    service, _, _ = make(tmp_path)
    payload = QaResultSubmission.model_validate(
        {"results": [{"scenario_id": "S1", "status": "passed"}]}
    )
    with pytest.raises(NotFound) as missing:
        service.submit_results(BOT, BOARD_ID, loop_id=LOOP, payload=payload)
    assert missing.value.code == "qa_incomplete"


# --- the decision -----------------------------------------------------------------------------


def _ready(tmp_path: Path, results: list[dict[str, str]]) -> tuple[LoopQaService, BoardState, str]:
    service, state, _ = make(tmp_path)
    accept(service)
    service.submit_instructions(ADA, BOARD_ID, loop_id=LOOP, payload=INSTRUCTIONS)
    service.submit_results(
        BOT, BOARD_ID, loop_id=LOOP, payload=QaResultSubmission.model_validate({"results": results})
    )
    (cycle,) = state.qa_cycles.values()
    return service, state, cycle.id


def decision(cycle_id: str, decision: str, **fields: object) -> QaDecision:
    return QaDecision.model_validate(
        {"version": 2, "cycle_id": cycle_id, "decision": decision, **fields}
    )


def test_unresolved_scenarios_block_acceptance(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(
        tmp_path,
        [
            {"scenario_id": "S1", "status": "failed", "reason": "crash"},
            {"scenario_id": "S2", "status": "not_applicable"},
        ],
    )
    with pytest.raises(Conflict) as refused:
        service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted"))
    assert refused.value.code == "qa_incomplete"
    assert refused.value.details == {
        "blockers": [
            {"scenario_id": "S1", "reason": "failed", "detail": "crash"},
            {"scenario_id": "S2", "reason": "not_applicable_requires_human_approval"},
        ]
    }
    assert state.loops[LOOP].completed_at is None


def test_accepting_a_complete_cycle_finalizes_the_loop(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(
        tmp_path,
        [
            {"scenario_id": "S1", "status": "passed"},
            {"scenario_id": "S2", "status": "not_applicable", "reason": "no uploads"},
        ],
    )
    record = service.decide(
        ADA,
        BOARD_ID,
        loop_id=LOOP,
        payload=decision(cycle_id, "accepted", not_applicable_approvals=["S2"], note="ok"),
    )
    cycle = state.qa_cycles[cycle_id]
    loop = state.loops[LOOP]
    qa = state.approvals[-1]
    assert cycle.card_id and state.cards[cycle.card_id].completed_at == NOW
    assert (cycle.status, cycle.decided_by_actor_id, cycle.decision_note) == (
        "accepted",
        "actor-1",
        "ok",
    )
    assert (qa.scope, loop.qa_approval_id, loop.completed_at) == ("qa", qa.id, NOW)
    assert [result.disposition_approved_by_actor_id for result in state.qa_results] == [
        None,
        "actor-1",
    ]
    (stored,) = state.history.values()
    assert record["id"] == stored.id
    assert "loop.qa_accepted" in actions(state)
    again = service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted"))
    assert again["id"] == stored.id


def test_qa_moves_from_review_to_done_on_decision(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    state.lists["review"] = list_row("review", LOOP, 2, name="Review")
    state.lists["done"] = list_row("done", LOOP, 3, name="Done")
    accept(service)
    (cycle,) = state.qa_cycles.values()
    assert cycle.card_id and state.cards[cycle.card_id].list_id == "review"
    service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle.id, "rejected"))
    assert state.cards[cycle.card_id].list_id == "done"
    with pytest.raises(Conflict, match="closed"):
        service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle.id, "accepted"))


def test_a_rejection_closes_the_cycle_and_replays_by_key(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(tmp_path, [{"scenario_id": "S1", "status": "failed"}])
    answer = service.decide(
        ADA, BOARD_ID, loop_id=LOOP, payload=decision(
            cycle_id, "rejected", note="redo"
        ), idempotency_key="k1"
    )
    cycle = state.qa_cycles[cycle_id]
    assert (cycle.status, cycle.decision_note) == ("rejected", "redo")
    assert cycle.card_id and state.cards[cycle.card_id].completed_at == NOW
    assert (answer["id"], answer["status"]) == (cycle_id, "rejected")
    assert actions(state)[-1] == "loop.qa_rejected"
    replay = service.decide(
        ADA, BOARD_ID, loop_id=LOOP, payload=decision(
            cycle_id, "rejected", note="redo"
        ), idempotency_key="k1"
    )
    assert replay == answer
    assert actions(state).count("loop.qa_rejected") == 1


def test_a_completed_loop_refuses_a_decision_on_an_open_cycle(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(tmp_path, [{"scenario_id": "S1", "status": "passed"}])
    state.loops[LOOP] = state.loops[LOOP].__replace__(stage="completed", completed_at=NOW)
    with pytest.raises(Conflict) as refused:
        service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted"))
    assert refused.value.code == "loop_read_only"


def test_a_qa_decision_needs_the_review_scope(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(tmp_path, [{"scenario_id": "S1", "status": "passed"}])
    writer = ADA.__replace__(scopes=frozenset({"loops:write"}))
    with pytest.raises(Forbidden) as refused:
        service.decide(writer, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted"))
    assert refused.value.details == {"required_scope": "loops:review"}
    assert state.qa_cycles[cycle_id].status == "in_progress"


def test_a_cancelled_loop_refuses_a_qa_decision(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(tmp_path, [{"scenario_id": "S1", "status": "passed"}])
    state.loops[LOOP] = state.loops[LOOP].__replace__(stage="cancelled", cancelled_at=NOW)
    with pytest.raises(Conflict) as refused:
        service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted"))
    assert refused.value.code == "loop_read_only"
    assert state.qa_cycles[cycle_id].status == "in_progress"


def test_a_qa_decision_on_a_version_the_loop_no_longer_has_is_refused(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(tmp_path, [{"scenario_id": "S1", "status": "passed"}])
    with pytest.raises(VersionConflict):
        service.decide(
            ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted", version=1)
        )
    assert state.qa_cycles[cycle_id].status == "in_progress"
    assert state.loops[LOOP].completed_at is None


def test_a_qa_decision_on_a_cycle_the_loop_does_not_have_is_refused(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(tmp_path, [{"scenario_id": "S1", "status": "passed"}])
    with pytest.raises(NotFound) as refused:
        service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision("cycle-elsewhere", "accepted"))
    assert refused.value.code == "qa_incomplete"
    assert state.qa_cycles[cycle_id].status == "in_progress"


def test_a_qa_decision_on_an_accepted_cycle_of_an_open_loop_answers_its_history(
    tmp_path: Path,
) -> None:
    service, state, cycle_id = _ready(
        tmp_path,
        [{"scenario_id": "S1", "status": "passed"}, {"scenario_id": "S2", "status": "passed"}],
    )
    record = service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted"))
    loop = state.loops[LOOP].__replace__(stage="qa", completed_at=None)
    state.loops[LOOP] = loop
    approvals = len(state.approvals)
    again = service.decide(
        ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted", version=loop.version)
    )
    assert again["id"] == record["id"]
    assert len(state.approvals) == approvals


def test_revised_instructions_invalidate_earlier_results(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(
        tmp_path,
        [{"scenario_id": "S1", "status": "passed"}, {"scenario_id": "S2", "status": "passed"}],
    )
    service.submit_instructions(ADA, BOARD_ID, loop_id=LOOP, payload=INSTRUCTIONS)
    with pytest.raises(Conflict) as refused:
        service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "accepted"))
    assert refused.value.details == {
        "blockers": [
            {"scenario_id": "S1", "reason": "instructions_revised"},
            {"scenario_id": "S2", "reason": "instructions_revised"},
        ]
    }
    assert state.qa_cycles[cycle_id].instruction_revision == 2


# --- a Loop without a plan --------------------------------------------------------------------

UNP_OPEN = {
    "id": "u-2",
    "ticket_key": "L-1-UNP-002",
    "title": "Card u-2",
    "completed_at": None,
    "archived_at": None,
}
"""The Ticket ``make_without_plan(open_ticket=True)`` leaves open, as the service names it."""


def store_of(service: LoopQaService) -> FakeBoardUnitOfWork:
    store = service.store
    assert isinstance(store, FakeBoardUnitOfWork)
    return store


def make_without_plan(
    tmp_path: Path,
    *,
    open_ticket: bool = False,
    stage: str = "in_progress",
    workflow_mode: str = "strict",
) -> tuple[LoopQaService, BoardState, Generation, FakeBoardUnitOfWork]:
    """A Loop that runs its Tickets without a plan: no plan and no Phase, and outside ``draft``
    its manual Tickets, one completed, one archived and, with ``open_ticket``, one open."""
    service, state, generation = make(tmp_path, workflow_mode=workflow_mode)
    state.loops[LOOP] = loop_row(LOOP, stage=stage)
    state.plans.clear()
    state.phases.clear()
    state.cards.clear()
    if stage != "draft":
        state.cards["u-1"] = card_row("u-1", "list-a", LOOP).__replace__(
            kind="manual", ticket_key="L-1-UNP-001", completed_at=NOW
        )
        state.cards["u-3"] = card_row("u-3", "list-a", LOOP, archived_at=NOW).__replace__(
            kind="manual", ticket_key="L-1-UNP-003"
        )
    if open_ticket:
        state.cards["u-2"] = card_row("u-2", "list-a", LOOP).__replace__(
            kind="manual", ticket_key="L-1-UNP-002"
        )
    return service, state, generation, store_of(service)


def test_a_loop_without_a_plan_closes_in_one_decision(tmp_path: Path) -> None:
    service, state, generation, store = make_without_plan(tmp_path)
    # What the payload says of QA is not read: such a Loop has no QA to report on.
    record = accept(service, note="small fix", qa_status="passed", attestation={})
    loop = state.loops[LOOP]
    (decision,) = state.approvals
    assert (decision.scope, decision.decision, decision.feedback) == (
        "implementation",
        "approved",
        "small fix",
    )
    assert json.loads(decision.revisions_json) == {"without_plan": True}
    assert (loop.stage, loop.completed_at, loop.version) == ("completed", NOW, 3)
    assert (loop.implementation_approval_id, loop.qa_approval_id) == (decision.id, None)
    # No QA cycle, no QA Task, no QA decision and no request for QA instructions.
    assert (state.qa_cycles, loop.active_qa_cycle_id) == ({}, None)
    assert [card.kind for card in state.cards.values()] == ["manual", "manual"]
    assert generation.started == []
    # The decision and the history are one write.
    assert (store.commits, store.rollbacks) == (1, 0)
    (stored,) = state.history.values()
    assert (stored.qa_status, loop.history_id, record["id"]) == ("not_run", stored.id, stored.id)
    envelope = json.loads(stored.envelope_json)
    assert (envelope["loop"]["without_plan"], envelope["loop"]["stage"]) == (True, "in_progress")
    assert (envelope["qa"], envelope["qa_attestation"]) == ({"cycles": [], "results": []}, {})
    assert {
        ticket["key"]: (ticket["kind"], ticket["disposition"])
        for ticket in envelope["delivery"]["tickets"]
    } == {"L-1-UNP-001": ("manual", "completed"), "L-1-UNP-003": ("manual", "archived")}
    assert (record["without_plan"], record["qa_status"]) == (True, "not_run")
    assert (record["unfinished"], record["unplanned_open"]) == ([], [])
    assert actions(state) == ["loop.completed"]


def test_an_open_ticket_holds_up_closing_a_loop_without_a_plan(tmp_path: Path) -> None:
    service, state, generation, store = make_without_plan(tmp_path, open_ticket=True)
    with pytest.raises(Conflict) as refused:
        accept(service)
    assert refused.value.code == "ticket_blocked"
    # Only the open Ticket is named: neither the completed nor the archived one.
    assert refused.value.details == {"open": [UNP_OPEN]}
    assert (state.approvals, state.history, state.activity) == ([], {}, [])
    assert state.loops[LOOP].completed_at is None
    assert (store.commits, store.rollbacks, generation.started) == (0, 1, [])


def test_a_person_closes_a_loop_without_a_plan_without_its_open_tickets(tmp_path: Path) -> None:
    service, state, _, store = make_without_plan(tmp_path, open_ticket=True)
    # A Ticket from before the keys is named by its id.
    state.cards["u-0"] = card_row("u-0", "list-a", LOOP).__replace__(kind="manual")
    keyless = {**UNP_OPEN, "id": "u-0", "ticket_key": None, "title": "Card u-0"}
    record = accept(
        service, accept_unfinished=True, unfinished_ids=["u-0", "u-2"], note="the rest is dropped"
    )
    loop = state.loops[LOOP]
    assert loop.completed_at == NOW
    # Closing the Loop never completes a Ticket: each stays as it was, and so reads not_done.
    assert (state.cards["u-0"].completed_at, state.cards["u-2"].completed_at) == (None, None)
    (decision,) = state.approvals
    assert json.loads(decision.revisions_json) == {
        "without_plan": True,
        "unfinished": ["u-0", "L-1-UNP-002"],
    }
    assert actions(state) == ["loop.accepted_unfinished", "loop.completed"]
    assert json.loads(state.activity[0].changes_json) == {"tickets": ["u-0", "L-1-UNP-002"]}
    with store.reader(BOARD_ID) as repos:
        states = {ticket["id"]: ticket["state"] for ticket in unplanned_tickets(repos, loop)}
    assert states == {"u-0": "not_done", "u-1": None, "u-2": "not_done", "u-3": "not_done"}
    (stored,) = state.history.values()
    envelope = json.loads(stored.envelope_json)
    assert {
        ticket["id"]: ticket["disposition"] for ticket in envelope["delivery"]["tickets"]
    } == {"u-0": "not_done", "u-1": "completed", "u-2": "not_done", "u-3": "archived"}
    (implementation,) = envelope["human_decisions"]
    assert implementation["revisions"] == {
        "without_plan": True,
        "unfinished": ["u-0", "L-1-UNP-002"],
    }
    # The open Tickets are named once, as what was left; never again as work outside a plan.
    assert (record["unfinished"], record["unplanned_open"]) == ([keyless, UNP_OPEN], [])


def test_closing_a_loop_without_a_plan_is_a_persons_decision_on_its_version(
    tmp_path: Path,
) -> None:
    service, state, _, store = make_without_plan(tmp_path, open_ticket=True)
    payload = ImplementationAcceptance(version=1, accept_unfinished=True, unfinished_ids=["u-2"])
    with pytest.raises(Forbidden) as refused:
        service.accept_implementation(BOT, BOARD_ID, loop_id=LOOP, payload=payload)
    assert refused.value.code == "human_action_required"
    with pytest.raises(VersionConflict):
        accept(service, version=3, accept_unfinished=True, unfinished_ids=["u-2"])
    assert (state.approvals, state.history, state.activity) == ([], {}, [])
    assert state.loops[LOOP].completed_at is None
    assert store.commits == 0


def test_closing_a_loop_without_a_plan_without_other_tickets_than_seen_is_refused(
    tmp_path: Path,
) -> None:
    service, state, _, store = make_without_plan(tmp_path, open_ticket=True)
    # The person saw u-2 open; a Ticket added since is open too.
    state.cards["u-4"] = card_row("u-4", "list-a", LOOP).__replace__(
        kind="manual", ticket_key="L-1-UNP-004"
    )
    with pytest.raises(Conflict) as refused:
        accept(service, accept_unfinished=True, unfinished_ids=["u-2"])
    assert refused.value.code == "unfinished_changed"
    added = {**UNP_OPEN, "id": "u-4", "ticket_key": "L-1-UNP-004", "title": "Card u-4"}
    assert refused.value.details == {"open": [UNP_OPEN, added]}
    assert (state.approvals, state.history, state.activity) == ([], {}, [])
    assert state.loops[LOOP].completed_at is None
    assert store.commits == 0


def test_a_loop_without_a_plan_or_tickets_has_nothing_to_close(tmp_path: Path) -> None:
    service, state, _, _ = make_without_plan(tmp_path, stage="draft")
    with pytest.raises(Conflict) as refused:
        accept(service)
    assert refused.value.code == "approval_required"
    assert (state.approvals, state.history, state.qa_cycles) == ([], {}, {})


def test_open_delivery_of_a_loop_without_a_plan_is_its_open_tickets(tmp_path: Path) -> None:
    _, state, _, store = make_without_plan(tmp_path, open_ticket=True)
    # A Ticket a plan once published does not count in a Loop that runs without one.
    state.cards["t-9"] = card_row("t-9", "list-a", LOOP).__replace__(
        kind="ticket", ticket_key="L-1-P01-009"
    )
    with store.reader(BOARD_ID) as repos:
        assert open_delivery(repos, state.loops[LOOP]) == [UNP_OPEN]
        # With a plan, the same Loop's open delivery is the plan's Tickets, as before.
        planned = state.loops[LOOP].__replace__(current_plan_id="plan-1")
        assert [ticket["id"] for ticket in open_delivery(repos, planned)] == ["t-9"]


# --- the implementation and QA a coding session asked for ----------------------------------------

ASKED = "2026-11-03T09:50:00Z"


def _logged(state: BoardState, action: str) -> dict[str, JsonValue]:
    (row,) = [entry for entry in state.activity if entry.action == action]
    return changes(row)


def test_an_acceptance_that_answers_a_question_names_the_key_in_the_decision(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path)
    state.activity.append(question_row("q-1", "implementation", ("loop", LOOP), at=ASKED))
    accept(service)
    (implementation,) = [row for row in state.approvals if row.scope == "implementation"]
    extra = json.loads(implementation.revisions_json)
    assert extra["asked_through"] == through(LAPTOP)
    assert _logged(state, "loop.implementation_accepted")["asked_through"] == through(LAPTOP)
    assert state.comments == {}


def test_an_acceptance_nobody_asked_for_is_recorded_as_before(tmp_path: Path) -> None:
    service, state, _ = make(tmp_path)
    state.activity.append(question_row("q-1", "qa", ("loop", LOOP), at=ASKED))
    accept(service)
    (implementation,) = [row for row in state.approvals if row.scope == "implementation"]
    assert "asked_through" not in json.loads(implementation.revisions_json)
    assert "asked_through" not in _logged(state, "loop.implementation_accepted")


@pytest.mark.parametrize("outcome", ["accepted", "rejected"])
def test_a_qa_decision_that_answers_a_question_names_the_key(tmp_path: Path, outcome: str) -> None:
    service, state, cycle_id = _ready(
        tmp_path,
        [
            {"scenario_id": "S1", "status": "passed"},
            {"scenario_id": "S2", "status": "passed"},
        ],
    )
    state.activity.append(question_row("q-1", "qa", ("loop", LOOP), at=NOW))
    service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, outcome))
    assert _logged(state, f"loop.qa_{outcome}")["asked_through"] == through(LAPTOP)
    if outcome == "accepted":
        qa = state.approvals[-1]
        assert json.loads(qa.revisions_json)["asked_through"] == through(LAPTOP)
    assert state.comments == {}


def test_a_qa_decision_nobody_asked_for_is_recorded_as_before(tmp_path: Path) -> None:
    service, state, cycle_id = _ready(
        tmp_path,
        [
            {"scenario_id": "S1", "status": "passed"},
            {"scenario_id": "S2", "status": "passed"},
        ],
    )
    service.decide(ADA, BOARD_ID, loop_id=LOOP, payload=decision(cycle_id, "rejected"))
    assert _logged(state, "loop.qa_rejected") == {"cycle_id": cycle_id}


# --- Fasttrack closing, opt-in QA and bulk POC approval on close --------------------------------


def _poc_row(
    decision_id: str,
    sequence: int,
    *,
    kind: str = "decision",
    status: str = "open",
    card_id: str | None = "t-1",
) -> PocDecisionsRow:
    return PocDecisionsRow(
        id=decision_id,
        loop_id=LOOP,
        card_id=card_id,
        sequence=sequence,
        key=f"L-1-POC-{sequence:03d}",
        kind=kind,
        title=f"Item {sequence}",
        chosen="Chosen path.",
        reason="Quickest safe option.",
        alternative="Other option." if kind == "decision" else "",
        change_path="Change later.",
        missing="Need credential." if kind == "missing" else "",
        builds_on="",
        details="",
        status=status,
        feedback="",
        feedback_card_id=None,
        created_by_actor_id="bot",
        created_by_type="agent",
        created_by_name="Bot",
        created_at=NOW,
        answered_by_actor_id="actor-1" if status != "open" else None,
        answered_by_name="Ada" if status != "open" else None,
        answered_at=NOW if status != "open" else None,
        answered_through_channel=None,
        answered_through_key_name=None,
    )


def test_fasttrack_verified_closes_a_planned_loop_in_one_step_without_attestation(
    tmp_path: Path,
) -> None:
    service, state, generation = make(tmp_path, workflow_mode="fasttrack")
    record = accept(service, qa_status="fasttrack_verified", note="Verified in dev")
    loop = state.loops[LOOP]
    implementation, qa = state.approvals
    assert (implementation.scope, qa.scope) == ("implementation", "qa")
    assert json.loads(qa.revisions_json) == {"attestation": {}, "fasttrack_verified": True}
    assert (loop.stage, loop.completed_at) == ("completed", NOW)
    assert (state.qa_cycles, generation.started) == ({}, [])
    (stored,) = state.history.values()
    assert (stored.qa_status, record["qa_status"]) == ("fasttrack_verified", "fasttrack_verified")
    envelope = json.loads(stored.envelope_json)
    assert (envelope["loop"]["qa_status"], envelope["loop"]["fasttrack_verified"]) == (
        "fasttrack_verified",
        True,
    )
    # Completed Loop stays strictly read-only (rule 11b).
    with pytest.raises(Conflict) as refused:
        service.accept_implementation(
            ADA,
            BOARD_ID,
            loop_id=LOOP,
            payload=ImplementationAcceptance(version=loop.version, qa_status="fasttrack_verified"),
        )
    assert refused.value.code == "loop_read_only"


def test_fasttrack_verified_is_refused_on_strict_boards(tmp_path: Path) -> None:
    service, state, generation = make(tmp_path, workflow_mode="strict")
    with pytest.raises(ValidationFailure) as refused:
        accept(service, qa_status="fasttrack_verified")
    assert refused.value.details == {"workflow_mode": "strict", "qa_status": "fasttrack_verified"}
    assert (state.approvals, state.history, state.qa_cycles, generation.started) == ([], {}, {}, [])


def test_formal_qa_remains_available_as_opt_in_on_fasttrack_boards(tmp_path: Path) -> None:
    service, state, generation = make(tmp_path, workflow_mode="fasttrack")
    result = accept(service, qa_status="not_tested", note="Run formal QA")
    assert result["finalized"] is False
    assert len(state.qa_cycles) == 1
    assert state.history == {}
    assert generation.started == [("actor-1", BOARD_ID, LOOP, "qa")]


def test_accept_open_poc_decisions_atomically_approves_decisions_and_keeps_missing_open(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path, workflow_mode="fasttrack")
    state.poc_decisions.extend(
        [
            _poc_row("p-1", 1, kind="decision", status="open"),
            _poc_row("p-2", 2, kind="decision", status="open"),
            _poc_row("p-3", 3, kind="decision", status="ok"),
            _poc_row("p-4", 4, kind="missing", status="open"),
        ]
    )
    record = accept(
        service,
        qa_status="fasttrack_verified",
        accept_open_poc_decisions=True,
    )
    by_id = {row.id: row for row in state.poc_decisions}
    assert record["accepted_poc_decisions"] == ["L-1-POC-001", "L-1-POC-002"]
    assert (by_id["p-1"].status, by_id["p-1"].answered_by_name) == ("ok", "Ada")
    assert by_id["p-2"].status == "ok"
    assert by_id["p-3"].status == "ok"
    # Missing-from-person records are never silently marked OK during Loop close.
    assert by_id["p-4"].status == "open"
    assert _logged(state, "loop.poc_decisions_bulk_answered") == {
        "count": 2,
        "keys": ["L-1-POC-001", "L-1-POC-002"],
        "source": "loop_close",
    }
    # The bulk approval is captured inside the immutable history snapshot.
    (stored,) = state.history.values()
    envelope = json.loads(stored.envelope_json)
    assert any(
        entry["action"] == "loop.poc_decisions_bulk_answered"
        and entry["changes"]["keys"] == ["L-1-POC-001", "L-1-POC-002"]
        for entry in envelope["activity"]
    )
    impl_approval = next(
        item for item in envelope["human_decisions"] if item["scope"] == "implementation"
    )
    assert impl_approval["revisions"]["accepted_poc_decisions"] == ["L-1-POC-001", "L-1-POC-002"]


def test_accept_open_poc_decisions_also_works_when_closing_without_plan(tmp_path: Path) -> None:
    service, state, _, _ = make_without_plan(tmp_path, workflow_mode="fasttrack")
    state.poc_decisions.append(_poc_row("p-1", 1, kind="decision", status="open", card_id="u-1"))
    record = accept(service, accept_open_poc_decisions=True)
    assert (record["qa_status"], record["without_plan"]) == ("not_run", True)
    assert record["accepted_poc_decisions"] == ["L-1-POC-001"]
    assert state.poc_decisions[0].status == "ok"
    assert _logged(state, "loop.poc_decisions_bulk_answered") == {
        "count": 1,
        "keys": ["L-1-POC-001"],
        "source": "loop_close",
    }


@pytest.mark.parametrize(
    "named", [["p-1"], ["p-1", "p-2", "p-4"], ["p-1", "p-2", "p-3"]], ids=["fewer", "missing", "ok"]
)
def test_a_close_that_names_poc_decisions_must_name_exactly_the_open_ones(
    tmp_path: Path, named: list[str]
) -> None:
    service, state, _ = make(tmp_path, workflow_mode="fasttrack")
    state.poc_decisions.extend(
        [
            _poc_row("p-1", 1, kind="decision", status="open"),
            _poc_row("p-2", 2, kind="decision", status="open"),
            _poc_row("p-3", 3, kind="decision", status="ok"),
            _poc_row("p-4", 4, kind="missing", status="open"),
        ]
    )
    with pytest.raises(Conflict) as caught:
        accept(
            service,
            qa_status="fasttrack_verified",
            accept_open_poc_decisions=True,
            poc_decision_ids=named,
        )
    assert caught.value.code == "poc_decisions_changed"
    open_now = [
        {"id": row.id, "key": row.key, "title": row.title}
        for row in state.poc_decisions
        if row.id in ("p-1", "p-2")
    ]
    assert (caught.value.details or {}).get("open") == open_now
    assert [row.status for row in state.poc_decisions] == ["open", "open", "ok", "open"]
    assert state.history == {}
    record = accept(
        service,
        qa_status="fasttrack_verified",
        accept_open_poc_decisions=True,
        poc_decision_ids=["p-2", "p-1"],
    )
    assert record["accepted_poc_decisions"] == ["L-1-POC-001", "L-1-POC-002"]


def test_a_close_through_a_fasttrack_key_names_the_poc_decisions_it_accepts(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path, workflow_mode="fasttrack")
    state.poc_decisions.append(_poc_row("p-1", 1, kind="decision", status="open"))
    with pytest.raises(ValidationFailure) as caught:
        service.accept_implementation(
            _fasttrack_key_actor(),
            BOARD_ID,
            loop_id=LOOP,
            payload=ImplementationAcceptance(
                version=1, qa_status="fasttrack_verified", accept_open_poc_decisions=True
            ),
        )
    assert caught.value.details == {"field": "poc_decision_ids"}
    assert state.poc_decisions[0].status == "open"
    assert state.history == {}


def _fasttrack_key_actor() -> ActorContext:
    return ActorContext(
        actor_id="actor-1",
        actor_type="user",
        actor_name="Ada",
        scopes=SCOPES | {DECIDE_SCOPE},
        credential_id="key-ft",
        editor_decision=EditorDecision(
            credential_id="key-ft", key_name="Desktop", channel="fasttrack_key"
        ),
    )


def test_fasttrack_key_closes_fasttrack_loop_with_honest_taken_through_audit(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path, workflow_mode="fasttrack")
    state.poc_decisions.append(_poc_row("p-1", 1, kind="decision", status="open"))
    ft_actor = _fasttrack_key_actor()
    record = service.accept_implementation(
        ft_actor,
        BOARD_ID,
        loop_id=LOOP,
        payload=ImplementationAcceptance(
            version=1,
            qa_status="fasttrack_verified",
            accept_open_poc_decisions=True,
            poc_decision_ids=["p-1"],
        ),
    )
    assert record["qa_status"] == "fasttrack_verified"
    expected_taken = {"credential_id": "key-ft", "key_name": "Desktop", "via": "fasttrack_key"}
    assert _logged(state, "loop.completed")["taken_through"] == expected_taken
    assert _logged(state, "loop.poc_decisions_bulk_answered")["taken_through"] == expected_taken
    (stored,) = state.history.values()
    envelope = json.loads(stored.envelope_json)
    for item in envelope["human_decisions"]:
        assert item["revisions"]["taken_through"] == expected_taken


def test_fasttrack_key_is_refused_on_strict_boards_and_for_formal_qa(tmp_path: Path) -> None:
    ft_actor = _fasttrack_key_actor()
    strict_service, strict_state, _ = make(tmp_path, workflow_mode="strict")
    with pytest.raises(Forbidden) as strict_refused:
        strict_service.accept_implementation(
            ft_actor, BOARD_ID, loop_id=LOOP, payload=ImplementationAcceptance(version=1)
        )
    assert strict_refused.value.code == "human_action_required"
    assert strict_state.history == {}

    ft_service, ft_state, _ = make(tmp_path, workflow_mode="fasttrack")
    with pytest.raises(Forbidden) as qa_refused:
        ft_service.accept_implementation(
            ft_actor,
            BOARD_ID,
            loop_id=LOOP,
            payload=ImplementationAcceptance(
                version=1,
                qa_status="passed",
                attestation={"scope": "all", "results": "ok"},
            ),
        )
    assert qa_refused.value.code == "human_action_required"
    assert ft_state.history == {}
