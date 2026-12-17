"""Answers built field by field: a serializer names every field it answers, so a column a later
migration adds to a row stays out of the answer until someone declares it, and the route's model
(a ``DeclaredOutModel``) declares every field the serializer gives.

Each test widens a row with a column the answer must not carry (a subclass of the generated row,
as a migration would add it) and checks the answer's keys against the declared ``TypedDict``."""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.db.generated.board import (
    CommentMentionJobsRow,
    LoopGenerationRunsRow,
    LoopHistoryRow,
    LoopQaCyclesRow,
    LoopQaResultsRow,
)
from app.repositories.loop_history import ArtifactSummary
from app.schemas.common import DeclaredOutModel
from app.schemas.loop_generation import GenerationRunOut
from app.schemas.loop_history import HistoryArtifactOut, HistoryDetail, HistorySummary
from app.schemas.loop_qa import QaCycleOut, QaResultOut
from app.schemas.subresources import CommentMentionOut
from app.services.loop_generation_runs import GenerationRunEntry, serialize_run
from app.services.loop_history import (
    HistoryDetailEntry,
    HistorySummaryEntry,
    detail_entry,
    summary_entry,
)
from app.services.loop_qa_cycles import QaCycleEntry, QaResultEntry, serialize_cycle
from app.services.mentions_views import MentionJobEntry, serialize_job
from tests.unit.fakes.board import BOARD_ID, BoardState, FakeBoardUnitOfWork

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


@dataclass(frozen=True, slots=True, kw_only=True)
class _WiderCycle(LoopQaCyclesRow):
    internal_note: str = SECRET


@dataclass(frozen=True, slots=True, kw_only=True)
class _WiderResult(LoopQaResultsRow):
    internal_note: str = SECRET


def _cycle() -> _WiderCycle:
    return _WiderCycle(
        id="cycle-1",
        loop_id="loop-1",
        cycle_number=1,
        status="decided",
        card_id="card-1",
        ai_instructions_json=json.dumps({"markdown": "AI steps"}),
        human_instructions_json=json.dumps({"markdown": "Human steps"}),
        instruction_revision=2,
        delivery_baseline="[]",
        generation_run_id="run-1",
        attestation_json=json.dumps({"checked": True}),
        created_at="2026-12-16T10:00:00Z",
        updated_at="2026-12-16T10:00:01Z",
        decided_at="2026-12-16T10:00:02Z",
        decided_by_actor_id="actor-1",
        decision_note="Fine",
    )


def _result() -> _WiderResult:
    return _WiderResult(
        id="result-1",
        cycle_id="cycle-1",
        scenario_id="S1",
        status="passed",
        reason="",
        evidence="It works",
        actor_id="actor-2",
        actor_type="agent",
        actor_name="Tester",
        tested_baseline="abc",
        instruction_revision=2,
        disposition_approved_by_actor_id=None,
        disposition_note="",
        created_at="2026-12-16T10:00:01Z",
    )


def _cycle_answer() -> QaCycleEntry:
    state = BoardState(qa_cycles={"cycle-1": _cycle()}, qa_results=[_result()])
    with FakeBoardUnitOfWork(state).reader(BOARD_ID) as repos:
        return serialize_cycle(repos, _cycle())


def test_a_qa_cycle_answers_exactly_its_declared_fields() -> None:
    answer = _cycle_answer()

    assert set(answer) == set(QaCycleEntry.__required_keys__)
    assert "internal_note" not in answer
    assert SECRET not in json.dumps(answer)


def test_a_qa_result_answers_exactly_its_declared_fields() -> None:
    [result] = _cycle_answer()["results"]

    assert set(result) == set(QaResultEntry.__required_keys__)
    assert "internal_note" not in result


def test_a_qa_cycle_keeps_every_field_it_answered_before() -> None:
    answer = _cycle_answer()

    assert set(answer) == {
        "id",
        "loop_id",
        "cycle_number",
        "status",
        "card_id",
        "instruction_revision",
        "delivery_baseline",
        "generation_run_id",
        "created_at",
        "updated_at",
        "decided_at",
        "decided_by_actor_id",
        "decision_note",
        "ai_instructions",
        "human_instructions",
        "attestation",
        "results",
    }
    assert answer["ai_instructions"] == {"markdown": "AI steps"}
    assert answer["attestation"] == {"checked": True}
    assert set(answer["results"][0]) == {
        "id",
        "cycle_id",
        "scenario_id",
        "status",
        "reason",
        "evidence",
        "actor_id",
        "actor_type",
        "actor_name",
        "tested_baseline",
        "instruction_revision",
        "disposition_approved_by_actor_id",
        "disposition_note",
        "created_at",
    }


def test_the_qa_models_declare_every_answered_field() -> None:
    assert issubclass(QaCycleOut, DeclaredOutModel)
    assert issubclass(QaResultOut, DeclaredOutModel)
    assert set(QaCycleOut.model_fields) == set(QaCycleEntry.__required_keys__)
    assert set(QaResultOut.model_fields) == set(QaResultEntry.__required_keys__)


@dataclass(frozen=True, slots=True, kw_only=True)
class _WiderHistory(LoopHistoryRow):
    internal_note: str = SECRET


HISTORY_FIELDS_BEFORE = {
    "id",
    "history_schema_version",
    "source_kind",
    "conformance",
    "board_id",
    "loop_id",
    "loop_key",
    "loop_name",
    "qa_status",
    "content_hash",
    "completed_at",
    "imported_at",
    "imported_by_actor_id",
    "source_project",
    "source_reference",
    "source_format",
    "source_version",
    "created_at",
    "warnings",
    "label",
    "without_plan",
}


