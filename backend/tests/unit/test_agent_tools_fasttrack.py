"""``fasttrack_decide`` on the fakes: three-way gate, all seven daily actions, Strict refusal,
``tools/list`` visibility, and what every decision names of what the person was shown (the
revisions, a version, the ids, the stop): refused without it, and refused when it is no longer
what holds."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeIs

import pytest
from pydantic import JsonValue

from app.api.mcp import tool_list
from app.core.config import Settings
from app.core.context import DECIDE_SCOPE, ActorContext
from app.core.errors import Conflict, Forbidden, ValidationFailure, VersionConflict
from app.db.generated.board import PocDecisionsRow
from app.services.agent_tools import fasttrack_decide
from app.services.auth import AuthService
from app.services.cards import CardService
from app.services.loop_documents import LoopDocumentService
from app.services.loop_documents_review import ANALYSIS_SCOPE_KINDS, ROADMAP_SCOPE_KINDS
from app.services.loop_history import LoopHistoryService
from app.services.loop_plans import LoopPlanService
from app.services.loop_qa import LoopQaService
from app.services.loops import LoopService
from app.services.poc_decisions import PocDecisionService
from app.services.ticket_work import TicketWorkService
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    card_row,
    document_row,
    list_row,
    loop_row,
    phase_row,
    plan_row,
)
from tests.unit.fakes.data_files import FakeBootstrapPasswordFile
from tests.unit.fakes.loop_links import WorkflowCalls, bound_links
from tests.unit.fakes.registry import (
    FakeRegistryUnitOfWork,
    RegistryState,
    actor_row,
    credential_row,
    sign_in_row,
)
from tests.unit.test_loop_history_service import Files, Index

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
STAMP = "2026-12-08T12:00:00Z"
LOOP = "loop-ft"
KEY_SCOPES = frozenset({"loops:decide", "loops:read", "cards:read", "boards:read"})


class Ids:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> str:
        self.count += 1
        return f"ft-id-{self.count}"


@dataclass(slots=True)
class FasttrackWorld:
    auth: AuthService
    card: CardService
    loop: LoopService
    loop_document: LoopDocumentService
    loop_qa: LoopQaService
    poc_decisions: PocDecisionService
    ticket_work: TicketWorkService
    state: BoardState
    checks: FakeBoardChecks
    registry: RegistryState


def make_world(
    tmp_path: Path,
    settings: Settings,
    *,
    editor_decisions: bool = True,
    workflow_mode: str = "fasttrack",
) -> FasttrackWorld:
    cfg = settings.model_copy(update={"editor_decisions": editor_decisions})
    reg = RegistryState()
    reg.actors = {
        "user-ada": actor_row("user-ada", name="Ada"),
        "agent-1": actor_row("agent-1", type_="agent", name="Desktop"),
    }
    reg.sign_ins = {"user-ada": sign_in_row("user-ada", role="admin")}
    reg.credentials = {
        "key-1": credential_row(
            "key-1",
            "agent-1",
            owner_actor_id="user-ada",
            scopes=json.dumps(sorted(KEY_SCOPES)),
        ).__replace__(name="Desktop")
    }
    reg_store = FakeRegistryUnitOfWork(reg)
    auth = AuthService(
        cfg,
        reg_store,
        bootstrap_password_file=FakeBootstrapPasswordFile(),
        clock=lambda: NOW,
    )

    state = BoardState()
    state.loops[LOOP] = loop_row(LOOP, stage="in_progress").__replace__(
        key="FT001", current_plan_id="plan-1", execution_policy="analysis_gate"
    )
    state.plans["plan-1"] = plan_row("plan-1", LOOP)
    state.phases["phase-1"] = phase_row("phase-1", LOOP, "plan-1", 1)
    state.lists["list-a"] = list_row("list-a", LOOP, 1)
    state.cards["t-done"] = card_row("t-done", "list-a", LOOP).__replace__(
        kind="ticket", ticket_key="FT001-P01-001", completed_at=STAMP
    )
    state.cards["t-human"] = card_row("t-human", "list-a", LOOP).__replace__(
        kind="ticket",
        ticket_key="FT001-P01-002",
        required_actor="human",
        completed_at=None,
    )
    state.cards["t-wait"] = card_row("t-wait", "list-a", LOOP).__replace__(
        kind="ticket",
        ticket_key="FT001-P01-003",
        waiting_for="decision",
        waiting_reason="Pick target",
        completed_at=None,
    )
    state.documents.extend(
        [
            document_row("doc-info", LOOP, "info", content="Goal"),
            document_row("doc-an-ai", LOOP, "analysis_ai", content="Analysis AI").__replace__(
                source_info_revision_id="doc-info"
            ),
            document_row("doc-an", LOOP, "analysis", content="Analysis brief").__replace__(
                source_info_revision_id="doc-info",
                source_analysis_ai_revision_id="doc-an-ai",
            ),
        ]
    )
    state.poc_decisions.append(
        PocDecisionsRow(
            id="poc-1",
            loop_id=LOOP,
            card_id="t-done",
            sequence=1,
            key="FT001-POC-001",
            kind="decision",
            title="Use SQLite",
            chosen="SQLite per board.",
            reason="Zero infra.",
            alternative="Postgres.",
            change_path="Swap repository.",
            missing="",
            builds_on="",
            details="",
            status="open",
            feedback="",
            feedback_card_id=None,
            created_by_actor_id="agent-1",
            created_by_type="agent",
            created_by_name="Desktop",
            created_at=STAMP,
            answered_by_actor_id=None,
            answered_by_name=None,
            answered_at=None,
            answered_through_channel=None,
            answered_through_key_name=None,
        )
    )

    checks = FakeBoardChecks(workflow_modes={BOARD_ID: workflow_mode})
    store = FakeBoardUnitOfWork(state)
    ids = Ids()
    plans = LoopPlanService(clock=lambda: NOW, new_id=ids)
    cards = CardService(
        cfg, checks, store, reg_store, plans=plans, clock=lambda: NOW, new_id=ids
    )
    loops = LoopService(
        cfg, checks, store, plans=plans, tickets=cards, clock=lambda: NOW, new_id=ids
    )
    links = bound_links(WorkflowCalls())
    docs = LoopDocumentService(
        checks, store, plans, human_view=links.start_human_view, clock=lambda: NOW, new_id=ids
    )
    history = LoopHistoryService(
        checks, store, Files(tmp_path), Index(), clock=clock_at(STAMP), new_id=ids
    )
    qa = LoopQaService(
        checks,
        store,
        history,
        links,
        idempotency_ttl_seconds=3600,
        clock=lambda: NOW,
        new_id=ids,
    )
    poc = PocDecisionService(checks, store, cards, plans=plans, clock=lambda: NOW, new_id=ids)
    work = TicketWorkService(checks, store, cards, clock=lambda: NOW, new_id=ids)
    return FasttrackWorld(
        auth=auth,
        card=cards,
        loop=loops,
        loop_document=docs,
        loop_qa=qa,
        poc_decisions=poc,
        ticket_work=work,
        state=state,
        checks=checks,
        registry=reg,
    )


def shown_revisions(world: FasttrackWorld, scope: str) -> dict[str, JsonValue]:
    """The revisions a person reviewing ``scope`` was shown: the current one of each kind."""
    kinds = ANALYSIS_SCOPE_KINDS if scope == "analysis" else ROADMAP_SCOPE_KINDS
    return {
        row.kind: row.id
        for row in world.state.documents
        if row.loop_id == LOOP and row.kind in kinds and row.is_current == 1
    }


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def result_of(answer: Mapping[str, object]) -> Mapping[str, object]:
    """The service's answer inside a ``fasttrack_decide`` result."""
    result = answer["result"]
    assert _is_mapping(result)
    return result


