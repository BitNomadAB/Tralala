"""Answers built field by field: a serializer names every field it answers, so a column a later
migration adds to a row stays out of the answer until someone declares it, and the route's model
(a ``DeclaredOutModel``) declares every field the serializer gives.

Each test widens a row with a column the answer must not carry (a subclass of the generated row,
as a migration would add it) and checks the answer's keys against the declared ``TypedDict``."""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.db.generated.board import LoopGenerationRunsRow
from app.schemas.common import DeclaredOutModel
from app.schemas.loops import GenerationRunOut
from app.services.loop_generation_runs import GenerationRunEntry, serialize_run

SECRET = "an internal column nobody declared"


@dataclass(frozen=True, slots=True, kw_only=True)
class _WiderRun(LoopGenerationRunsRow):
    internal_note: str = SECRET


def _run() -> _WiderRun:
    return _WiderRun(
        id="run-1",
        loop_id="loop-1",
        purpose="analysis",
        status="completed",
        input_json=json.dumps({"context": {"info": "secret input"}}),
        input_hash="hash-1",
        source_revisions_json=json.dumps({"info": "rev-1", "repositories": []}),
        output_json=json.dumps({"summary": "done"}),
        error_code=None,
        error_message=None,
        attempts=1,
        agent_id="agent-1",
        agent_name="Analyst",
        model="model-1",
        role_snapshot_json=json.dumps({"system_prompt": "private role"}),
        usage_json=json.dumps({"total_tokens": 12}),
        created_by_actor_id="actor-1",
        created_by_actor_type="human",
        created_at="2026-12-16T10:00:00Z",
        started_at="2026-12-16T10:00:01Z",
        finished_at="2026-12-16T10:00:02Z",
        phase="generating",
        trace_json=json.dumps([{"stage": "writing", "kind": "step", "text": "Wrote", "at": "x"}]),
    )


def test_a_generation_run_answers_exactly_its_declared_fields() -> None:
    answer = serialize_run(_run())

    assert set(answer) == set(GenerationRunEntry.__required_keys__)
    assert "internal_note" not in answer
    assert SECRET not in json.dumps(answer)


def test_a_generation_run_keeps_every_field_it_answered_before() -> None:
    answer = serialize_run(_run())

    assert set(answer) == {
        "id",
        "loop_id",
        "purpose",
        "status",
        "input_hash",
        "error_code",
        "error_message",
        "attempts",
        "agent_id",
        "agent_name",
        "model",
        "created_at",
        "started_at",
        "finished_at",
        "phase",
        "output",
        "source_revisions",
        "usage",
        "trace",
    }
    assert answer["output"] == {"summary": "done"}
    assert answer["usage"] == {"total_tokens": 12}
    assert answer["trace"] == [{"stage": "writing", "kind": "step", "text": "Wrote", "at": "x"}]


def test_the_generation_run_model_declares_every_answered_field() -> None:
    assert issubclass(GenerationRunOut, DeclaredOutModel)
    assert set(GenerationRunOut.model_fields) == set(GenerationRunEntry.__required_keys__)
    answered = GenerationRunOut.model_validate({**serialize_run(_run()), "internal_note": SECRET})
    assert "internal_note" not in answered.model_dump()
