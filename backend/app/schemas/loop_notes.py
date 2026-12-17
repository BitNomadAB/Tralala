"""Schemas for a Loop's notes: what belongs to the Loop and to no single Ticket.
"""

from __future__ import annotations

from pydantic import Field

from .common import LongText, OutModel, StrictModel


class NoteWrite(StrictModel):
    content: str = Field(
        min_length=1,
        max_length=20_000,
        description="Markdown: what belongs to the Loop and to no single Ticket",
    )
    human_content: LongText | None = None


class NoteOut(OutModel):
    id: str
    loop_id: str
    author_actor_id: str
    author_actor_type: str
    author_name: str
    content: str
    human_content: str | None = None
    created_at: str
    deduplicated: bool = False


class NotePageOut(OutModel):
    notes: list[NoteOut] = Field(default_factory=list[NoteOut])
    count: int
