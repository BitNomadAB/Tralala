"""Schemas for a finalized Loop's history: a stored snapshot, its evidence files and a legacy
import.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import DeclaredOutModel, Name, StrictModel
from .loops import BodyText

HistorySourceKind = Literal["native", "imported_legacy"]


class HistoryArtifactOut(DeclaredOutModel):
    """An evidence file of a stored snapshot, without its bytes."""

    id: str
    filename: str
    media_type: str
    content_hash: str
    size_bytes: int
    inclusion: str


class HistorySummary(DeclaredOutModel):
    """A stored snapshot in the history list: the fields ``summary_entry`` gives
    (``HistorySummaryEntry``), no other."""

    id: str
    history_schema_version: int = 1
    source_kind: str
    conformance: str
    board_id: str
    loop_id: str | None = None
    loop_key: str | None = None
    loop_name: str
    qa_status: str
    completed_at: str | None = None
    imported_at: str | None = None
    imported_by_actor_id: str | None = None
    source_project: str | None = None
    source_reference: str | None = None
    source_format: str | None = None
    source_version: str | None = None
    created_at: str
    content_hash: str
    warnings: list[str] = Field(default_factory=list)
    label: str = ""
    without_plan: bool = False


class HistoryDetail(HistorySummary):
    """A stored snapshot with the snapshot itself and its evidence files
    (``HistoryDetailEntry``), no other."""

    envelope: dict[str, object] = Field(default_factory=dict)
    artifacts: list[HistoryArtifactOut] = Field(default_factory=list[HistoryArtifactOut])


class LegacyImportRequest(StrictModel):
    loop_name: Name
    source_project: Annotated[str, Field(max_length=200)] | None = None
    source_reference: Annotated[str, Field(max_length=200)] | None = None
    source_format: Annotated[str, Field(max_length=60)] | None = None
    source_version: Annotated[str, Field(max_length=60)] | None = None
    reported_metadata: dict[str, object] = Field(default_factory=dict)
    documents: dict[str, BodyText] = Field(default_factory=dict)
    reported_qa_status: Annotated[str, Field(max_length=60)] | None = None
    raw_text: BodyText = ""
    idempotency_key: Annotated[str, Field(max_length=200)] | None = None
