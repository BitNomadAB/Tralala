"""The board's activity log: the entry every write adds, and the feed that reads them back.

The feed reaches the board database only through the board unit of work (``app/repositories``);
a write adds its entry through ``repos.activity`` in its own unit of work.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Protocol, TypedDict

from pydantic import JsonValue

from ..core.context import ActorContext
from ..db.generated.board import ActivityLogRow
from ..db.generated.registry import BoardsRow
from ..repositories.activity import ActivityQuery
from ..repositories.board import BoardUnitOfWork
from .discussion_privacy import reads_every_thread
from .failure_kinds import reader_kind

MENTION_FAILED_ACTION = "comment.agent_failed"
"""The entry of a mention job that failed; its ``error`` is answered as the class of the failure."""


class ActivityEntry(TypedDict):
    """An activity log entry as the feed returns it: the row with its changes parsed."""

    id: str
    actor_id: str
    actor_type: str
    action: str
    entity_type: str
    entity_id: str
    request_id: str | None
    timestamp: str
    changes: JsonValue


class ActivityBoards(Protocol):
    """What the feed needs from BoardService: the board is registered, and its database."""

    def require_row(self, board_id: str) -> BoardsRow: ...

    @property
    def boards(self) -> BoardUnitOfWork: ...


def activity_entry(
    actor: ActorContext,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    changes: Mapping[str, object] | None,
    entry_id: str,
    timestamp: str,
) -> ActivityLogRow:
    """One activity log row: who did what to which entity, and what changed."""
    return ActivityLogRow(
        id=entry_id,
        actor_id=actor.actor_id,
        actor_type=actor.actor_type,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        request_id=actor.request_id or None,
        timestamp=timestamp,
        changes_json=json.dumps(changes or {}),
    )


def discussion_activity(
    actor: ActorContext,
    *,
    action: str,
    card_id: str | None,
    discussion_id: str,
    changes: Mapping[str, object],
    entry_id: str,
    timestamp: str,
) -> ActivityLogRow:
    """The entry a discussion write adds. A thread on a Ticket is logged on the Ticket, so the
    Ticket's history shows it; a thread on the board has no Ticket, so the entry is about the thread
    itself (``discussion``, as a run logs it)."""
    return activity_entry(
        actor,
        action=action,
        entity_type="card" if card_id is not None else "discussion",
        entity_id=card_id if card_id is not None else discussion_id,
        changes=changes,
        entry_id=entry_id,
        timestamp=timestamp,
    )


def _changes(raw: str) -> JsonValue:
    """The stored changes; text that is not JSON reads as no changes."""
    try:
        value: JsonValue = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value


def entry_changes(action: str, raw: str) -> JsonValue:
    """An entry's stored changes as every reader is answered them. A failed mention's entry stored
    before the rule holds the call's own error, which may carry the provider's words; it is read as
    its class (``failure_kinds.reader_kind``). Every other entry is answered as stored."""
    changes = _changes(raw)
    if action == MENTION_FAILED_ACTION and isinstance(changes, dict):
        error = changes.get("error")
        if isinstance(error, str):
            return {**changes, "error": reader_kind(error)}
    return changes


def feed_entry(row: ActivityLogRow) -> ActivityEntry:
    return {
        "id": row.id,
        "actor_id": row.actor_id,
        "actor_type": row.actor_type,
        "action": row.action,
        "entity_type": row.entity_type,
        "entity_id": row.entity_id,
        "request_id": row.request_id,
        "timestamp": row.timestamp,
        "changes": entry_changes(row.action, row.changes_json),
    }


def activity_feed(
    board_id: str,
    board_service: ActivityBoards,
    *,
    reader: ActorContext,
    entity_type: str | None = None,
    entity_id: str | None = None,
    actor_type: str | None = None,
    action: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ActivityEntry], int]:
    """A board's activity, newest first, and how many entries match in all. The entries about a
    private thread are the reader's only when it may read that thread: every signed-in person, and
    its participants (``discussion_privacy``)."""
    board_service.require_row(board_id)
    query: ActivityQuery = {}
    if not reads_every_thread(reader):
        query["private_reader"] = reader.actor_id
    if entity_type:
        query["entity_type"] = entity_type
    if entity_id:
        query["entity_id"] = entity_id
    if actor_type:
        query["actor_type"] = actor_type
    if action:
        query["action"] = action
    with board_service.boards.reader(board_id) as repos:
        total = repos.activity.count(query)
        rows = repos.activity.page(query, limit=limit, offset=offset)
    return [feed_entry(row) for row in rows], total
