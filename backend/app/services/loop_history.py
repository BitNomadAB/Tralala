"""Immutable Board-local Loop history and the future legacy-import envelope.

Completing a Loop stores a self-contained, hashed snapshot in the owning Board database. Nothing
here writes Markdown into the project repository, and nothing converts imported legacy material
into active Loops.

The snapshot a completed Loop is stored as is built by ``loop_history_snapshot``; this module keeps
the service, which seals it with its evidence, reads and searches it, and stores a legacy import.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol, TypedDict

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import Conflict, NotFound
from ..core.identifiers import new_uuid
from ..db.generated.board import (
    IdempotencyRecordsRow,
    LoopHistoryArtifactsRow,
    LoopHistoryRow,
)
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.board_files import AttachmentFiles
from ..repositories.loop_history import ArtifactSummary, HistoryQuery, ImportedHistory
from ..repositories.search import FullTextIndex
from ..schemas.loop_history import LegacyImportRequest
from .activity import activity_entry
from .attachments import attachment_path
from .decision_requests import with_asked_through
from .loop_history_snapshot import (
    HISTORY_SCHEMA_VERSION,
    MAX_SEARCH_TEXT,
    Envelope,
    canonical,
    generation_provenance,
    is_object,
    snapshot,
)
from .loops_stage import without_plan
from .search_query import fts_query

MAX_ARTIFACT_BYTES = 2 * 1024 * 1024
MAX_ARTIFACT_TOTAL = 20 * 1024 * 1024
LEGACY_LABEL = "Imported legacy reference - may not follow the current standard"

HistoryEntry = dict[str, object]
"""A stored snapshot as finalizing answers it (``HistoryRecordEntry``), as an open object the
acceptance and the QA decision add their own fields to."""


class HistorySummaryEntry(TypedDict):
    """A stored snapshot as the history list answers it: the fields ``HistorySummary`` declares,
    taken one by one. The snapshot itself and its search text stay in the record."""

    id: str
    history_schema_version: int
    source_kind: str
    conformance: str
    board_id: str
    loop_id: str | None
    loop_key: str | None
    loop_name: str
    qa_status: str
    content_hash: str
    completed_at: str | None
    imported_at: str | None
    imported_by_actor_id: str | None
    source_project: str | None
    source_reference: str | None
    source_format: str | None
    source_version: str | None
    created_at: str
    warnings: JsonValue
    label: str
    without_plan: bool


class HistoryRecordEntry(HistorySummaryEntry):
    """A stored snapshot with the snapshot itself (``envelope``), as finalizing answers it."""

    envelope: JsonValue


class HistoryDetailEntry(HistoryRecordEntry):
    """A stored snapshot as its detail answers it: the record and its evidence files."""

    artifacts: list[ArtifactSummary]


class BoardChecks(Protocol):
    def require_row(self, board_id: str) -> object: ...

    def ensure_active(self, board_id: str) -> object: ...


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _closed_without_plan(envelope: object) -> bool:
    """Whether the snapshot says its Loop was closed without a plan (``loop.without_plan``); an
    imported record and one written before the key existed say nothing, which is ``False``."""
    loop = envelope.get("loop") if is_object(envelope) else None
    return is_object(loop) and loop.get("without_plan") is True


def _warnings(record: LoopHistoryRow) -> JsonValue:
    value: JsonValue = json.loads(record.validation_warnings_json or "[]")
    return value


def _envelope(record: LoopHistoryRow) -> JsonValue:
    value: JsonValue = json.loads(record.envelope_json or "{}")
    return value


def summary_entry(record: LoopHistoryRow) -> HistorySummaryEntry:
    """A stored snapshot as the history list answers it: the declared fields, taken one by one."""
    return {
        "id": record.id,
        "history_schema_version": record.history_schema_version,
        "source_kind": record.source_kind,
        "conformance": record.conformance,
        "board_id": record.board_id,
        "loop_id": record.loop_id,
        "loop_key": record.loop_key,
        "loop_name": record.loop_name,
        "qa_status": record.qa_status,
        "content_hash": record.content_hash,
        "completed_at": record.completed_at,
        "imported_at": record.imported_at,
        "imported_by_actor_id": record.imported_by_actor_id,
        "source_project": record.source_project,
        "source_reference": record.source_reference,
        "source_format": record.source_format,
        "source_version": record.source_version,
        "created_at": record.created_at,
        "warnings": _warnings(record),
        "label": LEGACY_LABEL if record.source_kind == "imported_legacy" else "",
        "without_plan": _closed_without_plan(_envelope(record)),
    }


def record_entry(record: LoopHistoryRow) -> HistoryRecordEntry:
    """A stored snapshot with the snapshot itself, as finalizing answers it."""
    return {**summary_entry(record), "envelope": _envelope(record)}


def detail_entry(record: LoopHistoryRow, artifacts: list[ArtifactSummary]) -> HistoryDetailEntry:
    """A stored snapshot as its detail answers it: the record and its evidence files."""
    return {**record_entry(record), "artifacts": artifacts}


def _finalized(record: LoopHistoryRow) -> HistoryEntry:
    """The record as finalizing answers it, which the QA decision extends with what it adds."""
    return dict(record_entry(record))


@dataclass(frozen=True, slots=True)
class _LegacyImport:
    """A legacy import about to be stored: where, under which id and when, its canonical
    envelope, the text its search reads and the warnings it carries."""

    board_id: str
    history_id: str
    now: str
    blob: str
    search_text: str
    warnings: list[str]


def _legacy_warnings(payload: LegacyImportRequest) -> list[str]:
    warnings: list[str] = []
    if not payload.documents:
        warnings.append("No document content was supplied")
    if payload.reported_qa_status:
        warnings.append(
            "Reported QA status is source information, not a verified Tralala QA result"
        )
    return warnings


def _legacy_envelope(
    actor: ActorContext,
    board_id: str,
    payload: LegacyImportRequest,
    now: str,
    warnings: list[str],
) -> Envelope:
    return {
        "history_schema_version": HISTORY_SCHEMA_VERSION,
        "source_kind": "imported_legacy",
        "conformance": "legacy_unvalidated",
        "board_id": board_id,
        "loop": {
            "id": None,
            "key": None,
            "name": payload.loop_name,
            "stage": "imported",
            "completed_at": None,
        },
        "imported_at": now,
        "imported_by": actor.actor_id,
        "source_project": payload.source_project,
        "source_reference": payload.source_reference,
        "source_format": payload.source_format,
        "source_version": payload.source_version,
        "reported_metadata": payload.reported_metadata,
        "reported_qa_status": payload.reported_qa_status,
        "documents": [
            {"kind": kind, "content": content, "revision_number": None}
            for kind, content in payload.documents.items()
        ],
        "raw_text": payload.raw_text,
        "validation_warnings": warnings,
    }


def _legacy_search_text(payload: LegacyImportRequest) -> str:
    return "\n".join([payload.loop_name, payload.raw_text, *payload.documents.values()])[
        :MAX_SEARCH_TEXT
    ]


def _imported_history(
    actor: ActorContext, payload: LegacyImportRequest, imported: _LegacyImport
) -> ImportedHistory:
    return {
        "id": imported.history_id,
        "history_schema_version": HISTORY_SCHEMA_VERSION,
        "board_id": imported.board_id,
        "loop_name": payload.loop_name,
        "qa_status": "unknown",
        "envelope_json": imported.blob,
        "search_text": imported.search_text,
        "content_hash": _digest(imported.blob),
        "now": imported.now,
        "imported_by_actor_id": actor.actor_id,
        "source_project": payload.source_project,
        "source_reference": payload.source_reference,
        "source_format": payload.source_format,
        "source_version": payload.source_version,
        "validation_warnings_json": json.dumps(imported.warnings),
    }


def _import_replay(
    actor: ActorContext, idempotency_key: str, imported: _LegacyImport
) -> IdempotencyRecordsRow:
    """What a repeated import under the same key is answered from."""
    return IdempotencyRecordsRow(
        actor_id=actor.actor_id,
        idempotency_key=idempotency_key,
        request_hash=_digest(imported.blob),
        response_json=json.dumps({"id": imported.history_id}),
        created_at=imported.now,
        expires_at=imported.now,
    )


class LoopHistoryService:
    def __init__(
        self,
        board_service: BoardChecks,
        store: BoardUnitOfWork,
        files: AttachmentFiles,
        index: FullTextIndex,
        *,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
    ) -> None:
        self.board_service = board_service
        self.store = store
        self.files = files
        self.index = index
        self._clock = clock
        self._new_id = new_id

    def finalize(
        self,
        repos: BoardRepositories,
        loop_id: str,
        *,
        actor: ActorContext,
        qa_approval_id: str | None,
        attestation: Mapping[str, object],
        board_id: str,
        qa_status: str | None = None,
        workflow_mode: str = "strict",
    ) -> HistoryEntry:
        """Atomically capture history and mark the Loop completed. Idempotent.

        A Loop with a plan needs an accepted QA (``409 qa_incomplete``). A Loop without a plan
        (``without_plan``) has no QA: a person's acceptance of its work closes it
        (``409 approval_required`` without one), and its record says ``qa_status`` ``not_run``.

        Finalizing is a signed-in person's act, with the single opt-in Fasttrack exception when
        closing a Fasttrack board Loop (``qa_status == "fasttrack_verified"`` or ``without_plan``)
        through ``fasttrack_key``; Strict boards, formal QA and ``editor_form`` keys are always
        refused here."""
        if (
            actor.editor_decision is not None
            and actor.editor_decision.channel == "fasttrack_key"
            and workflow_mode == "fasttrack"
            and (qa_status == "fasttrack_verified" or qa_approval_id is None)
        ):
            actor.require_person_or_fasttrack_decision(
                "Finalizing a Loop", workflow_mode=workflow_mode
            )
        else:
            actor.require_human("Finalizing a Loop")
        loop = repos.loops.get(loop_id)
        if loop is None:
            raise NotFound("Loop not found", code="loop_not_found")
        existing = repos.history.native_for(board_id, loop_id)
        if existing is not None:
            return _finalized(existing)
        no_plan = without_plan(loop)
        if no_plan:
            if loop.implementation_approval_id is None:
                raise Conflict(
                    "A person accepts the work before the Loop can be completed",
                    code="approval_required",
                )
        elif loop.qa_approval_id is None and qa_approval_id is None:
            raise Conflict(
                "QA must be accepted before the Loop can be completed", code="qa_incomplete"
            )
        now = iso_utc(self._clock())
        stored_qa_status = "not_run" if no_plan else (qa_status or "accepted")
        envelope, search_text, manifest = snapshot(
            repos, loop, board_id=board_id, completed_at=now, qa_status=stored_qa_status
        )
        envelope["qa_attestation"] = dict(attestation) if attestation else {}
        history_id = self._new_id()
        # The evidence is judged first, so the manifest says what was embedded before the one
        # INSERT writes the snapshot and its hash: the row is never changed afterwards (rule 11b).
        artifacts = self._artifacts(repos, history_id, board_id, loop_id, manifest)
        blob = canonical(envelope)
        repos.history.add_native(
            {
                "id": history_id,
                "history_schema_version": HISTORY_SCHEMA_VERSION,
                "board_id": board_id,
                "loop_id": loop_id,
                "loop_key": loop.key,
                "loop_name": loop.name,
                "qa_status": stored_qa_status,
                "envelope_json": blob,
                "search_text": search_text,
                "content_hash": _digest(blob),
                "now": now,
            }
        )
        for artifact in artifacts:
            repos.history.add_artifact(artifact)
        repos.loops.complete(loop_id, history_id=history_id, now=now)
        repos.activity.add(
            activity_entry(
                actor,
                action="loop.completed",
                entity_type="loop",
                entity_id=loop_id,
                changes=with_asked_through({"history_id": history_id}, (), actor),
                entry_id=self._new_id(),
                timestamp=now,
            )
        )
        record = repos.history.get(history_id)
        if record is None:
            raise NotFound("History record not found")
        return _finalized(record)

    def _artifacts(
        self,
        repos: BoardRepositories,
        history_id: str,
        board_id: str,
        loop_id: str,
        manifest: list[dict[str, object]],
    ) -> list[LoopHistoryArtifactsRow]:
        """Bounded, self-contained evidence bytes; anything not embedded is disclosed. Marks each
        manifest entry with its inclusion and returns the rows to store after the history row."""
        rows: list[LoopHistoryArtifactsRow] = []
        total = 0
        for attachment in repos.archive.attachments(loop_id):
            included = False
            data: bytes | None = None
            if attachment.size_bytes <= MAX_ARTIFACT_BYTES and total < MAX_ARTIFACT_TOTAL:
                try:
                    path = attachment_path(self.files, board_id, attachment.stored_filename)
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != attachment.sha256:
                        data = None
                    else:
                        included = True
                        total += len(data)
                except OSError:
                    data = None
            rows.append(
                LoopHistoryArtifactsRow(
                    id=self._new_id(),
                    history_id=history_id,
                    filename=attachment.original_filename,
                    media_type=attachment.content_type,
                    content_hash=attachment.sha256,
                    size_bytes=attachment.size_bytes,
                    inclusion="included" if included else "excluded",
                    data=data,
                )
            )
            for entry in manifest:
                if entry.get("attachment_id") == attachment.id:
                    entry["inclusion"] = "included" if included else "excluded"
        return rows

    def existing(self, board_id: str, loop_id: str) -> HistoryEntry:
        """Return the committed snapshot for a Loop; repeated finalization reuses it."""
        with self.store.reader(board_id) as repos:
            record = repos.history.native_for(board_id, loop_id)
        if record is None:
            raise NotFound("This Loop has no completed history record", code="qa_incomplete")
        return _finalized(record)

    def detail(self, board_id: str, history_id: str) -> HistoryDetailEntry:
        with self.store.reader(board_id) as repos:
            record = repos.history.get(history_id)
            if record is None:
                raise NotFound("History record not found")
            artifacts = repos.history.artifacts(history_id)
        return detail_entry(record, artifacts)

    def search(
        self,
        board_id: str,
        *,
        q: str | None = None,
        source_kind: str | None = None,
        loop_key: str | None = None,
        qa_status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, object]:
        self.board_service.require_row(board_id)
        query: HistoryQuery = {}
        engine = "like"
        fts = False
        if q:
            if self.index.fts_available(board_id):
                fts = True
                query["match"] = fts_query(q)
                engine = "fts5"
            else:
                query["q"] = f"%{q}%"
        if source_kind:
            query["source_kind"] = source_kind
        if loop_key:
            query["loop_key"] = loop_key
            query["loop_key_like"] = f"%{loop_key}%"
        if qa_status:
            query["qa_status"] = qa_status
        if date_from:
            query["date_from"] = date_from
        if date_to:
            query["date_to"] = date_to
        with self.store.reader(board_id) as repos:
            total = repos.history.count(query, fts=fts)
            records = repos.history.page(query, fts=fts, limit=limit, offset=offset)
        return {
            "items": [summary_entry(record) for record in records],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
            "engine": engine,
        }

    def import_legacy(
        self, actor: ActorContext, board_id: str, payload: LegacyImportRequest
    ) -> tuple[HistoryDetailEntry, bool]:
        """Validate and store the envelope only; never create Tickets or approvals."""
        actor.require("boards:write")
        actor.require_human("Importing legacy material")
        self.board_service.ensure_active(board_id)
        earlier = self._earlier_import(actor, board_id, payload.idempotency_key)
        if earlier is not None:
            return self.detail(board_id, earlier), True
        now = iso_utc(self._clock())
        history_id = self._new_id()
        warnings = _legacy_warnings(payload)
        blob = canonical(_legacy_envelope(actor, board_id, payload, now, warnings))
        imported = _LegacyImport(
            board_id=board_id,
            history_id=history_id,
            now=now,
            blob=blob,
            search_text=_legacy_search_text(payload),
            warnings=warnings,
        )
        with self.store.writer(board_id) as repos:
            repos.history.add_imported(_imported_history(actor, payload, imported))
            if payload.idempotency_key:
                repos.idempotency.put(_import_replay(actor, payload.idempotency_key, imported))
            repos.activity.add(
                activity_entry(
                    actor,
                    action="loop.legacy_imported",
                    entity_type="loop_history",
                    entity_id=history_id,
                    changes={"loop_name": payload.loop_name},
                    entry_id=self._new_id(),
                    timestamp=now,
                )
            )
        return self.detail(board_id, history_id), False

    def _earlier_import(
        self, actor: ActorContext, board_id: str, idempotency_key: str | None
    ) -> str | None:
        """The record an earlier import under the same key stored, if there is one."""
        if not idempotency_key:
            return None
        with self.store.reader(board_id) as repos:
            earlier = repos.idempotency.get(actor.actor_id, idempotency_key)
        if earlier is None:
            return None
        response: object = json.loads(earlier.response_json)
        record_id = response.get("id") if is_object(response) else None
        return record_id if isinstance(record_id, str) and record_id else None


__all__ = [
    "HISTORY_SCHEMA_VERSION",
    "LEGACY_LABEL",
    "LoopHistoryService",
    "canonical",
    "fts_query",
    "generation_provenance",
]