def key_actor(scopes: frozenset[str] = KEY_SCOPES) -> ActorContext:
    return ActorContext(
        actor_id="agent-1",
        actor_type="agent",
        actor_name="Desktop",
        scopes=scopes,
        credential_id="key-1",
    )


def test_fasttrack_decide_refuses_strict_board_off_setting_and_missing_scope(
    tmp_path: Path, settings: Settings
) -> None:
    strict = make_world(tmp_path, settings, workflow_mode="strict")
    with pytest.raises(Forbidden) as strict_refused:
        fasttrack_decide(
            strict,
            key_actor(),
            {"board_id": BOARD_ID, "loop_id": "FT001", "action": "approve_poc_decisions"},
        )
    assert strict_refused.value.code == "human_action_required"
    assert strict_refused.value.details == {
        "action": "Fasttrack decision",
        "reason": "board_not_fasttrack",
    }

    off = make_world(tmp_path, settings, editor_decisions=False)
    with pytest.raises(Forbidden) as off_refused:
        fasttrack_decide(
            off,
            key_actor(),
            {"board_id": BOARD_ID, "loop_id": "FT001", "action": "approve_poc_decisions"},
        )
    assert off_refused.value.code == "human_action_required"
    assert off_refused.value.details == {
        "action": "Fasttrack decision",
        "reason": "editor_decisions_off",
    }

    no_scope = key_actor(frozenset({"loops:read", "cards:read"}))
    with pytest.raises(Forbidden):
        fasttrack_decide(
            make_world(tmp_path, settings),
            no_scope,
            {"board_id": BOARD_ID, "loop_id": "FT001", "action": "approve_poc_decisions"},
        )


