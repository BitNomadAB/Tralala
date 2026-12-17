"""A Ticket's checklists.

A Ticket's checklists follow its Loop: a completed, archived or cancelled Loop refuses them
(``409 loop_read_only``). A checklist's title and an item's text are renamed over the value the
caller read (``expected_title``, ``expected_text``): a rename of what somebody else renamed
meanwhile is refused (``409 checklist_stale``) instead of overwriting it unseen. Every other
checklist write names only its own field (a tick, a place) or its own row, so two of them never undo
each other. The service reaches the board database only through the board unit of work
(``BoardParts``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypedDict

from ..core.context import ActorContext
from ..core.errors import NotFound, ValidationFailure, VersionConflict
from ..db.generated.board import CardsRow, ChecklistItemsRow, ChecklistsRow
from ..repositories.board import BoardRepositories
from ..repositories.checklists import ChecklistItemChanges
from ..schemas.subresources import (
    ChecklistCreate,
    ChecklistItemCreate,
    ChecklistItemUpdate,
    ChecklistUpdate,
)
from .board_parts import BoardParts
from .loops import ensure_ticket_writable
from .ordering import place


class ChecklistItemEntry(TypedDict):
    id: str
    checklist_id: str
    text: str
    completed: bool
    position: int


class ChecklistEntry(TypedDict):
    """A checklist as the API returns it: its row and its items in display order."""

    id: str
    card_id: str
    title: str
    position: int
    items: list[ChecklistItemEntry]


def checklist_item_entry(row: ChecklistItemsRow) -> ChecklistItemEntry:
    return {
        "id": row.id,
        "checklist_id": row.checklist_id,
        "text": row.text,
        "completed": bool(row.completed),
        "position": row.position,
    }


def checklist_entries(
    checklists: Sequence[ChecklistsRow], items: Sequence[ChecklistItemsRow]
) -> list[ChecklistEntry]:
    """Each checklist with its own items, both in the order given."""
    return [
        {
            "id": checklist.id,
            "card_id": checklist.card_id,
            "title": checklist.title,
            "position": checklist.position,
            "items": [
                checklist_item_entry(item) for item in items if item.checklist_id == checklist.id
            ],
        }
        for checklist in checklists
    ]


def _position(
    siblings: Sequence[tuple[str, int]],
    index: int | None,
    renumber: Callable[[Sequence[tuple[str, int]]], None],
) -> int:
    """``ordering.place`` among ``siblings``, renumbering them first when it asks for that."""
    placement = place(siblings, index)
    if placement.renumbered:
        renumber(placement.renumbered)
    return placement.position


def _replacing(field: str, new: str | None, expected: str | None, current: str) -> None:
    """A rename names the value it replaces; one that somebody else changed meanwhile is refused.

    ``field`` is ``title`` or ``text``. Nothing to rename (``new`` is ``None``) passes; a rename
    without ``expected_<field>`` is ``422``; a rename to what is already stored passes, since it
    overwrites nothing; otherwise ``expected`` must be what is stored (``409 checklist_stale``).
    """
    if new is None:
        return
    if expected is None:
        raise ValidationFailure(
            f"Send the {field} you are replacing as expected_{field}",
            details={"field": f"expected_{field}"},
        )
    if new != current and expected != current:
        raise VersionConflict(
            f"The {field} was changed by somebody else since it was read",
            code="checklist_stale",
            details={f"expected_{field}": expected, f"current_{field}": current},
        )


class ChecklistService(BoardParts):
    @staticmethod
    def _card(repos: BoardRepositories, card_id: str) -> CardsRow:
        card = repos.cards.get(card_id)
        if card is None:
            raise NotFound("Card not found")
        return card

    @staticmethod
    def _checklist(repos: BoardRepositories, checklist_id: str) -> ChecklistsRow:
        checklist = repos.checklists.get(checklist_id)
        if checklist is None:
            raise NotFound("Checklist not found")
        return checklist

    @staticmethod
    def _item(repos: BoardRepositories, item_id: str) -> ChecklistItemsRow:
        item = repos.checklist_items.get(item_id)
        if item is None:
            raise NotFound("Checklist item not found")
        ChecklistService._ensure_item_writable(repos, item)
        return item

    @staticmethod
    def _ensure_item_writable(repos: BoardRepositories, item: ChecklistItemsRow) -> None:
        checklist = repos.checklists.get(item.checklist_id)
        if checklist is not None:
            ensure_ticket_writable(repos, checklist.card_id)

    def list(self, board_id: str, *, card_id: str) -> list[ChecklistEntry]:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            self._card(repos, card_id)
            return checklist_entries(
                repos.checklists.for_card(card_id), repos.checklist_items.for_card(card_id)
            )

    def create(
        self, actor: ActorContext, board_id: str, *, card_id: str, payload: ChecklistCreate
    ) -> ChecklistEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        checklist_id = self._new_id()
        with self.store.writer(board_id) as repos:
            self._card(repos, card_id)
            ensure_ticket_writable(repos, card_id)
            siblings = [(row.id, row.position) for row in repos.checklists.for_card(card_id)]
            row = ChecklistsRow(
                id=checklist_id,
                card_id=card_id,
                title=payload.title,
                position=_position(siblings, None, repos.checklists.renumber),
            )
            repos.checklists.add(row)
            self._log(
                repos,
                actor,
                action="checklist.created",
                entity_type="checklist",
                entity_id=checklist_id,
                changes={"card_id": card_id, "title": payload.title},
            )
        return checklist_entries([row], [])[0]

    def update(
        self, actor: ActorContext, board_id: str, *, checklist_id: str, payload: ChecklistUpdate
    ) -> ChecklistEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            checklist = self._checklist(repos, checklist_id)
            ensure_ticket_writable(repos, checklist.card_id)
            _replacing("title", payload.title, payload.expected_title, checklist.title)
            if payload.title is not None and payload.title != checklist.title:
                repos.checklists.rename(checklist_id, payload.title)
                self._log(
                    repos,
                    actor,
                    action="checklist.updated",
                    entity_type="checklist",
                    entity_id=checklist_id,
                    changes={"before": checklist.title, "after": payload.title},
                )
                checklist = checklist.__replace__(title=payload.title)
            items = repos.checklist_items.for_checklist(checklist_id)
        return checklist_entries([checklist], items)[0]

    def delete(self, actor: ActorContext, board_id: str, *, checklist_id: str) -> None:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            checklist = self._checklist(repos, checklist_id)
            ensure_ticket_writable(repos, checklist.card_id)
            repos.checklists.delete(checklist_id)
            self._log(
                repos,
                actor,
                action="checklist.deleted",
                entity_type="checklist",
                entity_id=checklist_id,
                changes={"card_id": checklist.card_id},
            )

    def add_item(
        self,
        actor: ActorContext,
        board_id: str,
        *,
        checklist_id: str,
        payload: ChecklistItemCreate,
    ) -> ChecklistItemEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        item_id = self._new_id()
        with self.store.writer(board_id) as repos:
            checklist = self._checklist(repos, checklist_id)
            ensure_ticket_writable(repos, checklist.card_id)
            siblings = [
                (item.id, item.position)
                for item in repos.checklist_items.for_checklist(checklist_id)
            ]
            row = ChecklistItemsRow(
                id=item_id,
                checklist_id=checklist_id,
                text=payload.text,
                completed=0,
                position=_position(siblings, payload.position, repos.checklist_items.renumber),
            )
            repos.checklist_items.add(row)
            self._log(
                repos,
                actor,
                action="checklist.item_added",
                entity_type="checklist_item",
                entity_id=item_id,
                changes={"checklist_id": checklist_id, "text": payload.text},
            )
        return checklist_item_entry(row)

    def update_item(
        self,
        actor: ActorContext,
        board_id: str,
        *,
        item_id: str,
        payload: ChecklistItemUpdate,
    ) -> ChecklistItemEntry:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            item = self._item(repos, item_id)
            _replacing("text", payload.text, payload.expected_text, item.text)
            changes: ChecklistItemChanges = {}
            if payload.text is not None:
                changes["text"] = payload.text
            if payload.completed is not None:
                changes["completed"] = 1 if payload.completed else 0
            if payload.position is not None:
                siblings = [
                    (sibling.id, sibling.position)
                    for sibling in repos.checklist_items.for_checklist(item.checklist_id)
                    if sibling.id != item_id
                ]
                changes["position"] = _position(
                    siblings, payload.position, repos.checklist_items.renumber
                )
            if changes:
                repos.checklist_items.update(item_id, changes)
                self._log(
                    repos,
                    actor,
                    action="checklist.item_updated",
                    entity_type="checklist_item",
                    entity_id=item_id,
                    changes=changes,
                )
        return checklist_item_entry(item.__replace__(**changes))

    def delete_item(self, actor: ActorContext, board_id: str, *, item_id: str) -> None:
        actor.require("cards:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            item = self._item(repos, item_id)
            repos.checklist_items.delete(item_id)
            self._log(
                repos,
                actor,
                action="checklist.item_deleted",
                entity_type="checklist_item",
                entity_id=item_id,
                changes={"checklist_id": item.checklist_id, "text": item.text},
            )


__all__ = [
    "ChecklistEntry",
    "ChecklistItemEntry",
    "ChecklistService",
    "checklist_entries",
    "checklist_item_entry",
]
