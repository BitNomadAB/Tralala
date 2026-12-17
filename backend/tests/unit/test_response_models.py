"""Every model a route answers through declares what it answers (SE038).

A response model on ``OutModel`` (``extra="allow"``) lets every field the service puts in its answer
through, so a column a migration adds to a row reaches every reader without a decision. A model on
``DeclaredOutModel`` drops what it does not declare. This guard reads the ``response_model`` of
every route on every router under ``app/api``, follows its fields (nested models, lists, unions and
the envelope's ``data``) and fails on a model that derives from ``OutModel`` but not from
``DeclaredOutModel``.

``UNDECLARED`` lists the models that still do, with the reason; the list only shrinks. When a model
moves to ``DeclaredOutModel`` (or no route answers through it any more) the guard says so, and its
entry goes.

A route that answers an open object (``Envelope[OpenObject]``) declares no model at all, so the
OpenAPI document describes nothing of its answer. ``OPEN_ROUTES`` lists the routes that still do,
with the reason; it only shrinks, and a new route answers a declared model from its first line.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import get_args

from fastapi import APIRouter
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute
from pydantic import BaseModel

from app.api import mcp
from app.api.v1 import (
    agents,
    attachments,
    auth,
    board_reference,
    boards,
    card_notes,
    cards,
    checklists,
    comments,
    discussions,
    history,
    labels,
    lists,
    log,
    loop_acceptance,
    loop_documents,
    loop_generation,
    loop_notes,
    loop_status,
    loops,
    poc_decisions,
    repositories,
    search,
    templates,
    users,
    work_instructions,
)
from app.schemas.common import DeclaredOutModel, OutModel
from app.schemas.envelope import Envelope, OpenObject

BACKEND_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = BACKEND_ROOT / "app" / "api"

ROUTE_MODULES: tuple[ModuleType, ...] = (
    mcp,
    agents,
    attachments,
    auth,
    board_reference,
    boards,
    card_notes,
    cards,
    checklists,
    comments,
    discussions,
    history,
    labels,
    lists,
    log,
    loop_acceptance,
    loop_documents,
    loop_generation,
    loop_notes,
    loop_status,
    loops,
    poc_decisions,
    repositories,
    search,
    templates,
    users,
    work_instructions,
)

# Why each model is still on ``OutModel``: its answer has not yet been checked field by field
# against what its readers use. Each entry goes when its model moves to ``DeclaredOutModel``.
_AGENTS = "agents and role templates: answered from their rows, not yet declared"
_AUTH = "accounts, sign-in and keys: answered from their rows, not yet declared"
_BOARDS = "board routes: answered from the board's row and its registry entry, not yet declared"
_CARDS = "card routes: a Ticket and what it carries, answered from its row, not yet declared"
_LOOPS = "Loop routes: a Loop, its documents, plan and readiness, not yet declared"
_POC = "POC decisions and the stop list: answered from their rows, not yet declared"
_OTHER = "answered from its rows or an open mapping, not yet declared"
_EVENTS = (
    "a Ticket's event as the streams send it (events.Event), an open mapping: typed with the "
    "discussion events, not declared yet"
)
UNDECLARED: dict[str, str] = {
    "agents.AgentCompletionResult": _AGENTS,
    "agents.AgentDirectoryEntry": _AGENTS,
    "agents.AgentOut": _AGENTS,
    "agents.AgentTestResult": _AGENTS,
    "agents.RoleTemplateOut": _AGENTS,
    "attachments.AttachmentOut": _CARDS,
    "auth.ActorOut": _AUTH,
    "auth.CredentialCreated": _AUTH,
    "auth.CredentialOut": _AUTH,
    "auth.InviteCreated": _AUTH,
    "auth.LoginResponse": _AUTH,
    "auth.PreferencesOut": _AUTH,
    "auth.ScopeChangeOut": _AUTH,
    "auth.UserOut": _AUTH,
    "board_reference.ReferenceMaterialOut": _BOARDS,
    "board_reference.ReferenceRevisionOut": _BOARDS,
    "board_reference.ReferenceWrittenOut": _BOARDS,
    "board_reference.WaitingProposalOut": _BOARDS,
    "board_reference.WaitingProposalsOut": _BOARDS,
    "card_notes.CardNoteOut": _CARDS,
    "find.BoardHitOut": _OTHER,
    "find.DirectHitOut": _OTHER,
    "find.DiscussionHitOut": _OTHER,
    "find.FindOut": _OTHER,
    "find.TicketHitOut": _OTHER,
    "lists.ListOut": _CARDS,
    "log.LogFactsOut": _OTHER,
    "log.LogPageOut": _OTHER,
    "log.LogRowOut": _OTHER,
    "log.LogSettingsOut": _OTHER,
    "log.LogTraceFrameOut": _OTHER,
    "loop_documents.ApprovalOut": _LOOPS,
    "loop_plans.BulkHumanBlockedItem": _LOOPS,
    "loop_plans.BulkHumanConfirmationItem": _LOOPS,
    "loop_plans.BulkHumanConfirmationOut": _LOOPS,
    "loop_documents.DocumentListOut": _LOOPS,
    "loop_documents.DocumentOut": _LOOPS,
    "loop_generation.LoopAgentPreferencesOut": _LOOPS,
    "loops.LoopContextOut": _LOOPS,
    "loops.LoopOut": _LOOPS,
    "loop_notes.NoteOut": _LOOPS,
    "loop_notes.NotePageOut": _LOOPS,
    "loop_plans.OpenDeliveryTicketOut": _LOOPS,
    "loop_plans.PhaseOut": _LOOPS,
    "loop_plans.PlanItemOut": _LOOPS,
    "loop_plans.PlanOut": _LOOPS,
    "loop_plans.ReadinessOut": _LOOPS,
    "loop_documents.ScopeResetOut": _LOOPS,
    "loop_plans.UnplannedTicketOut": _LOOPS,
    "poc_decisions.PocActorOut": _POC,
    "poc_decisions.PocDecisionBulkAnswerOut": _POC,
    "poc_decisions.PocDecisionListOut": _POC,
    "poc_decisions.PocDecisionOut": _POC,
    "poc_decisions.PocDecisionRecordedOut": _POC,
    "poc_decisions.PocTakenThroughOut": _POC,
    "poc_decisions.PocTicketRefOut": _POC,
    "poc_decisions.StopListOut": _POC,
    "repositories.RepositoryBoardOut": _OTHER,
    "repositories.RepositoryCheckOut": _OTHER,
    "repositories.RepositoryOut": _OTHER,
    "subresources.ActivityOut": _BOARDS,
    "subresources.CardEventListOut": _EVENTS,
    "subresources.CardEventOut": _EVENTS,
    "templates.TemplateListOut": _OTHER,
    "templates.TemplateOut": _OTHER,
    "work_instructions.SavedWorkInstructionDeleted": _LOOPS,
    "work_instructions.SavedWorkInstructionOut": _LOOPS,
    "work_instructions.WorkInstructionOut": _LOOPS,
}
# The routes that still answer an open object (``Envelope[OpenObject]``): the OpenAPI document
# describes nothing of what they answer, so the web's types have nothing to be checked against.
# ``METHOD /path`` with the reason; the list only shrinks.
_DONE = "what the action did (deleted, revoked, signed out), not yet declared"
_RUNS = "a discussion run's entry: SE038-UNP-013 types the run entries"
_THREADS = "a discussion's entry: SE038-UNP-012 types the discussion entries"
_LOOP_ACTIONS = "a Loop decision's outcome or a page of revisions, not yet declared"
OPEN_ROUTES: dict[str, str] = {
    "DELETE /agents/{agent_id}": _DONE,
    "DELETE /boards/{board_id}/attachments/{attachment_id}": _DONE,
    "DELETE /boards/{board_id}/checklist-items/{item_id}": _DONE,
    "DELETE /boards/{board_id}/checklists/{checklist_id}": _DONE,
    "DELETE /boards/{board_id}/comments/{comment_id}": _DONE,
    "DELETE /boards/{board_id}/discussions/{discussion_id}": _THREADS,
    "DELETE /boards/{board_id}/labels/{label_id}": _DONE,
    "DELETE /boards/{board_id}/loops/{loop_id}/cards/{card_id}/notes/{note_id}": _DONE,
    "DELETE /boards/{board_id}/loops/{loop_id}/lists/{list_id}": _DONE,
    "DELETE /repositories/{repository_id}": _DONE,
    "DELETE /role-templates/{role_id}": _DONE,
    "DELETE /templates/{template_id}": _DONE,
    "GET /boards/{board_id}/loops/{loop_id}/documents/{kind}/revisions": _LOOP_ACTIONS,
    "POST /auth/logout": _DONE,
    "POST /auth/password": _DONE,
    "POST /boards/{board_id}/discussions/{discussion_id}/runs": _RUNS,
    "POST /boards/{board_id}/discussions/{discussion_id}/runs/{run_id}/pause": _RUNS,
    "POST /boards/{board_id}/discussions/{discussion_id}/runs/{run_id}/resume": _RUNS,
    "POST /boards/{board_id}/discussions/{discussion_id}/runs/{run_id}/stop": _RUNS,
    "POST /boards/{board_id}/discussions/{discussion_id}/start": _THREADS,
    "POST /boards/{board_id}/loops/{loop_id}/cards/{card_id}/confirm": _LOOP_ACTIONS,
    "POST /boards/{board_id}/loops/{loop_id}/completion": _LOOP_ACTIONS,
    "POST /boards/{board_id}/loops/{loop_id}/qa/decision": _LOOP_ACTIONS,
    "POST /credentials/{credential_id}/revoke": _DONE,
    "POST /users/{user_id}/password": _DONE,
}
# The answers SE038 declared: never back on the list.
DECLARED_IN_SE038 = (
    "loop_generation.GenerationRunOut",
    "loop_qa.QaCycleOut",
    "loop_qa.QaResultOut",
    "loop_history.HistorySummary",
    "loop_history.HistoryDetail",
    "loop_history.HistoryArtifactOut",
    "subresources.CommentMentionOut",
    "loops.LoopSummariesOut",
    "loops.LoopSummaryOut",
    "loops.LoopTicketCountsOut",
    "loops.UnreportedTicketOut",
    "poc_decisions.PocCountsOut",
    "boards.BoardOut",
    "boards.RepositoryPathsOut",
    "boards.BoardDeletedOut",
    "boards.BoardActorsOut",
    "boards.BoardPersonOut",
    "boards.AskableAgentOut",
    "boards.BoardValidationOut",
    "boards.BoardMigrationOut",
    "boards.BackupOut",
    "boards.BackupCreatedOut",
    "boards.ArchivedFilesOut",
    "boards.FileVerificationOut",
    "boards.BackupRestoredOut",
    "boards.RestoredFilesOut",
    "cards.CardOut",
    "cards.BoardTicketOut",
    "cards.BulkCreateResult",
    "cards.BulkFailureOut",
    "cards.TicketFaceOut",
    "cards.TicketReturnedOut",
    "cards.BlockerOut",
    "cards.ConfirmationOut",
    "cards.SearchHitOut",
    "subresources.LabelOut",
    "subresources.ChecklistOut",
    "subresources.ChecklistItemOut",
    "subresources.CommentOut",
)


def model_name(model: type[BaseModel]) -> str:
    """``loops.LoopOut`` for ``app.schemas.loops.LoopOut``; another module keeps its full name."""
    return f"{model.__module__.removeprefix('app.schemas.')}.{model.__qualname__}"


def _collect(annotation: object, seen: set[type[BaseModel]]) -> None:
    """Every model ``annotation`` reaches: itself, its fields' models, and the arguments of a
    list, a dict, a union or ``Annotated``."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation in seen:
            return
        seen.add(annotation)
        for field in annotation.model_fields.values():
            _collect(field.annotation, seen)
        return
    for argument in get_args(annotation):
        _collect(argument, seen)