def _history() -> _WiderHistory:
    return _WiderHistory(
        id="history-1",
        history_schema_version=1,
        source_kind="native",
        conformance="native",
        board_id=BOARD_ID,
        loop_id="loop-1",
        loop_key="SE038",
        loop_name="Declared answers",
        qa_status="accepted",
        envelope_json=json.dumps({"loop": {"without_plan": True}}),
        search_text="every word of the Loop",
        content_hash="hash-1",
        completed_at="2026-12-16T10:00:00Z",
        imported_at=None,
        imported_by_actor_id=None,
        source_project=None,
        source_reference=None,
        source_format=None,
        source_version=None,
        validation_warnings_json=json.dumps(["checked"]),
        created_at="2026-12-16T10:00:00Z",
    )


ARTIFACT: ArtifactSummary = {
    "id": "artifact-1",
    "filename": "evidence.txt",
    "media_type": "text/plain",
    "content_hash": "hash-2",
    "size_bytes": 4,
    "inclusion": "included",
}


def test_a_history_summary_answers_exactly_its_declared_fields() -> None:
    answer = summary_entry(_history())

    assert set(answer) == set(HistorySummaryEntry.__required_keys__)
    assert SECRET not in json.dumps(answer)
    assert "search_text" not in answer
    assert "envelope" not in answer


def test_a_history_detail_answers_exactly_its_declared_fields() -> None:
    answer = detail_entry(_history(), [ARTIFACT])

    assert set(answer) == set(HistoryDetailEntry.__required_keys__)
    assert SECRET not in json.dumps(answer)


def test_a_history_record_keeps_every_field_it_answered_before() -> None:
    summary = summary_entry(_history())
    detail = detail_entry(_history(), [ARTIFACT])

    assert set(summary) == HISTORY_FIELDS_BEFORE
    assert set(detail) == HISTORY_FIELDS_BEFORE | {"envelope", "artifacts"}
    assert summary["warnings"] == ["checked"]
    assert summary["without_plan"] is True
    assert detail["envelope"] == {"loop": {"without_plan": True}}
    assert detail["artifacts"] == [ARTIFACT]


def test_the_history_models_declare_every_answered_field() -> None:
    assert issubclass(HistorySummary, DeclaredOutModel)
    assert issubclass(HistoryDetail, DeclaredOutModel)
    assert issubclass(HistoryArtifactOut, DeclaredOutModel)
    assert set(HistorySummary.model_fields) == set(HistorySummaryEntry.__required_keys__)
    assert set(HistoryDetail.model_fields) == set(HistoryDetailEntry.__required_keys__)
    assert set(HistoryArtifactOut.model_fields) == set(ArtifactSummary.__required_keys__)


@dataclass(frozen=True, slots=True, kw_only=True)
class _WiderMentionJob(CommentMentionJobsRow):
    internal_note: str = SECRET


PRIVATE_ROLE = "the agent's private prompt override"


def _mention_job() -> _WiderMentionJob:
    return _WiderMentionJob(
        id="job-1",
        card_id="card-1",
        comment_id="comment-1",
        agent_id="agent-1",
        agent_name="Alpha",
        status="failed",
        attempts=1,
        error="error_status",
        response_comment_id=None,
        role_snapshot_json=json.dumps(
            {
                "system_prompt": PRIVATE_ROLE,
                "role_template_id": "role-1",
                "role_template_name": "Reviewer",
                "role_source": "template",
                "system_prompt_sha256": "sha-1",
            }
        ),
        tokens_used=7,
        requested_by_actor_id="actor-1",
        requested_by_type="human",
        requested_by_name="Ada",
        created_at="2026-12-16T10:00:00Z",
        started_at="2026-12-16T10:00:01Z",
        finished_at="2026-12-16T10:00:02Z",
        model=None,
    )


def test_a_mention_job_answers_exactly_its_declared_fields() -> None:
    answer = serialize_job(_mention_job())

    assert set(answer) == set(MentionJobEntry.__required_keys__)
    assert SECRET not in json.dumps(answer)


def test_a_mention_job_never_answers_its_role_snapshot() -> None:
    answer = serialize_job(_mention_job())

    assert "role_snapshot_json" not in answer
    assert PRIVATE_ROLE not in json.dumps(answer)


def test_a_mention_job_keeps_every_field_it_answered_before() -> None:
    answer = serialize_job(_mention_job())

    assert set(answer) == {
        "id",
        "card_id",
        "comment_id",
        "agent_id",
        "agent_name",
        "status",
        "attempts",
        "error",
        "error_reason",
        "response_comment_id",
        "tokens_used",
        "model",
        "role_template_id",
        "role_template_name",
        "role_source",
        "system_prompt_sha256",
        "requested_by_actor_id",
        "requested_by_type",
        "requested_by_name",
        "created_at",
        "started_at",
        "finished_at",
        "can_retry",
    }
    assert (answer["role_template_name"], answer["system_prompt_sha256"]) == ("Reviewer", "sha-1")
    assert answer["can_retry"] is True


def test_the_mention_job_model_declares_every_answered_field() -> None:
    assert issubclass(CommentMentionOut, DeclaredOutModel)
    assert set(CommentMentionOut.model_fields) == set(MentionJobEntry.__required_keys__)
