"""Every model a route answers through declares what it answers (SE038).

A response model on ``OutModel`` (``extra="allow"``) lets every field the service puts in its answer
through, so a column a migration adds to a row reaches every reader without a decision. A model on
``DeclaredOutModel`` drops what it does not declare. This guard reads the ``response_model`` of
every route on every router under ``app/api``, follows its fields (nested models, lists, unions and
the envelope's ``data``) and fails on a model that derives from ``OutModel`` but not from
``DeclaredOutModel``.

``UNDECLARED`` lists the models that still do, with the reason; the list only shrinks. When a model
moves to ``DeclaredOutModel`` (or no route answers through it any more) the guard says so, and its
entry goes. A route that answers an open object (``Envelope[OpenObject]``) declares no model at
all; that is a separate question and not this guard's.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import get_args

from fastapi import APIRouter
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
    discussions,
    history,
    labels,
    lists,
    log,
    loop_notes,
    loops,
    poc_decisions,
    repositories,
    search,
    templates,
    users,
    work_instructions,
)
from app.schemas.common import DeclaredOutModel, OutModel
from app.schemas.envelope import Envelope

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
    discussions,
    history,
    labels,
    lists,
    log,
    loop_notes,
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
    "boards.BoardOut": _BOARDS,
    "boards.RepositoryPathsOut": _BOARDS,
    "card_notes.CardNoteOut": _CARDS,
    "cards.BoardTicketOut": _CARDS,
    "cards.BulkCreateResult": _CARDS,
    "cards.CardOut": _CARDS,
    "cards.TicketFaceOut": _CARDS,
    "cards.TicketReturnedOut": _CARDS,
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
    "loops.ApprovalOut": _LOOPS,
    "loops.BulkHumanBlockedItem": _LOOPS,
    "loops.BulkHumanConfirmationItem": _LOOPS,
    "loops.BulkHumanConfirmationOut": _LOOPS,
    "loops.DocumentListOut": _LOOPS,
    "loops.DocumentOut": _LOOPS,
    "loops.LoopAgentPreferencesOut": _LOOPS,
    "loops.LoopContextOut": _LOOPS,
    "loops.LoopOut": _LOOPS,
    "loops.NoteOut": _LOOPS,
    "loops.NotePageOut": _LOOPS,
    "loops.OpenDeliveryTicketOut": _LOOPS,
    "loops.PhaseOut": _LOOPS,
    "loops.PlanItemOut": _LOOPS,
    "loops.PlanOut": _LOOPS,
    "loops.ReadinessOut": _LOOPS,
    "loops.ScopeResetOut": _LOOPS,
    "loops.UnplannedTicketOut": _LOOPS,
    "poc_decisions.PocActorOut": _POC,
    "poc_decisions.PocCountsOut": _POC,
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
    "subresources.CardEventListOut": _CARDS,
    "subresources.CardEventOut": _CARDS,
    "subresources.ChecklistItemOut": _CARDS,
    "subresources.ChecklistOut": _CARDS,
    "subresources.CommentOut": _CARDS,
    "subresources.LabelOut": _CARDS,
    "templates.TemplateListOut": _OTHER,
    "templates.TemplateOut": _OTHER,
    "work_instructions.SavedWorkInstructionDeleted": _LOOPS,
    "work_instructions.SavedWorkInstructionOut": _LOOPS,
    "work_instructions.WorkInstructionOut": _LOOPS,
}
# The answers SE038 declared: never back on the list.
DECLARED_IN_SE038 = (
    "loops.GenerationRunOut",
    "loops.QaCycleOut",
    "loops.QaResultOut",
    "loops.HistorySummary",
    "loops.HistoryDetail",
    "loops.HistoryArtifactOut",
    "subresources.CommentMentionOut",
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