def _routes(routers: list[APIRouter]) -> list[APIRoute]:
    return [route for router in routers for route in router.routes if isinstance(route, APIRoute)]


def undeclared_models(routers: list[APIRouter]) -> dict[str, list[str]]:
    """Each model a route answers through that derives from ``OutModel`` but not from
    ``DeclaredOutModel``, with the routes (``GET /path``) that reach it."""
    found: dict[str, list[str]] = {}
    for route in _routes(routers):
        seen: set[type[BaseModel]] = set()
        _collect(route.response_model, seen)
        for model in seen:
            if issubclass(model, OutModel) and not issubclass(model, DeclaredOutModel):
                where = f"{','.join(sorted(route.methods or ()))} {route.path}"
                found.setdefault(model_name(model), []).append(where)
    return found


def answered_models(routers: list[APIRouter]) -> set[str]:
    seen: set[type[BaseModel]] = set()
    for route in _routes(routers):
        _collect(route.response_model, seen)
    return {model_name(model) for model in seen}


def module_routers(modules: tuple[ModuleType, ...]) -> list[APIRouter]:
    return [
        value
        for module in modules
        for value in vars(module).values()
        if isinstance(value, APIRouter)
    ]


def _app_routers() -> list[APIRouter]:
    return module_routers(ROUTE_MODULES)


