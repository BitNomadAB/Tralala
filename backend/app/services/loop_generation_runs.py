"""A generation run's record and the steps that execute it.

The answer a run gives over the API, and the steps ``LoopGenerationService._run`` takes: ask the
model (repairing an answer that does not validate), record the step a run is on, attach the
repository snapshot, promote the result, or record why there is none. Each step takes the unit
of work, the clock and the collaborators it needs as arguments; the service's private methods
(``_generate``, ``_phase``, ``_attach_repositories``, ``_promote``, ``_finish``) hand them over.

What a run reports about itself (its failure and its two log lines) is ``loop_generation_report``,
its process tree ``loop_generation_trace``, asking the model ``loop_generation_ask`` and a run
whose model reads the repositories through tools ``loop_generation_tools``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, TypedDict

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc
from ..db.generated.board import LoopGenerationRunsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..schemas.briefs import HumanBrief, RoadmapBrief
from ..schemas.loop_documents import AnalysisPayload, PlanPayload
from ..schemas.loop_qa import QaInstructions
from .boards import board_workflow_mode
from .idempotency import request_fingerprint
from .loop_documents import LoopDocumentService
from .loop_generation_prompts import (
    MAX_OUTPUT_CHARS,
    MIN_SNAPSHOT_CHARS,
    REPOSITORY_OVERHEAD_CHARS,
    JsonObject,
    context_size,
    without_drafts,
)
from .loop_generation_report import Ended, log_finished
from .loop_generation_trace import (
    RunTrace,
    StepKind,
    note,
    parse_steps,
    snapshot_step,
    unread_summary,
)
from .loop_links import LoopWorkflowLinks
from .loops import effective_execution_policy, ensure_writable, refresh_stage, require_loop
from .repo_snapshot import FetchedRepository
from .repository_problems import error_fields, unread_notice

logger = logging.getLogger("tralala.loop_generation")


class GenerationRunEntry(TypedDict):
    """A generation run as the API answers it: the fields ``GenerationRunOut`` declares, taken one
    by one, never the whole row. The captured input, the role and who started the run stay in the
    run's own record, and the JSON columns are answered parsed under names without ``_json``."""

    id: str
    loop_id: str
    purpose: str
    status: str
    input_hash: str
    error_code: str | None
    error_message: str | None
    attempts: int
    agent_id: str | None
    agent_name: str | None
    model: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    phase: str | None
    output: JsonValue
    source_revisions: JsonValue
    usage: JsonValue
    # The run's process tree: one plain-language step per event, never a file's content.
    trace: list[JsonValue]


# What a repository entry says about how it was read, carried into the run's record and its answer.
MIRROR_FIELDS = ("provider", "fetched_at", "stale_mirror")
# What a repository read through tools says besides the snapshot's fields: how it was read, and
# how many files the workspace could not hold.
_READING_FIELDS = ("reading", "left_out")
# An analysis written without any code has no baseline revision, whatever the model wrote.
NO_REVISION = "none: the code was not read"


class RepositorySnapshots(Protocol):
    """``RepositorySnapshotService``: ``for_board`` is one entry per enabled repository on the
    board, the file content of all of them together at most ``budget_chars`` characters of context;
    ``fetch`` is the same repositories with their archives, for a model that reads them through
    tools, and ``snapshot_of`` the snapshot of repositories already fetched."""

    def for_board(
        self, board_id: str, *, budget_chars: int
    ) -> Sequence[Mapping[str, JsonValue]]: ...

    def fetch(self, board_id: str) -> Sequence[FetchedRepository]: ...

    def snapshot_of(
        self, fetched: Sequence[FetchedRepository], *, budget_chars: int
    ) -> Sequence[Mapping[str, JsonValue]]: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class Produced:
    """The model returned a validated payload: what it used and which model wrote it."""

    payload: JsonObject
    usage: dict[str, int] | None
    model: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Failed:
    """Why there is no payload: the run's error, appended ``details``, ``error_details`` (already
    passed through ``error_details()``) and whether asking again may help."""

    error_code: str
    error_message: str
    details: str | None = None
    error_details: JsonValue = None
    retryable: bool = False


@dataclass(frozen=True, slots=True)
class Cancelled:
    """The run was cancelled while the model worked: nothing is recorded over the cancellation."""


type Outcome = Produced | Failed | Cancelled
"""What the model returned: a validated payload, why there is none, or the run's cancellation."""


