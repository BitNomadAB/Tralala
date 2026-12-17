"""Immutable Board-local Loop history and the future legacy-import envelope.

Completing a Loop stores a self-contained, hashed snapshot in the owning Board database. Nothing
here writes Markdown into the project repository, and nothing converts imported legacy material
into active Loops.

The snapshot a completed Loop is stored as is built by ``loop_history_snapshot``, and what a legacy
import stores by ``loop_history_legacy``; this module keeps the service, which seals a snapshot
with its evidence, reads and searches the records, and stores a legacy import.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol, TypedDict

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import Clock, is_date, iso_utc, parse_moment_filter, utc_moment
from ..core.errors import Conflict, NotFound
from ..core.identifiers import new_uuid
from ..db.generated.board import LoopHistoryArtifactsRow, LoopHistoryRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.board_files import AttachmentFiles
from ..repositories.loop_history import ArtifactSummary, HistoryQuery
from ..repositories.search import FullTextIndex
from ..schemas.loop_history import LegacyImportRequest
from .activity import activity_entry
from .attachments import attachment_path
from .decision_requests import with_asked_through
from .idempotency import require_same_request
from .loop_history_legacy import (
    LegacyImport,
    compared_on_replay,
    import_fingerprint,
    import_replay,
    imported_history,
    legacy_envelope,
    legacy_search_text,
    legacy_warnings,
)
from .loop_history_snapshot import (
    HISTORY_SCHEMA_VERSION,
    canonical,
    digest,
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


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryFilters:
    """What a history search asks for, as a request gives it: words (``q``), the source, a Loop's
    key or name, the QA status, and ``date_from`` and ``date_to``, ISO 8601 dates or timestamps
    that both include the moment they name; a ``date_to`` that is a date alone reaches the end of
    that day."""

    q: str | None = None
    source_kind: str | None = None
    loop_key: str | None = None
    qa_status: str | None = None
    date_from: str | None = None
    date_to: str | None = None


class HistoryPage(TypedDict):
    items: list[HistorySummaryEntry]
    total: int
    limit: int
    offset: int
    has_more: bool
    engine: str
    """``fts5`` when the words were matched by the index, else ``like``."""


def history_query(filters: HistoryFilters) -> HistoryQuery:
    """The filters the repository applies besides the words; a blank one asks for nothing."""
    query: HistoryQuery = {}
    if filters.source_kind:
        query["source_kind"] = filters.source_kind
    if filters.loop_key:
        query["loop_key"] = filters.loop_key
        query["loop_key_like"] = f"%{filters.loop_key}%"
    if filters.qa_status:
        query["qa_status"] = filters.qa_status
    date_from = _history_moment("date_from", filters.date_from, end=False)
    if date_from is not None:
        query["date_from"] = date_from
    date_to = _history_moment("date_to", filters.date_to, end=True)
    if date_to is not None:
        query["date_to"] = date_to
    return query


def _history_moment(name: str, value: str | None, *, end: bool) -> str | None:
    """A ``date_from`` or ``date_to`` as a record's moment is stored (``iso_utc``: UTC, whole
    seconds), so the text comparison is a comparison of moments; anything but an ISO 8601 date or
    timestamp is ``422 validation_failed`` naming the parameter. A date alone as the end reaches
    the day's last second, and a start between two seconds begins at the next one."""
    moment = parse_moment_filter(name, value)
    if moment is None or value is None:
        return None
    if end and is_date(value.strip()):
        moment += timedelta(days=1, seconds=-1)
    elif not end and moment.microsecond:
        moment = moment.replace(microsecond=0) + timedelta(seconds=1)
    return iso_utc(moment)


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
                "content_hash": digest(blob),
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
        self, board_id: str, filters: HistoryFilters, *, limit: int, offset: int
    ) -> HistoryPage:
        self.board_service.require_row(board_id)
        query = history_query(filters)
        fts = bool(filters.q) and self.index.fts_available(board_id)
        if filters.q:
            if fts:
                query["match"] = fts_query(filters.q)
            else:
                query["q"] = f"%{filters.q}%"
        with self.store.reader(board_id) as repos:
            total = repos.history.count(query, fts=fts)
            records = repos.history.page(query, fts=fts, limit=limit, offset=offset)
        return {
            "items": [summary_entry(record) for record in records],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
            "engine": "fts5" if fts else "like",
        }

    def import_legacy(
        self, actor: ActorContext, board_id: str, payload: LegacyImportRequest
    ) -> tuple[HistoryDetailEntry, bool]:
        """Validate and store the envelope only; never create Tickets or approvals."""
        actor.require("boards:write")
        actor.require_human("Importing legacy material")
        self.board_service.ensure_active(board_id)
        fingerprint = import_fingerprint(board_id, payload)
        earlier = self._earlier_import(actor, board_id, payload.idempotency_key, fingerprint)
        if earlier is not None:
            return self.detail(board_id, earlier), True
        now = iso_utc(self._clock())
        history_id = self._new_id()
        warnings = legacy_warnings(payload)
        blob = canonical(legacy_envelope(actor, board_id, payload, now, warnings))
        imported = LegacyImport(
            board_id=board_id,
            history_id=history_id,
            now=now,
            blob=blob,
            search_text=legacy_search_text(payload),
            warnings=warnings,
        )
        with self.store.writer(board_id) as repos:
            repos.history.add_imported(imported_history(actor, payload, imported))
            if payload.idempotency_key:
                repos.idempotency.put(
                    import_replay(actor, payload.idempotency_key, fingerprint, imported)
                )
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
        self, actor: ActorContext, board_id: str, idempotency_key: str | None, fingerprint: str
    ) -> str | None:
        """The record an earlier import under the same key stored, if there is one; the same key
        sent with another request is refused (``409 idempotency_key_reused``)."""
        if not idempotency_key:
            return None
        with self.store.reader(board_id) as repos:
            earlier = repos.idempotency.get(actor.actor_id, idempotency_key)
            if earlier is None:
                return None
            response: object = json.loads(earlier.response_json)
            found = response.get("id") if is_object(response) else None
            record_id = found if isinstance(found, str) and found else None
            record = repos.history.get(record_id) if record_id else None
        if compared_on_replay(earlier, record):
            require_same_request(earlier.request_hash, fingerprint)
        return record_id


__all__ = [
    "HISTORY_SCHEMA_VERSION",
    "LEGACY_LABEL",
    "HistoryFilters",
    "HistoryPage",
    "LoopHistoryService",
    "canonical",
    "fts_query",
    "generation_provenance",
]

