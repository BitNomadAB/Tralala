"""A board's registry entry: the shape it is returned in, and the writes the board use cases share.

A new board's row is added in ``maintenance`` and turns ``active`` once its database is at the
schema head (``BoardSchema``); each use case records what it did in the board's own activity log.
The clock and the id source are passed in. ``BoardService`` (``services.boards``) and the archive
and idempotency use cases beside it call these, and ``services.boards`` re-exports the types.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TypedDict, TypeIs

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc
from ..db.generated.registry import BoardsRow
from ..repositories.board import BoardRepositories
from ..repositories.board_rows import BOARD_SORTS, BoardChanges, BoardRowRepository
from ..repositories.registry import RegistryUnitOfWork
from .activity import activity_entry
from .repository_links import LinkPaths

type Counts = tuple[int, int, int]
"""Open Loops, unarchived lists and unarchived cards, in that order."""

type JsonObject = dict[str, JsonValue]


class BoardEntry(TypedDict):
    """A board as the API returns it: the registry row, its counters and its selections."""

    id: str
    name: str
    description: str
    status: str
    created_at: str
    updated_at: str
    archived_at: str | None
    schema_version: int
    schema_revision: str | None
    loop_count: int
    list_count: int
    card_count: int
    repository_ids: list[str]
    agent_ids: list[str]
    repository_paths: dict[str, LinkPaths]
    """The focus and exclude globs of each linked repository that has any."""
    is_global: bool
    """The installation's board for global threads, which is not a project (``project_boards``)."""
    workflow_mode: str
    """Board governance mode: ``strict`` (default) or ``fasttrack``."""
    default_execution_policy: str
    """Default Loop execution policy on Fasttrack boards: ``analysis_gate`` or ``autopilot``."""


@dataclass(frozen=True, slots=True, kw_only=True)
class BoardSchema:
    """The head of the board migration chain, which a new board starts at."""

    head_revision: str
    version: int
    """The number of revisions in the chain, which the human-facing ``schema_version`` shows."""


def _is_object(value: object) -> TypeIs[JsonObject]:
    """A parsed JSON value that is an object: its keys are strings and its values JSON."""
    return isinstance(value, dict)


def json_object(value: object, what: str) -> JsonObject:
    """``value`` as a JSON object. Anything else raises the ``AttributeError`` that reading a key
    from it (``.get``) always raised, so a malformed archive fails exactly as before."""
    if not _is_object(value):
        raise AttributeError(f"{what} is not a JSON object")
    return value


def project_boards(
    boards: BoardRowRepository,
    *,
    status: str | None = None,
    contains: str | None = None,
    sort: str = "updated_at",
    descending: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[BoardsRow], int]:
    """The project boards: every board that is not the global one, one page of them and how many
    there are. Every list of boards as projects reads them here (the board list, and through it
    the dashboard and ``list_boards``, and the App-wide search); what reads discussions, backups
    and recovery reads every board (``all``, ``with_status``), the global one included."""
    chosen = sort if sort in BOARD_SORTS else "updated_at"
    total = boards.count_projects(status=status, contains=contains)
    page = boards.page_projects(
        status=status,
        contains=contains,
        sort=chosen,
        descending=descending,
        limit=limit,
        offset=offset,
    )
    return page, total


def add_row(
    store: RegistryUnitOfWork,
    schema: BoardSchema,
    board_id: str,
    name: str,
    description: str,
    *,
    now: Clock,
    is_global: bool = False,
    workflow_mode: str = "strict",
    default_execution_policy: str = "analysis_gate",
) -> None:
    """A new board's registry row, in maintenance until its database is ready; only the start of
    the application adds the global one (``BoardService.ensure_global_board``)."""
    stamp = iso_utc(now())
    effective_mode = "strict" if is_global else workflow_mode
    effective_policy = "analysis_gate" if is_global or effective_mode != "fasttrack" else (
        default_execution_policy
    )
    with store.writer() as repos:
        repos.boards.add(
            BoardsRow(
                id=board_id,
                name=name,
                description=description,
                status="maintenance",
                created_at=stamp,
                updated_at=stamp,
                archived_at=None,
                schema_version=schema.version,
                schema_revision=None,
                is_global=int(is_global),
                workflow_mode=effective_mode,
                default_execution_policy=effective_policy,
            )
        )


def update_row(
    store: RegistryUnitOfWork, board_id: str, changes: BoardChanges, *, now: Clock
) -> None:
    with store.writer() as repos:
        repos.boards.update(board_id, changes, now=iso_utc(now()))


def activate(
    store: RegistryUnitOfWork, schema: BoardSchema, board_id: str, *, now: Clock
) -> None:
    """The board's database is ready at the schema head, so the board takes requests."""
    update_row(
        store,
        board_id,
        {
            "status": "active",
            "schema_version": schema.version,
            "schema_revision": schema.head_revision,
        },
        now=now,
    )


def log_activity(
    board: BoardRepositories,
    actor: ActorContext,
    action: str,
    board_id: str,
    changes: Mapping[str, object] | None = None,
    *,
    new_id: Callable[[], str],
    now: Clock,
) -> None:
    board.activity.add(
        activity_entry(
            actor,
            action=action,
            entity_type="board",
            entity_id=board_id,
            changes=changes,
            entry_id=new_id(),
            timestamp=iso_utc(now()),
        )
    )
