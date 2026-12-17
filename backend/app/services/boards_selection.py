"""A board's selected repositories, with their globs, and agents: checked before the board is
written and replaced after it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..db.generated.registry import BoardsRow
from ..schemas.boards import BoardCreate, BoardUpdate, RepositoryPaths
from .boards_collaborators import AgentSelection, RepositorySelection


@dataclass(frozen=True, slots=True)
class Selection:
    """What an update selects; None keeps what the board has."""

    repository_ids: list[str] | None
    agent_ids: list[str] | None
    paths: Mapping[str, RepositoryPaths] | None


def check_new_selection(
    repositories: RepositorySelection, agents: AgentSelection, payload: BoardCreate
) -> None:
    if payload.repository_ids or payload.repository_paths:
        repositories.validate_ids(list(payload.repository_ids), payload.repository_paths)
    if payload.agent_ids:
        agents.validate_ids(list(payload.agent_ids))


def link_new_selection(
    repositories: RepositorySelection,
    agents: AgentSelection,
    board_id: str,
    payload: BoardCreate,
) -> None:
    if payload.repository_ids:
        repositories.set_board_links(board_id, payload.repository_ids, payload.repository_paths)
    if payload.agent_ids:
        agents.set_board_agents(board_id, payload.agent_ids)


def checked_selection(
    repositories: RepositorySelection,
    agents: AgentSelection,
    row: BoardsRow,
    payload: BoardUpdate,
    repository_ids: list[str] | None,
) -> Selection:
    """The selection an update makes, checked: ``repository_ids`` are the request's, or the
    board's own when the request changes only the globs."""
    paths = payload.repository_paths
    if repository_ids is not None:
        repositories.validate_ids(list(repository_ids), paths)
    agent_ids = payload.agent_ids
    if agent_ids is not None:
        agents.validate_ids(list(agent_ids), global_board=row.is_global == 1)
    return Selection(repository_ids, agent_ids, paths)


def relink(
    repositories: RepositorySelection,
    agents: AgentSelection,
    board_id: str,
    selection: Selection,
) -> None:
    if selection.repository_ids is not None:
        repositories.set_board_links(board_id, list(selection.repository_ids), selection.paths)
    if selection.agent_ids is not None:
        agents.set_board_agents(board_id, list(selection.agent_ids))
