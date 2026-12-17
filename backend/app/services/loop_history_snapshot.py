"""A completed Loop as its history records it: the envelope, its search text and asset manifest.

The snapshot is read through the archive repositories inside the unit of work that completes the
Loop, so it holds what the Loop held at that moment. Generation provenance proves which agent and
instructions produced a document without handing over the prompt.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeGuard

from ..db.generated.board import (
    ActivityLogRow,
    AttachmentsRow,
    CardsRow,
    CommentsRow,
    LabelsRow,
    LoopApprovalsRow,
    LoopDependenciesRow,
    LoopDocumentsRow,
    LoopGenerationRunsRow,
    LoopNotesRow,
    LoopPhasesRow,
    LoopPlanItemsRow,
    LoopPlansRow,
    LoopQaCyclesRow,
    LoopQaResultsRow,
    LoopsRow,
)
from ..repositories.board import BoardRepositories
from ..repositories.loop_history import ChecklistLine
from .activity import entry_changes
from .loops_stage import without_plan

HISTORY_SCHEMA_VERSION = 1
MAX_SEARCH_TEXT = 200_000

Envelope = dict[str, object]
"""A history snapshot as JSON."""


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def _prompt_digest(role_snapshot_json: str | None) -> str | None:
    try:
        snapshot: object = json.loads(role_snapshot_json or "{}")
    except ValueError:
        return None
    prompt = snapshot.get("system_prompt") if is_object(snapshot) else None
    if not isinstance(prompt, str) or not prompt:
        return None
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def generation_provenance(runs: Sequence[LoopGenerationRunsRow]) -> list[dict[str, object]]:
    """Prove which agent and instructions produced a document without handing over the prompt."""
    return [
        {
            "run_id": run.id,
            "purpose": run.purpose,
            "status": run.status,
            "agent_id": run.agent_id,
            "agent_name": run.agent_name,
            "model": run.model,
            "system_prompt_sha256": _prompt_digest(run.role_snapshot_json),
            "usage": json.loads(run.usage_json or "{}"),
            "created_at": run.created_at,
            "finished_at": run.finished_at,
            "error_code": run.error_code,
        }
        for run in runs
    ]


def canonical(payload: object) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class _Archived:
    """What the Loop held when it was completed, as the archive repositories read it."""

    documents: list[LoopDocumentsRow]
    approvals: list[LoopApprovalsRow]
    plans: list[LoopPlansRow]
    phases: list[LoopPhasesRow]
    items: list[LoopPlanItemsRow]
    dependencies: list[LoopDependenciesRow]
    cards: list[CardsRow]
    comments: list[CommentsRow]
    checklists: list[ChecklistLine]
    qa_cycles: list[LoopQaCyclesRow]
    qa_results: list[LoopQaResultsRow]
    runs: list[LoopGenerationRunsRow]
    activity: list[ActivityLogRow]
    attachments: list[AttachmentsRow]
    notes: list[LoopNotesRow]
    labels: dict[str, list[LabelsRow]]


def _read_archive(repos: BoardRepositories, loop_id: str) -> _Archived:
    archive = repos.archive
    documents = archive.documents(loop_id)
    approvals = archive.approvals(loop_id)
    plans = archive.plans(loop_id)
    phases = archive.phases(loop_id)
    items = archive.plan_items(loop_id)
    dependencies = archive.dependencies(loop_id)
    cards = archive.tickets(loop_id)
    comments = archive.comments(loop_id)
    checklists = archive.checklist_lines(loop_id)
    qa_cycles = archive.qa_cycles(loop_id)
    qa_results = archive.qa_results(loop_id)
    runs = archive.generation_runs(loop_id)
    activity = archive.activity(loop_id)
    attachments = archive.attachments(loop_id)
    notes = repos.notes.for_loop(loop_id)
    labels = repos.cards.labels([card.id for card in cards]) if cards else {}
    return _Archived(
        documents=documents,
        approvals=approvals,
        plans=plans,
        phases=phases,
        items=items,
        dependencies=dependencies,
        cards=cards,
        comments=comments,
        checklists=checklists,
        qa_cycles=qa_cycles,
        qa_results=qa_results,
        runs=runs,
        activity=activity,
        attachments=attachments,
        notes=notes,
        labels=labels,
    )


def _document_entries(documents: list[LoopDocumentsRow]) -> list[dict[str, object]]:
    return [
        {
            "kind": record.kind,
            "revision_id": record.id,
            "revision_number": record.revision_number,
            "content": record.content,
            "payload": json.loads(record.payload_json) if record.payload_json else None,
            "content_hash": record.content_hash,
            "is_approved": bool(record.is_approved),
            "author_name": record.author_name,
            "author_actor_type": record.author_actor_type,
            "created_at": record.created_at,
        }
        for record in documents
    ]


def _decisions(approvals: list[LoopApprovalsRow]) -> list[dict[str, object]]:
    return [
        {
            "id": approval.id,
            "scope": approval.scope,
            "decision": approval.decision,
            "reviewer_actor_id": approval.reviewer_actor_id,
            "reviewer_name": approval.reviewer_name,
            "feedback": approval.feedback,
            "revisions": json.loads(approval.revisions_json or "{}"),
            "source_hashes": json.loads(approval.source_hashes_json or "{}"),
            "created_at": approval.created_at,
        }
        for approval in approvals
    ]


def _qa_cycles(qa_cycles: list[LoopQaCyclesRow]) -> list[dict[str, object]]:
    return [
        {
            "id": cycle.id,
            "cycle_number": cycle.cycle_number,
            "status": cycle.status,
            "instruction_revision": cycle.instruction_revision,
            "ai_instructions": json.loads(cycle.ai_instructions_json or "{}"),
            "human_instructions": json.loads(cycle.human_instructions_json or "{}"),
            "attestation": json.loads(cycle.attestation_json or "{}"),
            "decided_at": cycle.decided_at,
            "decided_by_actor_id": cycle.decided_by_actor_id,
            "decision_note": cycle.decision_note,
        }
        for cycle in qa_cycles
    ]


def _manifest(attachments: list[AttachmentsRow]) -> list[dict[str, object]]:
    return [
        {
            "filename": attachment.original_filename,
            "media_type": attachment.content_type,
            "content_hash": attachment.sha256,
            "size_bytes": attachment.size_bytes,
            "attachment_id": attachment.id,
        }
        for attachment in attachments
    ]


def _loop_entry(loop: LoopsRow, completed_at: str, qa_status: str | None) -> dict[str, object]:
    loop_entry: dict[str, object] = {
        "id": loop.id,
        "key": loop.key,
        "name": loop.name,
        "goal": loop.goal,
        "stage": loop.stage,
        "sequence": loop.sequence,
        "created_at": loop.created_at,
        "completed_at": completed_at,
        "created_by_actor_id": loop.created_by_actor_id,
        "created_by_name": loop.created_by_name,
    }
    if without_plan(loop):
        # Written only for such a Loop, so the envelope of a planned one keeps its bytes.
        loop_entry["without_plan"] = True
    if qa_status == "fasttrack_verified":
        # Written only for Fasttrack-verified closes, keeping formal planned snapshots unchanged.
        loop_entry["qa_status"] = "fasttrack_verified"
        loop_entry["fasttrack_verified"] = True
    return loop_entry


def _plan(archived: _Archived) -> dict[str, object]:
    return {
        "revisions": [
            {
                "plan_id": plan.id,
                "revision_number": plan.revision_number,
                "status": plan.status,
                "approval_id": plan.approval_id,
                "payload": json.loads(plan.payload_json),
                "content_hash": plan.content_hash,
                "created_at": plan.created_at,
                "activated_at": plan.activated_at,
            }
            for plan in archived.plans
        ],
        "phases": [
            {
                "id": phase.id,
                "number": phase.number,
                "name": phase.name,
                "objective": phase.objective,
                "entry_conditions": json.loads(phase.entry_conditions_json or "[]"),
                "exit_conditions": json.loads(phase.exit_conditions_json or "[]"),
                "is_qa_phase": bool(phase.is_qa_phase),
            }
            for phase in archived.phases
        ],
        "tickets": [
            {
                "id": item.id,
                "key": item.key,
                "title": item.title,
                "phase_number": item.phase_number,
                "objective": item.objective,
                "instructions": item.instructions,
                "required_actor": item.required_actor,
                "execution_mode": item.execution_mode,
                "acceptance_criteria": json.loads(item.acceptance_criteria_json or "[]"),
                "expected_evidence": json.loads(item.expected_evidence_json or "[]"),
                "human_action_reason": item.human_action_reason,
                "human_instructions": item.human_instructions,
            }
            for item in archived.items
        ],
        "dependencies": [
            {
                "source_type": edge.source_type,
                "source_id": edge.source_id,
                "target_type": edge.target_type,
                "target_id": edge.target_id,
            }
            for edge in archived.dependencies
        ],
    }


def _delivery(archived: _Archived) -> dict[str, object]:
    return {
        "tickets": [
            {
                "id": card.id,
                "key": card.ticket_key,
                "title": card.title,
                "kind": card.kind,
                "list_id": card.list_id,
                "completed_at": card.completed_at,
                "disposition": "completed"
                if card.completed_at
                else ("archived" if card.archived_at else "not_done"),
                "human_confirmed_at": card.human_confirmed_at,
                "human_confirmed_by_actor_id": card.human_confirmed_by_actor_id,
                "assignee_name": card.assignee_name,
                "labels": [label.name for label in archived.labels.get(card.id, [])],
            }
            for card in archived.cards
        ],
        "comments": [
            {
                "card_id": comment.card_id,
                "actor_id": comment.actor_id,
                "content": comment.content,
                "created_at": comment.created_at,
            }
            for comment in archived.comments
        ],
        "checklists": [dict(line) for line in archived.checklists],
    }


def _qa_results(qa_results: list[LoopQaResultsRow]) -> list[dict[str, object]]:
    return [
        {
            "scenario_id": result.scenario_id,
            "status": result.status,
            "reason": result.reason,
            "evidence": result.evidence,
            "actor_id": result.actor_id,
            "actor_type": result.actor_type,
            "actor_name": result.actor_name,
            "tested_baseline": result.tested_baseline,
            "instruction_revision": result.instruction_revision,
            "source": "reported" if result.actor_type == "agent" else "human_attestation",
            "created_at": result.created_at,
        }
        for result in qa_results
    ]


def _notes(notes: list[LoopNotesRow]) -> list[dict[str, object]]:
    return [
        {
            "id": note.id,
            "author_actor_id": note.author_actor_id,
            "author_actor_type": note.author_actor_type,
            "author_name": note.author_name,
            "content": note.content,
            "created_at": note.created_at,
        }
        for note in notes
    ]


def _activity(activity: list[ActivityLogRow]) -> list[dict[str, object]]:
    return [
        {
            "actor_id": entry.actor_id,
            "actor_type": entry.actor_type,
            "action": entry.action,
            "timestamp": entry.timestamp,
            # As every reader is answered it, so a snapshot keeps no provider's words.
            "changes": entry_changes(entry.action, entry.changes_json or "{}"),
        }
        for entry in activity
    ]


def _search_text(loop: LoopsRow, archived: _Archived) -> str:
    """The text the search reads: the same text the snapshot holds."""
    parts: list[str | None] = [loop.name, loop.goal, loop.key]
    for record in archived.documents:
        parts.append(record.content)
        if record.payload_json:
            payload: object = json.loads(record.payload_json)
            if payload:
                parts.append(canonical(payload))
    for approval in archived.approvals:
        parts.append(approval.feedback)
        parts.append(canonical(json.loads(approval.revisions_json or "{}")))
    for item in archived.items:
        parts.extend(
            [item.key, item.title, item.objective, item.instructions, item.human_instructions]
        )
    parts.extend(card.title for card in archived.cards)
    parts.extend(comment.content for comment in archived.comments)
    parts.extend(note.content for note in archived.notes)
    parts.extend(
        canonical(json.loads(cycle.ai_instructions_json or "{}")) for cycle in archived.qa_cycles
    )
    for result in archived.qa_results:
        parts.append(result.evidence)
        parts.append(result.reason)
    return "\n".join(part for part in parts if part)[:MAX_SEARCH_TEXT]


def snapshot(
    repos: BoardRepositories,
    loop: LoopsRow,
    *,
    board_id: str | None,
    completed_at: str,
    qa_status: str | None = None,
) -> tuple[Envelope, str, list[dict[str, object]]]:
    """A completed Loop as its history records it, the text its search reads, and the asset
    manifest inside it (finalization marks which files it embedded).

    A Ticket the Loop was completed without, neither completed nor archived, is ``not_done``,
    with a plan or without one; a snapshot written before a planned Loop's said ``open`` keeps
    it, since a snapshot is never rewritten. A Loop without a plan (``without_plan``) is marked
    so: ``loop.without_plan`` is ``true`` and ``loop.stage`` is the stage it was closed in. A
    Fasttrack-verified Loop carries ``loop.qa_status = "fasttrack_verified"`` and
    ``loop.fasttrack_verified = true``. For a standard planned Loop neither key is written."""
    archived = _read_archive(repos, loop.id)
    document_entries = _document_entries(archived.documents)
    decisions = _decisions(archived.approvals)
    cycles = _qa_cycles(archived.qa_cycles)
    manifest = _manifest(archived.attachments)
    loop_entry = _loop_entry(loop, completed_at, qa_status)
    envelope: Envelope = {
        "history_schema_version": HISTORY_SCHEMA_VERSION,
        "source_kind": "native",
        "conformance": "native",
        "board_id": board_id,
        "loop": loop_entry,
        "documents": document_entries,
        "plan": _plan(archived),
        "delivery": _delivery(archived),
        "human_decisions": decisions,
        "qa": {"cycles": cycles, "results": _qa_results(archived.qa_results)},
        "notes": _notes(archived.notes),
        "generation_provenance": generation_provenance(archived.runs),
        "activity": _activity(archived.activity),
        "assets": {"manifest": manifest},
    }
    return envelope, _search_text(loop, archived), manifest


__all__ = [
    "HISTORY_SCHEMA_VERSION",
    "MAX_SEARCH_TEXT",
    "Envelope",
    "canonical",
    "generation_provenance",
    "is_object",
    "snapshot",
]
