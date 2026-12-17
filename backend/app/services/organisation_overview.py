"""The overview the organisation's roles answer a global thread from.

A global thread belongs to no project, so its roles (the agents whose role has the scope
``organisation``: Coordinator and Architect) are not told about one board or Ticket but about the
installation: every project board with its description, its open Loops (name, key, goal and stage)
and the keys that worked with it recently (``BoardWorkService``), every code repository with its
address and the boards it is linked to, and every enabled registered agent that is not one of the
roles, with its role and whether it can be asked (``AgentLine.reachable``). Names and descriptions
only: no repository content is read and no agent's address is shown. A role's answer may route the
thread to any of these names (``discussion_routes``).

``OrganisationOverviewService.read`` gathers it from the registry and each board's database;
``organisation_briefing`` is a pure function that writes it as the prompt's opening section, cut
to a fixed length, in place of ``orchestrator_briefings.board_briefing``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from ..core.errors import NotFound, ServiceUnavailable
from ..db.generated.registry import AgentsRow, BoardsRow, RoleTemplatesRow
from ..repositories.board import BoardUnitOfWork
from ..repositories.registry import RegistryUnitOfWork
from .board_work import BoardWorker
from .loops_stage import OPEN_STAGES
from .runtime import EXECUTABLE_CONNECTION_TYPES

logger = logging.getLogger("tralala.organisation")

BRIEFING_LIMIT: Final = 16_000
"""The most characters the overview takes of a prompt; what does not fit is left out and said."""

DESCRIPTION_LIMIT: Final = 300
GOAL_LIMIT: Final = 240
LOOPS_PER_BOARD: Final = 15


@dataclass(frozen=True, slots=True)
class LoopLine:
    key: str
    name: str
    goal: str
    stage: str


@dataclass(frozen=True, slots=True)
class BoardLine:
    """A project board; ``loops`` is None when its database could not be read now."""

    id: str
    name: str
    description: str
    status: str
    loops: tuple[LoopLine, ...] | None
    workers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RepositoryLine:
    id: str
    name: str
    url: str
    boards: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AgentLine:
    """An enabled registered agent that is not an organisation role; ``reachable`` when it has an
    address of its own over a transport Tralala can call, so a route to it asks it."""

    id: str
    name: str
    role: str
    reachable: bool


@dataclass(frozen=True, slots=True)
class OrganisationOverview:
    boards: tuple[BoardLine, ...]
    repositories: tuple[RepositoryLine, ...]
    window_days: int
    agents: tuple[AgentLine, ...] = ()


def _one_line(text: str, limit: int) -> str:
    """The text on one line, cut to ``limit`` characters with an ellipsis."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _board_lines(board: BoardLine) -> list[str]:
    state = "" if board.status == "active" else f", {board.status}"
    lines = [f"- Board {board.name} (board id {board.id}{state})"]
    if board.description.strip():
        lines.append(f"  About: {_one_line(board.description, DESCRIPTION_LIMIT)}")
    if board.loops is None:
        lines.append("  Open Loops: could not be read now")
    elif not board.loops:
        lines.append("  Open Loops: none")
    else:
        lines.append("  Open Loops:")
        for loop in board.loops[:LOOPS_PER_BOARD]:
            goal = _one_line(loop.goal, GOAL_LIMIT) if loop.goal.strip() else "(no goal written)"
            lines.append(f"  - {loop.key} {_one_line(loop.name, 120)} [{loop.stage}]: {goal}")
        if len(board.loops) > LOOPS_PER_BOARD:
            lines.append(f"  - and {len(board.loops) - LOOPS_PER_BOARD} more open Loops")
    workers = ", ".join(board.workers) if board.workers else "no key"
    lines.append(f"  Keys that worked here recently: {workers}")
    return lines


def _repository_lines(repository: RepositoryLine) -> list[str]:
    boards = ", ".join(repository.boards) if repository.boards else "no board"
    return [f"- {repository.name}: {repository.url} (linked to {boards})"]


def _agent_lines(agent: AgentLine) -> list[str]:
    asked = "can be asked" if agent.reachable else "cannot be asked from here"
    return [f"- {agent.name} ({agent.role}; {asked})"]


def organisation_briefing(
    overview: OrganisationOverview, title: str, *, limit: int = BRIEFING_LIMIT
) -> str:
    """What a global thread is about, as the prompt names it in place of a board or a Ticket: the
    thread's title, then the boards, their open Loops, who worked where and the repositories, at
    most ``limit`` characters. Whole lines are kept until the next one would not fit; the last
    line then says how many were left out."""
    head = [
        "Global thread: a question that belongs to no single project, asked across the "
        f"installation: {title}",
        "",
        "The installation's project boards, their open Loops and the keys that worked with each "
        f"board in the last {overview.window_days} days:",
    ]
    body: list[str] = []
    for board in overview.boards:
        body.extend(_board_lines(board))
    if not overview.boards:
        body.append("- No project board exists yet.")
    body.extend(["", "Code repositories (names and addresses only; their code is not read here):"])
    for repository in overview.repositories:
        body.extend(_repository_lines(repository))
    if not overview.repositories:
        body.append("- No repository is registered.")
    body.extend(["", "Registered agents besides the organisation's roles:"])
    for agent in overview.agents:
        body.extend(_agent_lines(agent))
    if not overview.agents:
        body.append("- No other agent is registered.")
    return _cut([*head, *body], limit)


