"""What ``BoardService`` needs from the services beside it: the dashboard counters, a board's agents
and repositories, and the template a new board starts from."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from ..schemas.boards import RepositoryPaths
from .boards_registry import Counts
from .templates import TemplateEntry


class BoardCounters(Protocol):
    """The dashboard counters (``BoardStatsCache``)."""

    def counts(self, board_id: str) -> Counts: ...

    def counts_for(self, board_ids: list[str]) -> dict[str, Counts]: ...


class AgentSelection(Protocol):
    """What BoardService needs from AgentService: a board's agents, checked and replaced."""

    def validate_ids(self, agent_ids: list[str], *, global_board: bool = False) -> None: ...

    def set_board_agents(self, board_id: str, agent_ids: list[str]) -> None: ...

    def agent_ids(self, board_id: str) -> list[str]: ...

    def agent_ids_for_boards(self) -> dict[str, list[str]]: ...


class RepositorySelection(Protocol):
    """What BoardService needs from RepositoryService: a board's repositories and their globs,
    checked and replaced."""

    def validate_ids(
        self, repository_ids: list[str], paths: Mapping[str, RepositoryPaths] | None = None
    ) -> None: ...

    def set_board_links(
        self,
        board_id: str,
        repository_ids: list[str],
        paths: Mapping[str, RepositoryPaths] | None = None,
    ) -> None: ...


class TemplateResolver(Protocol):
    """What BoardService needs from TemplateService: the template a new board starts from."""

    def resolve(self, template_id: str) -> TemplateEntry: ...