def test_every_route_answers_through_declared_models() -> None:
    found = undeclared_models(_app_routers())
    new = {name: routes for name, routes in found.items() if name not in UNDECLARED}
    assert not new, (
        "These response models derive from OutModel, which answers every field the service "
        f"gives: move them to DeclaredOutModel and declare each field a reader uses: {new}"
    )


def test_the_undeclared_list_only_shrinks() -> None:
    found = undeclared_models(_app_routers())
    gone = sorted(set(UNDECLARED) - set(found))
    assert not gone, f"No route answers these through OutModel any more: remove them: {gone}"


def test_the_answers_declared_in_se038_stay_declared() -> None:
    answered = answered_models(_app_routers())
    assert set(DECLARED_IN_SE038) <= answered
    assert not set(DECLARED_IN_SE038) & set(UNDECLARED)
    assert not set(DECLARED_IN_SE038) & set(undeclared_models(_app_routers()))


def _opens(annotation: object) -> bool:
    """Whether ``annotation`` is the open object, or a list, dict, union or ``Annotated`` of one;
    a model's own fields are the other guard's."""
    if annotation is OpenObject:
        return True
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return False
    return any(_opens(argument) for argument in get_args(annotation))


def _answered(model: object) -> object:
    """What a route answers: its envelope's ``data``, or the whole model without an envelope."""
    answered: object = model
    if isinstance(model, type) and issubclass(model, BaseModel):
        data = model.model_fields.get("data")
        answered = None if data is None else data.annotation
    return answered