def _cut_note(left: int) -> str:
    return f"(The overview is cut here: {left} more lines are not shown.)"


def _cut(lines: Sequence[str], limit: int) -> str:
    """The lines joined, or as many whole lines as fit with the note that says how many were
    left out; never longer than ``limit``."""
    ends: list[int] = []
    total = 0
    for index, line in enumerate(lines):
        total += len(line) + (1 if index else 0)
        ends.append(total)
    if total <= limit:
        return "\n".join(lines)
    for shown in range(len(lines) - 1, -1, -1):
        note = _cut_note(len(lines) - shown)
        size = (ends[shown - 1] + 1 if shown else 0) + len(note)
        if size <= limit:
            return "\n".join([*lines[:shown], note])
    return _cut_note(len(lines))[:limit]


class WorkWindow(Protocol):
    """What the overview uses of ``BoardWorkService``."""

    @property
    def window_days(self) -> int: ...

    def recent(self, *, days: int | None = None) -> dict[str, list[BoardWorker]]: ...


class OrganisationOverviewService:
    """Reads the overview from the registry and each project board's database."""

    def __init__(
        self, registry: RegistryUnitOfWork, boards: BoardUnitOfWork, work: WorkWindow
    ) -> None:
        self.registry = registry
        self.boards = boards
        self.work = work

    def _loops(self, board: BoardsRow) -> tuple[LoopLine, ...] | None:
        """The board's open Loops, or None when its database cannot be read now."""
        try:
            with self.boards.reader(board.id) as repos:
                rows = repos.loops.listing(
                    include_archived=False, include_completed=False, stage=None
                )
        except (NotFound, ServiceUnavailable) as error:
            logger.warning(
                "organisation_overview_board_unreadable",
                extra={"board_id": board.id, "error": type(error).__name__},
            )
            return None
        return tuple(
            LoopLine(key=row.key, name=row.name, goal=row.goal, stage=row.stage)
            for row in rows
            if row.stage in OPEN_STAGES
        )

    def read(self) -> OrganisationOverview:
        """Every project board that is not archived, by name, every repository, by name, and every
        enabled agent that is not an organisation role, by name."""
        with self.registry.reader() as repos:
            rows = [
                row
                for row in repos.boards.all()
                if row.is_global == 0 and row.status != "archived"
            ]
            repositories = repos.code_repositories.all()
            links = repos.repository_links.by_board()
            templates = {row.id: row for row in repos.role_templates.all()}
            agents = repos.agents.listing(contains=None, enabled=True)
        rows.sort(key=lambda row: (row.name.casefold(), row.id))
        names = {row.id: row.name for row in rows}
        linked: dict[str, list[str]] = {}
        for board_id, board_links in links.items():
            if board_id in names:
                for link in board_links:
                    linked.setdefault(link.repository_id, []).append(names[board_id])
        workers = self.work.recent()
        boards = tuple(
            BoardLine(
                id=row.id,
                name=row.name,
                description=row.description,
                status=row.status,
                loops=self._loops(row),
                workers=tuple(dict.fromkeys(entry["name"] for entry in workers.get(row.id, []))),
            )
            for row in rows
        )
        return OrganisationOverview(
            boards=boards,
            repositories=tuple(
                RepositoryLine(
                    id=row.id,
                    name=row.name,
                    url=row.url,
                    boards=tuple(sorted(linked.get(row.id, []))),
                )
                for row in sorted(repositories, key=lambda row: (row.name.casefold(), row.id))
            ),
            window_days=self.work.window_days,
            agents=_agent_list(agents, templates),
        )


def _agent_list(
    agents: Sequence[AgentsRow], templates: Mapping[str, RoleTemplatesRow]
) -> tuple[AgentLine, ...]:
    """The enabled agents that are not organisation roles, by name, each with its role's name and
    whether it can be asked."""
    lines: list[AgentLine] = []
    for agent in sorted(agents, key=lambda row: (row.name.casefold(), row.id)):
        template = templates.get(agent.role_template_id or "")
        if template is not None and template.scope == "organisation":
            continue
        lines.append(
            AgentLine(
                id=agent.id,
                name=agent.name,
                role=template.name if template is not None else "own role",
                reachable=bool(agent.base_url.strip())
                and agent.connection_type in EXECUTABLE_CONNECTION_TYPES,
            )
        )
    return tuple(lines)