def stored_output(value: Mapping[str, object]) -> str:
    """A run's output as stored: whole JSON of at most ``MAX_OUTPUT_CHARS`` characters, text kept as
    written (an escaped "å" is six characters, "å" one). Output that still does not fit is
    replaced by a note, never cut, because cut JSON makes the run unreadable."""
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return json.dumps({"output_omitted": True, "chars": len(text)})


def _loads(raw: str) -> JsonValue:
    value: JsonValue = json.loads(raw or "{}")
    return value


def _public_sources(sources: JsonValue) -> JsonValue:
    """A repository entry names what the analysis was based on; the file paths stay in the run's
    own record and the contents are never part of an API response."""
    if not isinstance(sources, dict):
        return sources
    repositories = sources.get("repositories")
    if isinstance(repositories, list):
        sources["repositories"] = [
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "branch": item.get("branch"),
                "commit_sha": item.get("commit_sha"),
                **_mirror_fields(item),
                "file_count": item.get("file_count", 0),
                "truncated": bool(item.get("truncated")),
                **_budget_fields(item),
                **{name: item[name] for name in _READING_FIELDS if name in item},
                **error_fields(item),
            }
            for item in repositories
            if isinstance(item, dict)
        ]
    return sources


def _mirror_fields(entry: Mapping[str, JsonValue]) -> JsonObject:
    """How a repository was read, when the snapshot says: the provider, and for a mirror when it
    was last fetched and whether this run had to read that older fetch (``stale_mirror``)."""
    return {name: entry[name] for name in MIRROR_FIELDS if name in entry}


def _budget_fields(entry: Mapping[str, JsonValue]) -> JsonObject:
    """What a repository was allowed and what it used of the context budget, when it had one."""
    if "budget_chars" not in entry:
        return {}
    return {
        "budget_chars": entry.get("budget_chars"),
        "snapshot_chars_included": entry.get("snapshot_chars_included", 0),
        "content_omitted": bool(entry.get("content_omitted")),
    }


def serialize_run(row: LoopGenerationRunsRow) -> GenerationRunEntry:
    """A run as the API answers it: the declared fields, taken one by one."""
    return {
        "id": row.id,
        "loop_id": row.loop_id,
        "purpose": row.purpose,
        "status": row.status,
        "input_hash": row.input_hash,
        "error_code": row.error_code,
        "error_message": row.error_message,
        "attempts": row.attempts,
        "agent_id": row.agent_id,
        "agent_name": row.agent_name,
        "model": row.model,
        "created_at": row.created_at,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "phase": row.phase,
        "output": _loads(row.output_json),
        "source_revisions": _public_sources(_loads(row.source_revisions_json)),
        "usage": _loads(row.usage_json),
        "trace": parse_steps(row.trace_json),
    }


def _paths(files: JsonValue) -> list[JsonValue]:
    if not isinstance(files, list):
        return []
    return [item["path"] for item in files if isinstance(item, dict)]


def _system_actor(run_row: LoopGenerationRunsRow) -> ActorContext:
    return ActorContext(
        actor_id=run_row.agent_id or "generation",
        actor_type="agent",
        actor_name=run_row.agent_name or "Generation agent",
    )


def record_trace(
    board_id: str, *, run_id: str, trace_json: str, store: BoardUnitOfWork
) -> str | None:
    """Write the run's steps so far and answer its status; best effort, like ``record_phase``."""
    try:
        with store.writer(board_id) as repos:
            return repos.generation_runs.set_trace(run_id, trace_json)
    except Exception:  # noqa: BLE001 - progress reporting never breaks a run
        logger.warning("generation_trace_not_recorded", extra={"run_id": run_id})
        return None


def record_phase(board_id: str, *, run_id: str, phase: str, store: BoardUnitOfWork) -> None:
    """Record which step a run is on, so a watcher sees progress and a failure names its step.

    A run must never fail because its progress could not be written down, so this is best
    effort: the phase is decoration around the real work.
    """
    try:
        with store.writer(board_id) as repos:
            repos.generation_runs.set_phase(run_id, phase)
    except Exception:  # noqa: BLE001 - progress reporting never breaks a run
        logger.warning("generation_phase_not_recorded", extra={"run_id": run_id})


