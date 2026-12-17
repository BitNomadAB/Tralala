"""A legacy import as it is stored: its envelope, warnings and search text, the history row it
becomes, and the fingerprint and record a repeated import under the same key is answered from."""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..core.context import ActorContext
from ..db.generated.board import IdempotencyRecordsRow, LoopHistoryRow
from ..repositories.loop_history import ImportedHistory
from ..schemas.loop_history import LegacyImportRequest
from .idempotency import request_fingerprint
from .loop_history_snapshot import HISTORY_SCHEMA_VERSION, MAX_SEARCH_TEXT, Envelope, digest


@dataclass(frozen=True, slots=True)
class LegacyImport:
    """A legacy import about to be stored: where, under which id and when, its canonical
    envelope, the text its search reads and the warnings it carries."""

    board_id: str
    history_id: str
    now: str
    blob: str
    search_text: str
    warnings: list[str]


def legacy_warnings(payload: LegacyImportRequest) -> list[str]:
    warnings: list[str] = []
    if not payload.documents:
        warnings.append("No document content was supplied")
    if payload.reported_qa_status:
        warnings.append(
            "Reported QA status is source information, not a verified Tralala QA result"
        )
    return warnings


def legacy_envelope(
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


def legacy_search_text(payload: LegacyImportRequest) -> str:
    return "\n".join([payload.loop_name, payload.raw_text, *payload.documents.values()])[
        :MAX_SEARCH_TEXT
    ]


def imported_history(
    actor: ActorContext, payload: LegacyImportRequest, imported: LegacyImport
) -> ImportedHistory:
    return {
        "id": imported.history_id,
        "history_schema_version": HISTORY_SCHEMA_VERSION,
        "board_id": imported.board_id,
        "loop_name": payload.loop_name,
        "qa_status": "unknown",
        "envelope_json": imported.blob,
        "search_text": imported.search_text,
        "content_hash": digest(imported.blob),
        "now": imported.now,
        "imported_by_actor_id": actor.actor_id,
        "source_project": payload.source_project,
        "source_reference": payload.source_reference,
        "source_format": payload.source_format,
        "source_version": payload.source_version,
        "validation_warnings_json": json.dumps(imported.warnings),
    }


def import_fingerprint(board_id: str, payload: LegacyImportRequest) -> str:
    """The fingerprint of what the person sent, the same on every call: no moment, no id."""
    return request_fingerprint(
        {"op": "loop.legacy_import", "board_id": board_id, "payload": payload.model_dump()}
    )


def compared_on_replay(earlier: IdempotencyRecordsRow, record: LoopHistoryRow | None) -> bool:
    """Whether a repeated import under this key is compared with the first. A record stored
    before imports were compared holds its record's ``content_hash``, a hash of the envelope with
    the moment of the import, which no later request can be compared with: it keeps answering
    its record."""
    return record is None or earlier.request_hash != record.content_hash


def import_replay(
    actor: ActorContext, idempotency_key: str, fingerprint: str, imported: LegacyImport
) -> IdempotencyRecordsRow:
    """What a repeated import under the same key is answered from."""
    return IdempotencyRecordsRow(
        actor_id=actor.actor_id,
        idempotency_key=idempotency_key,
        request_hash=fingerprint,
        response_json=json.dumps({"id": imported.history_id}),
        created_at=imported.now,
        expires_at=imported.now,
    )
