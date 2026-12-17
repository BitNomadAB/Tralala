"""The calls the Loop workflow makes across its services, recorded instead of done.

A test world that builds the document or the QA service without the generation service binds
these into its ``LoopWorkflowLinks`` (``bound_links``), as the composition root binds the real
services, so no world leaves a call unbound and nothing is skipped because it is.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from app.core.context import ActorContext
from app.db.generated.board import LoopsRow
from app.repositories.board import BoardRepositories
from app.schemas.loop_generation import GenerationRequest
from app.schemas.loop_qa import QaInstructions
from app.services.loop_documents_views import HumanViewStart
from app.services.loop_links import LoopWorkflowLinks

# A call: the actor's id, the board, the Loop and the purpose or the scope.
type Call = tuple[str, str, str, str]
# Why a recorded brief started no run.
RECORDED = "recorded"


@dataclass(slots=True)
class WorkflowCalls:
    """The generation runs asked for, the QA instructions handed over (by Loop) and the briefs
    for people asked for. No run starts for a brief, so it is answered as skipped, the way the
    generation service answers when no board agent can write it; the rendered view stays."""

    generations: list[Call] = field(default_factory=list[Call])
    applied: list[str] = field(default_factory=list[str])
    briefs: list[Call] = field(default_factory=list[Call])

    def start_generation(
        self, actor: ActorContext, board_id: str, /, *, loop_id: str, request: GenerationRequest
    ) -> object:
        self.generations.append((actor.actor_id, board_id, loop_id, request.purpose))
        return None

    def apply_qa_instructions(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        instructions: QaInstructions,
        /,
        *,
        run_id: str,
        provenance: Mapping[str, object],
    ) -> object:
        del repos, instructions, run_id, provenance
        self.applied.append(loop.id)
        return None

    def start_human_view(
        self, actor: ActorContext, board_id: str, /, *, loop_id: str, kind: str
    ) -> HumanViewStart:
        self.briefs.append((actor.actor_id, board_id, loop_id, kind))
        return {"status": "skipped", "run_id": None, "reason": RECORDED}


def bound_links(calls: WorkflowCalls) -> LoopWorkflowLinks:
    """A ``LoopWorkflowLinks`` with every call bound to ``calls``."""
    links = LoopWorkflowLinks()
    links.bind(
        start_generation=calls.start_generation,
        apply_qa_instructions=calls.apply_qa_instructions,
        start_human_view=calls.start_human_view,
    )
    return links