def attach_repositories(
    board_id: str,
    *,
    loop_id: str,
    run_id: str,
    captured: JsonObject,
    store: BoardUnitOfWork,
    read: Callable[[int], Sequence[Mapping[str, JsonValue]]],
    budget_chars: int,
    trace: RunTrace | None = None,
    reason: str = "the agent's provider does not take tools",
) -> JsonObject:
    """Read the board's repositories into the captured context and record what was seen.

    ``read`` answers the snapshot entries for a budget: ``RepositorySnapshots.for_board``, or
    ``snapshot_of`` for repositories a run already fetched.

    The documents come first; the repositories get what remains of ``budget_chars``, cut to fit.
    When that is under ``MIN_SNAPSHOT_CHARS`` the previous AI drafts go without content, but only
    if the repositories then used the room; the Info always stays. The context and the source
    revisions are written back to the run, so `input_json` holds the same snapshot the model
    received and `source_revisions_json` carries the commit, the file paths and the budget — never
    the file contents, which live only in the run's own input.
    """
    source = captured.get("context")
    context: JsonObject = dict(source) if isinstance(source, dict) else {}
    room = budget_chars - context_size(context) - REPOSITORY_OVERHEAD_CHARS
    slim = context
    if room < MIN_SNAPSHOT_CHARS:
        slim = without_drafts(context, str(captured.get("purpose")))
        room = budget_chars - context_size(slim) - REPOSITORY_OVERHEAD_CHARS
    entries = read(max(room, 0))
    used = sum(_included(entry) for entry in entries)
    if used <= budget_chars - context_size(context) - REPOSITORY_OVERHEAD_CHARS:
        slim = context  # the drafts fit beside what the repositories used
    context = slim
    repositories: list[JsonValue] = [dict(entry) for entry in entries]
    context["repositories"] = repositories or "no enabled repository is linked to this board"
    captured = {**captured, "context": context}
    described: list[JsonValue] = [
        {
            "id": entry["id"],
            "name": entry["name"],
            "branch": entry.get("branch"),
            "commit_sha": entry.get("commit_sha"),
            **_mirror_fields(entry),
            "file_count": entry.get("file_count", 0),
            "truncated": bool(entry.get("truncated")),
            **_budget_fields(entry),
            "files": _paths(entry.get("files", [])),
            **error_fields(entry),
        }
        for entry in entries
    ]
    known = captured.get("source_revisions")
    sources: JsonObject = dict(known) if isinstance(known, dict) else {}
    sources["repositories"] = described
    captured["source_revisions"] = sources
    captured["repository_reading"] = "snapshot"
    for entry in entries:
        kind: StepKind = "error" if entry.get("error") else "step"
        note(trace, "repository", snapshot_step(entry, reason), kind)
    summary = unread_summary(repositories)
    if summary is not None:
        note(trace, "repository", summary[1], summary[0])
    if not entries:
        note(trace, "repository", "No enabled repository is linked to this board; no code was read")
    write_input(
        board_id, loop_id=loop_id, run_id=run_id, captured=captured, sources=sources, store=store
    )
    return captured


def write_input(
    board_id: str,
    *,
    loop_id: str,
    run_id: str,
    captured: JsonObject,
    sources: JsonObject,
    store: BoardUnitOfWork,
) -> None:
    """Write the context as the model receives it, and its sources, back to the run.

    `context_hash` stays the fingerprint of the *documents*, because that is what the promote
    step compares to detect a changed input. The snapshot gets its own hash, which becomes the
    run's `input_hash`: two runs over different commits are then visibly different inputs.
    """
    snapshot_hash = request_fingerprint(captured["context"])
    with store.writer(board_id) as repos:
        repos.generation_runs.set_input(
            loop_id,
            run_id,
            input_json=json.dumps(captured),
            input_hash=snapshot_hash,
            source_revisions_json=json.dumps(sources),
        )


def _included(entry: Mapping[str, JsonValue]) -> int:
    value = entry.get("snapshot_chars_included")
    return value if isinstance(value, int) else 0


def with_unread_notice(payload: AnalysisPayload, captured: JsonObject) -> AnalysisPayload:
    """The analysis as it is saved: when a repository could not be read, its first open question
    says so, whatever the model wrote, and with no code read at all there is no baseline revision.
    The run's own output stays the model's answer."""
    context = captured.get("context")
    repositories = context.get("repositories") if isinstance(context, dict) else None
    notice = unread_notice(repositories)
    if notice is None:
        return payload
    questions = [notice, *(item for item in payload.open_questions if item != notice)][:50]
    read = isinstance(repositories, list) and any(
        isinstance(entry, dict) and not entry.get("error") for entry in repositories
    )
    revision = payload.repository_revision if read else NO_REVISION
    return payload.model_copy(update={"open_questions": questions, "repository_revision": revision})


