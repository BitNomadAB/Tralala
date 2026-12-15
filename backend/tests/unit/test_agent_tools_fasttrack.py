"""``fasttrack_decide`` on the fakes: three-way gate, all seven daily actions, Strict refusal,
and ``tools/list`` visibility."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.api.mcp import tool_list
from app.core.config import Settings
from app.core.context import DECIDE_SCOPE, ActorContext
from app.core.errors import Forbidden, ValidationFailure
from app.db.generated.board import PocDecisionsRow
from app.services.agent_tools import fasttrack_decide
from app.services.auth import AuthService
from app.services.cards import CardService
from app.services.loop_documents import LoopDocumentService
from app.services.loop_history import LoopHistoryService
from app.services.loop_links import LoopWorkflowLinks
from app.services.loop_plans import LoopPlanService
from app.services.loop_qa import LoopQaService
from app.services.loops import LoopService
from app.services.poc_decisions import PocDecisionService
from app.services.ticket_work import TicketWorkService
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
    docs = LoopDocumentService(checks, store, plans, clock=lambda: NOW, new_id=ids)
    history = LoopHistoryService(
        checks, store, Files(tmp_path), Index(), clock=lambda: STAMP, new_id=ids
    )
    qa = LoopQaService(
        checks,
        store,
        history,
        LoopWorkflowLinks(),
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
        {"board_id": BOARD_ID, "loop_id": "FT001", "action": "approve_analysis", "note": "Go"},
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
        {"board_id": BOARD_ID, "loop_id": "FT001", "action": "approve_roadmap", "note": "Ship"},
    )
    assert rm["action"] == "approve_roadmap"
    assert world.state.loops[LOOP].stage in {"ready", "in_progress"}

    # 3. Clear wait on Ticket
    cleared = fasttrack_decide(
        world,
        actor,
        {"board_id": BOARD_ID, "loop_id": LOOP, "action": "clear_wait", "card_id": "t-wait"},
    )
    assert cleared["action"] == "clear_wait"
    assert world.state.cards["t-wait"].waiting_for == "nothing"
    # Mark t-wait complete so Loop can close after confirming human Ticket
    world.state.cards["t-wait"] = world.state.cards["t-wait"].__replace__(completed_at=STAMP)

    # 4. Confirm human Tickets (bulk confirms both t-human and the newly published human Ticket)
    confirmed = fasttrack_decide(
        world,
        actor,
        {"board_id": BOARD_ID, "loop_id": LOOP, "action": "confirm_all_tickets", "note": "Done"},
    )
    assert confirmed["action"] == "confirm_all_tickets"
    assert world.state.cards["t-human"].completed_at == STAMP

    # 5. Close Loop with atomic open POC decision acceptance
    closed = fasttrack_decide(
        world,
        actor,
        {
            "board_id": BOARD_ID,
            "loop_id": LOOP,
            "action": "close_loop",
            "accept_open_poc_decisions": True,
            "note": "Verified in dev",
        },
    )
    assert closed["action"] == "close_loop"
    assert world.state.loops[LOOP].stage == "completed"
    assert world.state.poc_decisions[0].status == "ok"


def test_fasttrack_decide_single_confirm_and_single_poc_and_unknown_action(
    tmp_path: Path, settings: Settings
) -> None:
    world = make_world(tmp_path, settings)
    actor = key_actor()

    single_confirm = fasttrack_decide(
        world,
        actor,
        {"board_id": BOARD_ID, "loop_id": LOOP, "action": "confirm_ticket", "card_id": "t-human"},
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


def test_tools_list_hides_fasttrack_decide_without_scope_or_setting() -> None:
    with_right = key_actor(KEY_SCOPES)
    without_right = key_actor(KEY_SCOPES - {DECIDE_SCOPE})
    names_on = [item["name"] for item in tool_list(with_right, editor_decisions=True)]
    names_off = [item["name"] for item in tool_list(with_right, editor_decisions=False)]
    names_no_right = [item["name"] for item in tool_list(without_right, editor_decisions=True)]
    assert "fasttrack_decide" in names_on
    assert "fasttrack_decide" not in names_off
    assert "fasttrack_decide" not in names_no_right
