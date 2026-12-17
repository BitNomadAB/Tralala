"""The calls the Loop workflow makes across its own services.

Accepting implementation starts a QA instruction run, and a finished QA run applies its instructions
to the QA Task, so QA and generation reference each other. A new technical analysis or RoadMap has a
board agent write its brief for people, which is a generation run, and generation writes through the
document service, so documents and generation reference each other too. Keeping those calls in one
object, instead of assigning attributes after construction, means the cycles are visible in one
place: the services are built with this object, the composition root binds every call once they
all exist (the one documented two-phase build), and a call read before that raises
``ServiceUnavailable`` rather than being skipped.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from ..core.context import ActorContext
from ..core.errors import ServiceUnavailable
from ..db.generated.board import LoopsRow
from ..repositories.board import BoardRepositories
from ..schemas.loop_generation import GenerationRequest
from ..schemas.loop_qa import QaInstructions
from .loop_documents_views import HumanViewStart


class StartGeneration(Protocol):
    """``LoopGenerationService.start``, as accepting implementation asks for QA instructions."""

    def __call__(
        self,
        actor: ActorContext,
        board_id: str,
        /,
        *,
        loop_id: str,
        request: GenerationRequest,
    ) -> object: ...


class ApplyQaInstructions(Protocol):
    """``LoopQaService.apply_instructions``, as a finished QA run hands over its instructions."""

    def __call__(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        instructions: QaInstructions,
        /,
        *,
        run_id: str,
        provenance: Mapping[str, object],
    ) -> object: ...


class StartHumanView(Protocol):
    """``LoopGenerationService.start_human_view``, as a new technical revision asks for its brief
    for people (actor, board, Loop, and the scope: ``analysis`` or ``roadmap``)."""

    def __call__(
        self, actor: ActorContext, board_id: str, /, *, loop_id: str, kind: str
    ) -> HumanViewStart: ...


NOT_BOUND = "The Loop workflow is not initialised"


class LoopWorkflowLinks:
    def __init__(self) -> None:
        self._start_generation: StartGeneration | None = None
        self._apply_qa_instructions: ApplyQaInstructions | None = None
        self._start_human_view: StartHumanView | None = None

    def bind(
        self,
        *,
        start_generation: StartGeneration,
        apply_qa_instructions: ApplyQaInstructions,
        start_human_view: StartHumanView,
    ) -> None:
        self._start_generation = start_generation
        self._apply_qa_instructions = apply_qa_instructions
        self._start_human_view = start_human_view

    @property
    def start_generation(self) -> StartGeneration:
        if self._start_generation is None:
            raise ServiceUnavailable(NOT_BOUND)
        return self._start_generation

    @property
    def apply_qa_instructions(self) -> ApplyQaInstructions:
        if self._apply_qa_instructions is None:
            raise ServiceUnavailable(NOT_BOUND)
        return self._apply_qa_instructions

    def start_human_view(
        self, actor: ActorContext, board_id: str, *, loop_id: str, kind: str
    ) -> HumanViewStart:
        """Start the run in which a board agent writes the brief for people
        (``LoopGenerationService.start_human_view``); the document service is given this method."""
        if self._start_human_view is None:
            raise ServiceUnavailable(NOT_BOUND)
        return self._start_human_view(actor, board_id, loop_id=loop_id, kind=kind)