def test_fasttrack_decide_performs_daily_actions_with_taken_through_audit(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    actor = key_actor()

    # 1. Approve analysis (resolving Loop by key FT001) on a planning Loop
    world.state.loops[LOOP] = world.state.loops[LOOP].__replace__(
        stage="analysis_review", current_plan_id=None
    )
    an = fasttrack_decide(
        world,
        actor,
        {
            "board_id": BOARD_ID,
            "loop_id": "FT001",
            "action": "approve_analysis",
            "note": "Go",
            "revisions": shown_revisions(world, "analysis"),
        },
    )
    assert an["decided_by"] == "Ada"
    assert an["taken_through"] == {
        "credential_id": "key-1",
        "key_name": "Desktop",
        "via": "fasttrack_key",
    }
    assert world.state.loops[LOOP].analysis_approval_id is not None

    # 2. Approve RoadMap with a real plan payload so publish() activates it cleanly
    world.state.plans["plan-2"] = plan_row("plan-2", LOOP).__replace__(
        status="draft",
        revision_number=2,
        payload_json=json.dumps(
            {
                "phases": [
                    {
                        "id": "p-1",
                        "number": 1,
                        "name": "Delivery",
                        "tickets": [
                            {
                                "id": "item-human",
                                "key": "FT001-DE01-001",
                                "title": "Confirm settings",
                                "instructions": "Confirm the setting.",
                                "priority": "none",
                                "required_actor": "human",
                                "execution_mode": "normal",
                                "human_action_reason": "Requires person",
                                "human_instructions": "Click confirm.",
                            }
                        ],
                    }
                ]
            }
        ),
    )
    world.state.documents.extend(
        [
            document_row(
                "doc-rm-ai",
                LOOP,
                "roadmap_ai",
                content="RoadMap AI",
            ).__replace__(
                provenance_json=json.dumps({"plan_id": "plan-2"}),
                source_info_revision_id="doc-info",
                source_analysis_ai_revision_id="doc-an-ai",
                source_analysis_revision_id="doc-an",
            ),
            document_row("doc-rm", LOOP, "roadmap", content="RoadMap brief").__replace__(
                source_info_revision_id="doc-info",
                source_analysis_ai_revision_id="doc-an-ai",
                source_analysis_revision_id="doc-an",
                source_roadmap_ai_revision_id="doc-rm-ai",
            ),
        ]
    )
    rm = fasttrack_decide(
        world,
        actor,
        {
            "board_id": BOARD_ID,
            "loop_id": "FT001",
            "action": "approve_roadmap",
            "note": "Ship",
            "revisions": shown_revisions(world, "roadmap"),
        },
    )
    assert rm["action"] == "approve_roadmap"
    assert world.state.loops[LOOP].stage in {"ready", "in_progress"}

    # 3. Clear wait on Ticket
    cleared = fasttrack_decide(
        world,
        actor,
        {
            "board_id": BOARD_ID,
            "loop_id": LOOP,
            "action": "clear_wait",
            "card_id": "t-wait",
            "version": world.state.cards["t-wait"].version,
        },
    )
    assert cleared["action"] == "clear_wait"
    assert world.state.cards["t-wait"].waiting_for == "nothing"
    # Mark t-wait complete so Loop can close after confirming human Ticket
    world.state.cards["t-wait"] = world.state.cards["t-wait"].__replace__(completed_at=STAMP)

    # 4. Confirm human Tickets: the bulk confirms the ones the person saw, here every open one
    shown_human: dict[str, JsonValue] = {
        card.id: card.version
        for card in world.state.cards.values()
        if card.required_actor == "human" and card.completed_at is None
    }
    assert "t-human" in shown_human
    confirmed = fasttrack_decide(
        world,
        actor,
        {
            "board_id": BOARD_ID,
            "loop_id": LOOP,
            "action": "confirm_all_tickets",
            "note": "Done",
            "card_versions": shown_human,
        },
    )
    assert confirmed["action"] == "confirm_all_tickets"
    assert world.state.cards["t-human"].completed_at == STAMP
    assert result_of(confirmed)["not_named"] == []

    # 5. Close Loop with atomic open POC decision acceptance
    closed = fasttrack_decide(
        world,
        actor,
        {
            "board_id": BOARD_ID,
            "loop_id": LOOP,
            "action": "close_loop",
            "version": world.state.loops[LOOP].version,
            "accept_open_poc_decisions": True,
            "decision_ids": ["poc-1"],
            "note": "Verified in dev",
        },
    )
    assert closed["action"] == "close_loop"
    assert world.state.loops[LOOP].stage == "completed"
    assert world.state.poc_decisions[0].status == "ok"
    assert "unfinished_outside_plan" not in implementation_record(world)


def test_fasttrack_decide_single_confirm_and_single_poc_and_unknown_action(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    actor = key_actor()

    single_confirm = fasttrack_decide(
        world,
        actor,
        {
            "board_id": BOARD_ID,
            "loop_id": LOOP,
            "action": "confirm_ticket",
            "card_id": "t-human",
            "version": 1,
        },
    )
    assert single_confirm["action"] == "confirm_ticket"
    assert world.state.cards["t-human"].completed_at == STAMP

    single_poc = fasttrack_decide(
        world,
        actor,
        {
            "board_id": BOARD_ID,
            "loop_id": LOOP,
            "action": "approve_poc_decisions",
            "decision_id": "poc-1",
        },
    )
    assert single_poc["action"] == "approve_poc_decisions"
    assert world.state.poc_decisions[0].status == "ok"

    with pytest.raises(ValidationFailure):
        fasttrack_decide(
            world,
            actor,
            {"board_id": BOARD_ID, "loop_id": LOOP, "action": "reset_scope"},
        )


# --- every decision names what the person was shown (KE033) ---------------------------------


def decide(world: FasttrackWorld, action: str, **args: JsonValue) -> dict[str, object]:
    """``fasttrack_decide`` through the key for ``action`` on the Loop, with ``args``."""
    call: dict[str, JsonValue] = {"board_id": BOARD_ID, "loop_id": LOOP, "action": action}
    call.update(args)
    return dict(fasttrack_decide(world, key_actor(), call))


def planning(world: FasttrackWorld) -> None:
    """The Loop under review of its analysis, before any plan."""
    world.state.loops[LOOP] = world.state.loops[LOOP].__replace__(
        stage="analysis_review", current_plan_id=None
    )


def settled(world: FasttrackWorld) -> None:
    """Every delivery Ticket of the Loop completed, so only the POC decisions stand in a close."""
    for card_id in ("t-human", "t-wait"):
        world.state.cards[card_id] = world.state.cards[card_id].__replace__(
            completed_at=STAMP, waiting_for="nothing"
        )


def another_poc(world: FasttrackWorld, record_id: str, sequence: int) -> None:
    """A POC decision recorded after the person saw the list."""
    world.state.poc_decisions.append(
        world.state.poc_decisions[0].__replace__(
            id=record_id, sequence=sequence, key=f"FT001-POC-00{sequence}", title="Use a queue"
        )
    )


def another_human_ticket(world: FasttrackWorld, card_id: str) -> None:
    """A human-only Ticket that came after the person saw the list."""
    world.state.cards[card_id] = card_row(card_id, "list-a", LOOP).__replace__(
        kind="ticket", ticket_key="FT001-P01-009", required_actor="human"
    )


@pytest.mark.parametrize(
    ("action", "args", "argument"),
    [
        ("approve_analysis", {}, "revisions"),
        ("approve_roadmap", {}, "revisions"),
        ("approve_analysis", {"revisions": {}}, "revisions"),
        ("confirm_ticket", {"card_id": "t-human"}, "version"),
        ("clear_wait", {"card_id": "t-wait"}, "version"),
        ("confirm_all_tickets", {}, "card_versions"),
        ("confirm_all_tickets", {"card_versions": {}}, "card_versions"),
        ("confirm_all_tickets", {"card_versions": ["t-human"]}, "card_versions"),
        ("confirm_all_tickets", {"card_versions": {"t-human": "1"}}, "card_versions"),
        ("confirm_all_tickets", {"card_versions": {"t-human": 1.5}}, "card_versions"),
        ("confirm_all_tickets", {"card_versions": {"t-human": True}}, "card_versions"),
        ("confirm_all_tickets", {"card_versions": {"t-human": 0}}, "card_versions"),
        ("approve_poc_decisions", {}, "decision_ids"),
        ("close_loop", {}, "version"),
        ("close_loop", {"version": 1, "accept_open_poc_decisions": True}, "decision_ids"),
        ("close_loop", {"version": 1, "accept_unfinished": True}, "unfinished_ids"),
    ],
)
def test_a_decision_without_what_the_person_was_shown_is_refused_and_changes_nothing(
    tmp_path: Path,
    settings: Settings,
    action: str,
    args: dict[str, JsonValue],
    argument: str,
) -> None:
    world = make_world(tmp_path, settings)
    before = (dict(world.state.cards), list(world.state.poc_decisions), len(world.state.activity))
    with pytest.raises(ValidationFailure) as caught:
        decide(world, action, **args)
    assert caught.value.status_code == 422
    assert caught.value.details == {"argument": argument}
    after = (dict(world.state.cards), list(world.state.poc_decisions), len(world.state.activity))
    assert after == before
    assert world.state.approvals == []


@pytest.mark.parametrize(
    ("action", "args", "argument"),
    [
        ("approve_analysis", {"revisions": {"analysis": "x" * 65}}, "revisions"),
        ("confirm_all_tickets", {"card_versions": {"": 1}}, "card_versions"),
        ("clear_wait", {"card_id": "t-wait", "version": 1, "stop": "x" * 500}, "stop"),
        ("confirm_ticket", {"card_id": "t-human", "version": 1, "note": "x" * 5000}, "note"),
        (
            "close_loop",
            {"version": 1, "accept_open_poc_decisions": True, "decision_ids": [""]},
            "decision_ids",
        ),
    ],
    ids=["revision", "card-id", "stop", "note", "decision-id"],
)
def test_an_argument_the_payload_refuses_is_a_422_naming_the_argument(
    tmp_path: Path,
    settings: Settings,
    action: str,
    args: dict[str, JsonValue],
    argument: str,
) -> None:
    """What the schema of the service's payload refuses is the caller's mistake, named by the
    tool's own argument, never an error of the server."""
    world = make_world(tmp_path, settings)
    with pytest.raises(ValidationFailure) as caught:
        decide(world, action, **args)
    assert caught.value.details == {"argument": argument}
    assert world.state.activity == []


def test_an_approval_lands_on_the_revisions_shown_and_never_on_a_newer_one(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    planning(world)
    shown = shown_revisions(world, "analysis")
    # The analysis is rewritten after the person read it and before the call.
    world.state.documents = [
        row.__replace__(is_current=0) if row.id == "doc-an" else row
        for row in world.state.documents
    ]
    world.state.documents.append(
        document_row("doc-an-2", LOOP, "analysis", revision=2, content="Another brief")
    )
    with pytest.raises(Conflict) as stale:
        decide(world, "approve_analysis", revisions=shown)
    assert (stale.value.code, stale.value.details) == (
        "document_stale",
        {"kind": "analysis", "expected": "doc-an-2"},
    )
    assert world.state.approvals == []
    assert world.state.loops[LOOP].analysis_approval_id is None

    approved = decide(world, "approve_analysis", revisions=shown_revisions(world, "analysis"))
    (approval,) = world.state.approvals
    assert json.loads(approval.revisions_json) == {
        "info": "doc-info",
        "analysis_ai": "doc-an-ai",
        "analysis": "doc-an-2",
    }
    assert result_of(approved)["id"] == approval.id


def test_an_approval_that_leaves_out_a_kind_is_refused(tmp_path: Path, settings: Settings) -> None:
    world = make_world(tmp_path, settings)
    planning(world)
    with pytest.raises(ValidationFailure) as caught:
        decide(world, "approve_analysis", revisions={"analysis": "doc-an"})
    assert (caught.value.code, caught.value.details) == (
        "revisions_required",
        {"field": "revisions", "missing": ["info", "analysis_ai"]},
    )
    assert world.state.approvals == []


@pytest.mark.parametrize("action", ["confirm_ticket", "clear_wait"])
def test_a_ticket_changed_after_the_person_looked_is_a_version_conflict(
    tmp_path: Path, settings: Settings, action: str
) -> None:
    world = make_world(tmp_path, settings)
    card_id = "t-human" if action == "confirm_ticket" else "t-wait"
    before = world.state.cards[card_id].__replace__(version=2)
    world.state.cards[card_id] = before
    with pytest.raises(VersionConflict) as caught:
        decide(world, action, card_id=card_id, version=1)
    assert (caught.value.status_code, caught.value.code) == (409, "version_conflict")
    assert world.state.cards[card_id] == before
    assert world.state.activity == []


def test_a_loop_changed_after_the_person_looked_is_not_closed(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    settled(world)
    world.state.loops[LOOP] = world.state.loops[LOOP].__replace__(version=2)
    with pytest.raises(VersionConflict) as caught:
        decide(world, "close_loop", version=1)
    assert caught.value.code == "version_conflict"
    assert world.state.loops[LOOP].stage == "in_progress"
    assert world.state.history == {}


def test_confirm_all_tickets_confirms_only_the_named_and_reports_one_that_came_since(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    another_human_ticket(world, "t-later")
    result = result_of(decide(world, "confirm_all_tickets", card_versions={"t-human": 1}))
    assert result["confirmed_count"] == 1
    assert result["not_named"] == [
        {"id": "t-later", "ticket_key": "FT001-P01-009", "title": "Card t-later"}
    ]
    assert world.state.cards["t-human"].completed_at == STAMP
    assert world.state.cards["t-later"].completed_at is None


def test_confirm_all_tickets_naming_one_that_is_no_longer_open_refuses_the_whole_call(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    another_human_ticket(world, "t-later")
    world.state.cards["t-human"] = world.state.cards["t-human"].__replace__(completed_at=STAMP)
    with pytest.raises(Conflict) as caught:
        decide(world, "confirm_all_tickets", card_versions={"t-human": 1, "t-later": 1})
    assert caught.value.code == "tickets_changed"
    assert caught.value.details == {
        "not_open": ["t-human"],
        "open": [{"id": "t-later", "ticket_key": "FT001-P01-009", "title": "Card t-later"}],
    }
    assert world.state.cards["t-later"].completed_at is None
    assert world.state.activity == []


def test_approve_poc_decisions_answers_only_the_named_and_leaves_one_recorded_since(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    another_poc(world, "poc-2", 2)
    result = result_of(decide(world, "approve_poc_decisions", decision_ids=["poc-1"]))
    assert (result["answered_keys"], result["left_open_keys"]) == (
        ["FT001-POC-001"],
        ["FT001-POC-002"],
    )
    assert [row.status for row in world.state.poc_decisions] == ["ok", "open"]


def test_approve_poc_decisions_naming_one_answered_since_refuses_the_whole_call(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    another_poc(world, "poc-2", 2)
    world.state.poc_decisions[0] = world.state.poc_decisions[0].__replace__(status="ok")
    with pytest.raises(Conflict) as caught:
        decide(world, "approve_poc_decisions", decision_ids=["poc-1", "poc-2"])
    assert caught.value.code == "poc_decisions_changed"
    assert caught.value.details == {
        "not_open": ["poc-1"],
        "open": [{"id": "poc-2", "key": "FT001-POC-002", "title": "Use a queue"}],
    }
    assert world.state.poc_decisions[1].status == "open"


def test_a_close_that_accepts_poc_decisions_refuses_when_one_came_since(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    settled(world)
    another_poc(world, "poc-2", 2)
    with pytest.raises(Conflict) as caught:
        decide(
            world,
            "close_loop",
            version=world.state.loops[LOOP].version,
            accept_open_poc_decisions=True,
            decision_ids=["poc-1"],
        )
    assert caught.value.code == "poc_decisions_changed"
    assert caught.value.details == {
        "not_open": [],
        "open": [
            {"id": "poc-1", "key": "FT001-POC-001", "title": "Use SQLite"},
            {"id": "poc-2", "key": "FT001-POC-002", "title": "Use a queue"},
        ],
    }
    assert world.state.loops[LOOP].stage == "in_progress"
    assert [row.status for row in world.state.poc_decisions] == ["open", "open"]
    assert world.state.history == {}


def test_a_close_that_leaves_tickets_refuses_when_a_human_ticket_came_since(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    seen_open: list[JsonValue] = ["t-human", "t-wait"]
    another_human_ticket(world, "t-later")
    with pytest.raises(Conflict) as caught:
        decide(
            world,
            "close_loop",
            version=world.state.loops[LOOP].version,
            accept_unfinished=True,
            unfinished_ids=seen_open,
        )
    assert caught.value.code == "unfinished_changed"
    assert world.state.loops[LOOP].stage == "in_progress"
    assert world.state.history == {}


def test_a_bulk_confirmation_of_a_ticket_changed_since_it_was_shown_is_refused(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    another_human_ticket(world, "t-later")
    changed = world.state.cards["t-human"].__replace__(
        human_instructions="Also delete the old accounts.", version=2
    )
    world.state.cards["t-human"] = changed
    with pytest.raises(Conflict) as caught:
        decide(world, "confirm_all_tickets", card_versions={"t-human": 1})
    assert caught.value.code == "tickets_changed"
    assert caught.value.details == {
        "changed": [
            {"id": "t-human", "ticket_key": "FT001-P01-002", "title": "Card t-human", "version": 2}
        ],
        # Every open Ticket of a person's, the one that came since and was not named included.
        "open": [
            {"id": "t-human", "ticket_key": "FT001-P01-002", "title": "Card t-human"},
            {"id": "t-later", "ticket_key": "FT001-P01-009", "title": "Card t-later"},
        ],
    }
    assert world.state.cards["t-human"] == changed
    assert world.state.activity == []
    # Shown as it is now, the same Ticket is confirmed.
    decide(world, "confirm_all_tickets", card_versions={"t-human": 2})
    assert world.state.cards["t-human"].completed_at == STAMP


def test_a_close_refuses_when_a_ticket_outside_the_plan_came_since(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    settled(world)
    shown_version = world.state.loops[LOOP].version
    outside_plan(world, "u-later")
    with pytest.raises(Conflict) as caught:
        decide(world, "close_loop", version=shown_version)
    assert caught.value.code == "unfinished_changed"
    assert caught.value.details == {"open": [OUTSIDE_ENTRY]}
    assert world.state.loops[LOOP].stage == "in_progress"
    assert world.state.history == {}
    # Named among the Tickets the close leaves, it is left not done and the Loop closes.
    decide(
        world,
        "close_loop",
        version=shown_version,
        accept_unfinished=True,
        unfinished_ids=["u-later"],
    )
    assert world.state.loops[LOOP].stage == "completed"
    assert implementation_record(world)["unfinished_outside_plan"] == ["FT001-UNP-001"]
    assert world.state.cards["u-later"].completed_at is None


OUTSIDE_ENTRY: dict[str, object] = {
    "id": "u-later",
    "ticket_key": "FT001-UNP-001",
    "title": "Card u-later",
    "completed_at": None,
    "archived_at": None,
}


def outside_plan(world: FasttrackWorld, card_id: str) -> None:
    """An open Ticket outside the Loop's plan, added after the person looked."""
    world.state.cards[card_id] = card_row(card_id, "list-a", LOOP).__replace__(
        kind="manual", ticket_key="FT001-UNP-001"
    )


def test_a_close_names_open_tickets_of_the_plan_and_outside_it_and_each_check_sees_its_own(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    outside_plan(world, "u-later")
    version = world.state.loops[LOOP].version
    # Naming only the plan's own open Tickets leaves the one outside the plan unnamed.
    with pytest.raises(Conflict) as caught:
        decide(
            world,
            "close_loop",
            version=version,
            accept_unfinished=True,
            unfinished_ids=["t-human", "t-wait"],
        )
    assert caught.value.code == "unfinished_changed"
    details = caught.value.details or {}
    assert [entry.get("id") for entry in details_list(details, "open")] == [
        "t-human",
        "t-wait",
        "u-later",
    ]
    assert world.state.history == {}
    # Naming all three passes: the plan's check sees only its own two and is satisfied.
    result = result_of(
        decide(
            world,
            "close_loop",
            version=version,
            accept_unfinished=True,
            unfinished_ids=["t-human", "t-wait", "u-later"],
        )
    )
    assert world.state.loops[LOOP].stage == "completed"
    record = implementation_record(world)
    assert record["unfinished"] == ["FT001-P01-002", "FT001-P01-003"]
    assert record["unfinished_outside_plan"] == ["FT001-UNP-001"]
    assert [entry.get("id") for entry in details_list(result, "unfinished")] == [
        "t-human",
        "t-wait",
    ]


def implementation_record(world: FasttrackWorld) -> Mapping[str, object]:
    """What the implementation decision of the Loop recorded beside the approval."""
    (row,) = [row for row in world.state.approvals if row.scope == "implementation"]
    found: object = json.loads(row.revisions_json)
    assert _is_mapping(found)
    return found


def details_list(details: Mapping[str, object], name: str) -> list[Mapping[str, object]]:
    """``details[name]`` as the list of entries it is."""
    found = details.get(name)
    assert _is_list(found)
    return [entry for entry in found if _is_mapping(entry)]


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def stop_wait(world: FasttrackWorld) -> None:
    """``t-wait`` waits for a line of the Loop's stop list."""
    world.state.cards["t-wait"] = world.state.cards["t-wait"].__replace__(
        waiting_stop="Deploy to production"
    )


@pytest.mark.parametrize("given", [None, "Delete data"], ids=["without", "another"])
def test_a_wait_for_a_stop_is_not_cleared_through_the_key_without_naming_that_stop(
    tmp_path: Path, settings: Settings, given: str | None
) -> None:
    world = make_world(tmp_path, settings)
    stop_wait(world)
    args: dict[str, JsonValue] = {"card_id": "t-wait", "version": 1}
    if given is not None:
        args["stop"] = given
    with pytest.raises(Conflict) as caught:
        decide(world, "clear_wait", **args)
    assert (caught.value.status_code, caught.value.code) == (409, "stop_not_named")
    assert caught.value.details == {
        "stop": "Deploy to production",
        "ticket_id": "t-wait",
        "ticket_key": "FT001-P01-003",
    }
    card = world.state.cards["t-wait"]
    assert (card.waiting_for, card.waiting_stop, card.version) == (
        "decision",
        "Deploy to production",
        1,
    )
    assert world.state.activity == []


def test_a_wait_for_a_stop_is_cleared_through_the_key_naming_it_and_the_row_says_which(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    stop_wait(world)
    decide(world, "clear_wait", card_id="t-wait", version=1, stop="  deploy TO production ")
    card = world.state.cards["t-wait"]
    assert (card.waiting_for, card.waiting_stop) == ("nothing", None)
    (row,) = [row for row in world.state.activity if row.action == "card.wait_cleared"]
    logged = json.loads(row.changes_json or "{}")
    assert logged["stop"] == "Deploy to production"
    assert logged["taken_through"]["via"] == "fasttrack_key"


def test_tools_list_hides_fasttrack_decide_without_scope_or_setting() -> None:
    with_right = key_actor(KEY_SCOPES)
    without_right = key_actor(KEY_SCOPES - {DECIDE_SCOPE})
    names_on = [item["name"] for item in tool_list(with_right, editor_decisions=True)]
    names_off = [item["name"] for item in tool_list(with_right, editor_decisions=False)]
    names_no_right = [item["name"] for item in tool_list(without_right, editor_decisions=True)]
    assert "fasttrack_decide" in names_on
    assert "fasttrack_decide" not in names_off
    assert "fasttrack_decide" not in names_no_right
