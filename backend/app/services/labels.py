"""A board's labels.

Labels belong to the board, and a label's name is unique on it. The service reaches the board
database only through the board unit of work (``BoardParts``).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from ..core.context import ActorContext
from ..core.errors import Conflict, NotFound
from ..db.generated.board import LabelsRow
from ..repositories.labels import LabelChanges
from ..schemas.subresources import LabelCreate, LabelUpdate
from .board_parts import BoardParts


class LabelEntry(TypedDict):
    id: str
    name: str
    color: str


def label_entry(row: LabelsRow) -> LabelEntry:
    return {"id": row.id, "name": row.name, "color": row.color}


def label_entries(rows: Sequence[LabelsRow]) -> list[LabelEntry]:
    return [label_entry(row) for row in rows]


def label_name_taken(name: str) -> Conflict:
    """A label name is unique on its board (exactly, as the column's UNIQUE compares it); a create
    or a rename to a taken name answers as every other taken name does."""
    return Conflict(
        "A label with this name already exists", code="label_name_taken", details={"name": name}
    )


class LabelService(BoardParts):
    def list(self, board_id: str) -> list[LabelEntry]:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return label_entries(repos.labels.all())

    def create(self, actor: ActorContext, board_id: str, payload: LabelCreate) -> LabelEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        row = LabelsRow(id=self._new_id(), name=payload.name, color=payload.color)
        with self.store.writer(board_id) as repos:
            if repos.labels.by_name(payload.name) is not None:
                raise label_name_taken(payload.name)
            repos.labels.add(row)
            self._log(
                repos,
                actor,
                action="label.created",
                entity_type="label",
                entity_id=row.id,
                changes={"name": payload.name, "color": payload.color},
            )
        return label_entry(row)

    def update(
        self, actor: ActorContext, board_id: str, *, label_id: str, payload: LabelUpdate
    ) -> LabelEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        changes: LabelChanges = {}
        if payload.name is not None:
            changes["name"] = payload.name
        if payload.color is not None:
            changes["color"] = payload.color
        with self.store.writer(board_id) as repos:
            existing = repos.labels.get(label_id)
            if existing is None:
                raise NotFound("Label not found")
            if "name" in changes:
                holder = repos.labels.by_name(changes["name"])
                if holder is not None and holder.id != label_id:
                    raise label_name_taken(changes["name"])
            if changes:
                repos.labels.update(label_id, changes)
                self._log(
                    repos,
                    actor,
                    action="label.updated",
                    entity_type="label",
                    entity_id=label_id,
                    changes={"before": label_entry(existing), "after": changes},
                )
        return label_entry(existing.__replace__(**changes))

    def delete(self, actor: ActorContext, board_id: str, *, label_id: str) -> None:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            existing = repos.labels.get(label_id)
            if existing is None:
                raise NotFound("Label not found")
            repos.labels.delete(label_id)
            self._log(
                repos,
                actor,
                action="label.deleted",
                entity_type="label",
                entity_id=label_id,
                changes={"name": existing.name},
            )


__all__ = ["LabelEntry", "LabelService", "label_entries", "label_entry", "label_name_taken"]