def open_routes(routers: list[APIRouter]) -> list[str]:
    """``METHOD /path`` of every route that answers an open object: its envelope's ``data``, or
    its whole answer when it has no envelope."""
    found: list[str] = []
    for route in _routes(routers):
        if _opens(_answered(route.response_model)):
            found.extend(f"{method} {route.path}" for method in sorted(route.methods or ()))
    return found


def test_no_new_route_answers_an_open_object() -> None:
    new = sorted(set(open_routes(_app_routers())) - set(OPEN_ROUTES))
    assert not new, (
        "These routes answer Envelope[OpenObject], which describes nothing of the answer: give "
        f"each a DeclaredOutModel of the fields its service answers: {new}"
    )


def test_the_open_routes_list_only_shrinks() -> None:
    gone = sorted(set(OPEN_ROUTES) - set(open_routes(_app_routers())))
    assert not gone, f"These routes answer a declared model now: remove them: {gone}"


def test_the_loop_summaries_are_described_in_the_openapi_document() -> None:
    """The route answers a declared model, and the OpenAPI document names its fields, so the
    web's ``LoopSummaries`` type has something to be checked against."""
    path = "/boards/{board_id}/loop-summaries"
    assert f"GET {path}" not in open_routes(_app_routers())
    document = get_openapi(title="Tralala", version="test", routes=loop_status.router.routes)
    schemas = document["components"]["schemas"]
    assert set(schemas["LoopSummariesOut"]["properties"]) == {
        "board_id",
        "workflow_mode",
        "default_execution_policy",
        "loops",
        "count",
        "unreported",
        "next_step",
    }
    assert "decision_link" in schemas["LoopSummaryOut"]["properties"]
    assert "by_column" in schemas["LoopTicketCountsOut"]["properties"]


def test_the_open_route_guard_flags_an_open_object_and_accepts_a_model() -> None:
    router = APIRouter()

    @router.get("/open", response_model=Envelope[OpenObject])
    def open_answer() -> dict[str, object]:
        return {}

    @router.get("/open-list", response_model=Envelope[list[OpenObject]])
    def open_list() -> dict[str, object]:
        return {}

    @router.get("/bare", response_model=OpenObject)
    def bare_answer() -> dict[str, object]:
        return {}

    @router.get("/closed", response_model=Envelope[_Closed])
    def closed_answer() -> dict[str, object]:
        return {}

    assert open_routes([router]) == ["GET /open", "GET /open-list", "GET /bare"]


def test_every_router_module_is_read() -> None:
    """A new module with a router is read by the guard, or the guard says it is missing."""
    with_router = {
        ".".join(path.relative_to(BACKEND_ROOT).with_suffix("").parts)
        for path in API_ROOT.rglob("*.py")
        if "__pycache__" not in path.parts and "APIRouter(" in path.read_text(encoding="utf-8")
    }
    assert with_router == {module.__name__ for module in ROUTE_MODULES}


class _Open(OutModel):
    name: str


class _OpenInside(DeclaredOutModel):
    inner: list[_Open]


class _Closed(DeclaredOutModel):
    name: str


def _fixture_router() -> APIRouter:
    router = APIRouter()

    @router.get("/open", response_model=Envelope[_Open])
    def open_answer() -> dict[str, object]:
        return {}

    @router.get("/nested", response_model=Envelope[list[_OpenInside]])
    def nested_answer() -> dict[str, object]:
        return {}

    @router.get("/closed", response_model=Envelope[_Closed | None])
    def closed_answer() -> dict[str, object]:
        return {}

    return router


def test_the_guard_flags_an_open_model_also_inside_a_declared_one() -> None:
    found = undeclared_models([_fixture_router()])
    prefix = f"{__name__}."
    assert found == {f"{prefix}_Open": ["GET /open", "GET /nested"]}


def test_the_guard_accepts_declared_models() -> None:
    router = APIRouter()

    @router.get("/closed", response_model=Envelope[list[_Closed]])
    def closed_answer() -> dict[str, object]:
        return {}

    assert undeclared_models([router]) == {}