def promote(
    board_id: str,
    *,
    loop_id: str,
    run_id: str,
    captured: JsonObject,
    result: Produced,
    store: BoardUnitOfWork,
    documents: LoopDocumentService,
    links: LoopWorkflowLinks,
    timestamp: Clock,
) -> Ended | None:
    """Store the result as the purpose's draft, unless the documents changed meanwhile or the run
    was cancelled; answers how the run ended (None for a run that no longer exists)."""
    with store.writer(board_id) as repos:
        row = repos.generation_runs.get(run_id)
        if row is None:
            return None
        ended = _promote_run(
            repos,
            row,
            board_id,
            loop_id=loop_id,
            captured=captured,
            result=result,
            documents=documents,
            links=links,
            timestamp=timestamp,
        )
    log_finished(row, ended, captured)
    return ended


def _promote_run(
    repos: BoardRepositories,
    row: LoopGenerationRunsRow,
    board_id: str,
    *,
    loop_id: str,
    captured: JsonObject,
    result: Produced,
    documents: LoopDocumentService,
    links: LoopWorkflowLinks,
    timestamp: Clock,
) -> Ended:
    run_id = row.id
    payload = result.payload
    if row.status == "cancelled":
        return Ended("cancelled", None, iso_utc(timestamp()))
    loop = require_loop(repos, loop_id)
    ensure_writable(loop)
    current = documents.collect_context(repos, loop)
    usage_json = json.dumps(result.usage or {})
    if request_fingerprint(current) != captured["context_hash"]:
        now = iso_utc(timestamp())
        repos.generation_runs.fail_input_changed(
            run_id,
            message=(
                "The documents changed while the model was working; the result was "
                "kept for inspection and was not promoted"
            ),
            output_json=stored_output({"stale_candidate": payload}),
            now=now,
        )
        return Ended("failed", "generation_input_changed", now, usage_json)
    provenance = {
        "generation_run_id": run_id,
        "agent_id": row.agent_id,
        "agent_name": row.agent_name,
        "model": result.model or row.model,
    }
    outputs: object
    if captured["purpose"] == "analysis":
        outputs = documents.store_generated_analysis(
            repos,
            loop,
            with_unread_notice(AnalysisPayload.model_validate(payload), captured),
            _system_actor(row),
            run_id=run_id,
            provenance=provenance,
        )
    elif captured["purpose"] in {"analysis_human", "roadmap_human"}:
        brief_model = HumanBrief if captured["purpose"] == "analysis_human" else RoadmapBrief
        outputs = documents.store_written_brief(
            repos,
            loop,
            brief_model.model_validate(payload.get("brief")),
            _system_actor(row),
            run_id=run_id,
            provenance=provenance,
        )
    elif captured["purpose"] == "roadmap":
        board_row = documents.boards.require_row(board_id)
        policy = effective_execution_policy(board_workflow_mode(board_row), loop.execution_policy)
        outputs = documents.store_generated_roadmap(
            repos,
            loop,
            PlanPayload.model_validate(payload),
            _system_actor(row),
            run_id=run_id,
            provenance=provenance,
            execution_policy=policy,
        )
    else:
        outputs = links.apply_qa_instructions(
            repos,
            loop,
            QaInstructions.model_validate(payload),
            run_id=run_id,
            provenance=provenance,
        )
    now = iso_utc(timestamp())
    repos.generation_runs.complete(
        run_id,
        output_json=stored_output({**payload, "_references": outputs}),
        usage_json=usage_json,
        model=result.model or row.model,
        now=now,
    )
    refresh_stage(repos, loop_id, now=now)
    return Ended("completed", None, now, usage_json)


def finish(
    board_id: str,
    *,
    run_id: str,
    status: str,
    error_code: str | None = None,
    error_message: str | None = None,
    details: str | None = None,
    error_details: JsonValue = None,
    retryable: bool = False,
    store: BoardUnitOfWork,
    timestamp: Clock,
) -> None:
    """End a run without a result. ``details`` is appended to the message; ``error_details``
    (already passed through ``error_details()``) becomes the run's output."""
    output: JsonObject = {} if error_details is None else {"error_details": error_details}
    try:
        with store.writer(board_id) as repos:
            row = repos.generation_runs.get(run_id)
            now = iso_utc(timestamp())
            repos.generation_runs.finish(
                run_id,
                status=status,
                error_code=error_code,
                error_message=(
                    (error_message or "")
                    + (f" ({details})" if details else "")
                    + ("" if retryable else " (not retryable)")
                ).strip()
                or None,
                output_json=json.dumps(output),
                now=now,
            )
    except Exception:  # never mask the original failure
        logger.exception("generation_failure_not_recorded", extra={"run_id": run_id})
        return
    if row is not None:
        log_finished(row, Ended(status, error_code, now), _loads(row.input_json))
