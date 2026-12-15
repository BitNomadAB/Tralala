"""A board's reference material at the REST boundary.

The request model only bounds what a request may carry; the service holds the text to
``REFERENCE_MAX_CHARACTERS`` and names a longer one (``422 reference_too_long``) instead of
failing it as a generic validation error.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StringConstraints

from .common import Id, OutModel, StrictModel

REFERENCE_INPUT_MAX_CHARS = 40_000
"""The most ``content`` may carry in a request; the service holds it to 20,000 characters."""


class ReferenceMaterialWrite(StrictModel):
    """The whole text of the board's reference material. A signed-in person's text is current
    at once; a key's becomes a proposal a person approves or rejects."""

    content: Annotated[str, StringConstraints(max_length=REFERENCE_INPUT_MAX_CHARS)] = Field(
        description="Markdown, at most 20,000 characters; an empty text empties the material"
    )
    expected_revision_id: Id | None = Field(
        default=None,
        description=(
            "The current revision the text was written over; a mismatch returns document_stale. "
            "A signed-in person must send it once the board has material"
        ),
    )


class ReferenceRevisionOut(OutModel):
    id: str
    revision_number: int
    content: str
    content_hash: str
    status: str = Field(description="current, proposed, rejected or superseded")
    author_actor_id: str
    author_type: str
    author_name: str
    created_at: str
    decided_by_name: str | None
    decided_at: str | None
    base_revision_id: str | None = Field(
        description=(
            "On a proposal, the current revision it was written over (null for none, or for a "
            "proposal written before it was recorded); approving it while another revision is "
            "current returns reference_changed"
        )
    )


class ReferenceMaterialOut(OutModel):
    board_id: str
    current: ReferenceRevisionOut | None = Field(description="The revision the agents get")
    pending: ReferenceRevisionOut | None = Field(
        description="The proposal waiting for a person's approval"
    )
    max_characters: int


class ReferenceWrittenOut(ReferenceMaterialOut):
    written: ReferenceRevisionOut = Field(
        description="The revision the write stored: current for a person, proposed for a key"
    )


class WaitingProposalOut(OutModel):
    board_id: str
    board_name: str
    revision_id: str = Field(description="The proposal a person approves or rejects")
    revision_number: int
    author_name: str
    author_type: str
    created_at: str


class WaitingProposalsOut(OutModel):
    items: list[WaitingProposalOut] = Field(
        description="One row a board in use whose material has a proposal waiting for a person"
    )
    total: int


__all__ = [
    "REFERENCE_INPUT_MAX_CHARS",
    "ReferenceMaterialOut",
    "ReferenceMaterialWrite",
    "ReferenceRevisionOut",
    "ReferenceWrittenOut",
    "WaitingProposalOut",
    "WaitingProposalsOut",
]
