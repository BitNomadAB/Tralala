"""Writing a new Loop: its row with the next key, and its columns from the request, the board's
defaults or the installation's, the Review column marked."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pydantic import JsonValue

from ..core.context import ActorContext
from ..db.generated.board import ListsRow, LoopsRow
from ..repositories.board import BoardRepositories
from ..schemas.loops import LoopCreate
from .loop_identifiers import format_loop_key, loop_prefix
from .ticket_completion import review_index


@dataclass(frozen=True, slots=True)
class NewLoop:
    """The Loop a create request makes: its id, the request, the moment and its policy."""

    loop_id: str
    payload: LoopCreate
    now: str
    execution_policy: str


@dataclass(frozen=True, slots=True)
class AddedLoop:
    key: str
    columns: list[str]


def _column_names(raw: str) -> list[JsonValue]:
    """The stored default column names, as iterating the decoded JSON always read them: a list's
    items, an object's keys, a string's characters; unreadable JSON or ``null`` names none, and a
    number raises the ``TypeError`` iterating it raised."""
    try:
        value: JsonValue = json.loads(raw)
    except ValueError:
        return []
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return list(value)
    if isinstance(value, str):
        return list(value)
    raise TypeError(f"'{type(value).__name__}' object is not iterable")


def default_columns(repos: BoardRepositories) -> list[str]:
    """The board's default columns for a new Loop; blank names are left out."""
    row = repos.loop_defaults.get()
    names = _column_names(row.column_names_json) if row is not None else []
    return [str(name) for name in names if str(name).strip()]


def add_loop(
    repos: BoardRepositories,
    actor: ActorContext,
    new: NewLoop,
    *,
    fallback_columns: Sequence[str],
    new_id: Callable[[], str],
) -> AddedLoop:
    """The Loop's row and its columns; ``fallback_columns`` are the installation's, for a board
    without default columns of its own."""
    loop_id, payload, now = new.loop_id, new.payload, new.now
    sequence = repos.loops.next_sequence()
    prefix = loop_prefix(payload.name)
    key = format_loop_key(prefix, sequence)
    repos.loops.add(
        LoopsRow(
            id=loop_id,
            name=payload.name,
            goal=payload.goal,
            sequence=sequence,
            key_prefix=prefix,
            key=key,
            stage="draft",
            version=1,
            current_plan_id=None,
            analysis_approval_id=None,
            roadmap_approval_id=None,
            implementation_approval_id=None,
            qa_approval_id=None,
            active_qa_cycle_id=None,
            history_id=None,
            created_by_actor_id=actor.actor_id,
            created_by_actor_type=actor.actor_type,
            created_by_name=actor.actor_name,
            created_at=now,
            updated_at=now,
            archived_at=None,
            cancelled_at=None,
            completed_at=None,
            stops_json=None,
            work_instruction_json=None,
            execution_policy=new.execution_policy,
        )
    )
    names = payload.column_names or default_columns(repos)
    if not names:
        names = list(fallback_columns)
    # The column named Review is where finished work is reviewed and may be sent back.
    review = review_index(names)
    for index, name in enumerate(names):
        repos.lists.add(
            ListsRow(
                id=new_id(),
                name=name,
                position=(index + 1) * 1024,
                created_at=now,
                updated_at=now,
                archived_at=None,
                loop_id=loop_id,
                is_review=1 if index == review else 0,
            )
        )
    return AddedLoop(key, names)
