"""What a generation run is started with: the input it captures and its queued row."""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..core.context import ActorContext
from ..db.generated.board import LoopGenerationRunsRow
from ..db.generated.registry import AgentsRow, BoardsRow
from ..repositories.board import BoardRepositories
from ..schemas.loop_generation import GenerationRequest
from .board_reference import current_material
from .idempotency import request_fingerprint
from .loop_documents_views import LoopContext
from .loop_generation_agents import RolePrompt
from .loop_generation_prompts import (
    MAX_FACE_EXAMPLES,
    REFERENCE_PURPOSES,
    JsonObject,
    face_examples,
)
from .loops_stage import DocumentSlots


@dataclass(frozen=True, slots=True)
class RunStart:
    """Who starts a run for which purpose in which Loop, on which board and with which agent."""

    run_id: str
    loop_id: str
    actor: ActorContext
    request: GenerationRequest
    board: BoardsRow
    workflow_mode: str
    agent: AgentsRow


@dataclass(frozen=True, slots=True)
class CapturedInput:
    """The input a run keeps, the fingerprint of its context and the revisions it was built on."""

    values: dict[str, object]
    context_hash: str
    source_revisions: JsonObject


def capture_input(
    repos: BoardRepositories, start: RunStart, documents: DocumentSlots, context: LoopContext
) -> CapturedInput:
    request, agent, board_row = start.request, start.agent, start.board
    context_hash = request_fingerprint(context)
    source_revisions: JsonObject = {
        kind: (slot.current.id if slot.current else None) for kind, slot in documents.items()
    }
    captured: dict[str, object] = {
        "purpose": request.purpose,
        "instructions": request.instructions,
        "board_name": board_row.name,
        "workflow_mode": start.workflow_mode,
        "context": context,
        "context_hash": context_hash,
        "source_revisions": source_revisions,
        "agent": {"id": agent.id, "name": agent.name, "model": agent.model},
    }
    if request.purpose in REFERENCE_PURPOSES:
        # The board's own description and guidance, as they stand now; the run keeps them,
        # so a later edit or approval never rewrites what this run was given.
        captured["board_description"] = board_row.description
        captured["reference_material"] = current_material(repos)
    if request.purpose == "roadmap":
        # What the owner approved last steers the style; the run keeps what it was shown.
        approved = repos.plan_items.approved_faces(MAX_FACE_EXAMPLES)
        captured["face_examples"] = face_examples(approved)
    return CapturedInput(captured, context_hash, source_revisions)


def role_snapshot_json(start: RunStart, role: RolePrompt, prompt: str, build: str) -> str:
    agent = start.agent
    return json.dumps(
        {
            "system_prompt": prompt,
            "role_source": role["role_source"],
            "role_template_id": role["role_template_id"],
            "role_template_name": role["role_template_name"],
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
            "purpose": start.request.purpose,
            # The sampling the agent was set to when the run was queued, as the call
            # sends it: None where nobody chose one, so nothing is sent and the
            # provider's own default applies, which the run cannot know.
            "temperature": agent.temperature,
            "max_output_tokens": agent.max_output_tokens or None,
            # The build that composed the system prompt above.
            "build": build,
        }
    )


def queued_run_row(
    start: RunStart, captured: CapturedInput, role_snapshot: str, created_at: str
) -> LoopGenerationRunsRow:
    agent, actor = start.agent, start.actor
    return LoopGenerationRunsRow(
        id=start.run_id,
        loop_id=start.loop_id,
        purpose=start.request.purpose,
        status="queued",
        input_json=json.dumps(captured.values),
        input_hash=captured.context_hash,
        source_revisions_json=json.dumps(captured.source_revisions),
        output_json="{}",
        error_code=None,
        error_message=None,
        attempts=0,
        agent_id=agent.id,
        agent_name=agent.name,
        model=agent.model,
        role_snapshot_json=role_snapshot,
        usage_json="{}",
        created_by_actor_id=actor.actor_id,
        created_by_actor_type=actor.actor_type,
        created_at=created_at,
        started_at=None,
        finished_at=None,
        phase=None,
        trace_json="[]",
    )
