from __future__ import annotations

from pydantic import Field

from .common import Name, OutModel, StrictModel


class ListCreate(StrictModel):
    name: Name
    position: int | None = Field(
        default=None, ge=0, description="Target index; appends when omitted"
    )


class ListUpdate(StrictModel):
    name: Name | None = None
    is_review: bool | None = Field(
        default=None,
        description=(
            "true makes the column the Loop's review column (the mark leaves the column that had "
            "it); false clears the column's mark. A column named Done or an archived column cannot "
            "be marked (409 review_column_invalid)"
        ),
    )


class ListMove(StrictModel):
    position: int = Field(ge=0, description="Target index among non-archived lists")


class ListOut(OutModel):
    id: str
    board_id: str
    loop_id: str
    name: str
    position: int
    created_at: str
    updated_at: str
    archived_at: str | None = None
    card_count: int = 0
    is_review: bool = Field(
        default=False, description="The Loop's review column, where work may be sent back"
    )
