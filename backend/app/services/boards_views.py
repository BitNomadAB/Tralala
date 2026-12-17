"""A board as the API returns it: its registry row with its counters and its selections."""

from __future__ import annotations

from collections.abc import Sequence

from ..db.generated.registry import BoardRepositoriesRow, BoardsRow
from .boards_registry import BoardEntry, Counts
from .repository_links import paths_by_repository


def board_entry(
    row: BoardsRow,
    counts: Counts,
    links: Sequence[BoardRepositoriesRow],
    agent_ids: list[str],
) -> BoardEntry:
    loops, lists, cards = counts
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "status": row.status,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "archived_at": row.archived_at,
        "schema_version": row.schema_version,
        "schema_revision": row.schema_revision,
        "loop_count": loops,
        "list_count": lists,
        "card_count": cards,
        "repository_ids": [link.repository_id for link in links],
        "agent_ids": agent_ids,
        "repository_paths": paths_by_repository(links),
        "is_global": row.is_global == 1,
        "workflow_mode": row.workflow_mode,
        "default_execution_policy": row.default_execution_policy,
    }
