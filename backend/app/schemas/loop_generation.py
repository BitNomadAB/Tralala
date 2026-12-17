"""Schemas for a Loop's generation runs: what a run is asked, the agent per purpose and a run's
answer.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from .common import DeclaredOutModel, Id, LongText, OutModel, StrictModel


class GenerationRequest(StrictModel):
    # analysis_human and roadmap_human: a board agent writes the brief a person reads
    # (schemas/briefs.py) from the current technical analysis or RoadMap; the brief is checked for
    # coverage and plain text before it is stored.
    purpose: Literal["analysis", "analysis_human", "roadmap", "roadmap_human", "qa"]
    agent_id: Id | None = None
    instructions: LongText = ""


class LoopAgentPreferencesUpdate(StrictModel):
    """Agent per generation purpose for one Loop.

    Omitted fields keep their stored value; an explicit ``null`` clears that purpose.
    """

    analysis_agent_id: Id | None = None
    roadmap_agent_id: Id | None = None
    qa_agent_id: Id | None = None


class LoopAgentPreferencesOut(OutModel):
    loop_id: str
    analysis_agent_id: str | None = None
    roadmap_agent_id: str | None = None
    qa_agent_id: str | None = None


class GenerationRunOut(DeclaredOutModel):
    """A generation run: the fields ``serialize_run`` gives (``GenerationRunEntry``), no other."""

    id: str
    loop_id: str
    purpose: str
    status: str
    input_hash: str = ""
    error_code: str | None = None
    error_message: str | None = None
    attempts: int = 0
    agent_id: str | None = None
    agent_name: str | None = None
    model: str | None = None
    output: dict[str, object] = Field(default_factory=dict)
    source_revisions: dict[str, object] = Field(default_factory=dict)
    usage: dict[str, object] = Field(default_factory=dict)
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    # The step the run is on while it works, and its process tree.
    phase: str | None = None
    trace: list[JsonValue] = Field(default_factory=list[JsonValue])
