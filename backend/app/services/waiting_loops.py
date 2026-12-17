"""What waits for a person across the boards: the Loops whose next step is a person's decision, and
those whose POC decisions or missing things call a person, with each board's open Loops counted.

The rule is ``loop_summaries``': each Loop's row is ``agent_tools_loops.loop_row`` and its action
the row's ``person_action``, so the dashboard and a worker read one answer. Only the boards in use
are read (``active``, the only status a decision is taken in): an archived board is read-only, so
nothing waits there, as the discussion inbox and the reference proposals leave it out. The global
board holds no project and is left out too. A board is chosen from the registry before its database
is opened, and its database is opened once, with the same statements however many Loops it holds
(``_read_board``): the Loops, their facts and every Loop's plan, Tickets, columns and POC decisions
for the whole board at once. A board whose database cannot be read now is named in ``unreadable``
and counts nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal, Protocol, TypedDict

from ..core.context import ActorContext
from ..core.errors import NotFound, ServiceUnavailable
from ..db.generated.board import LoopsRow
from ..db.generated.registry import BoardsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.poc_decisions import PocDecisionMark
from ..repositories.registry import RegistryUnitOfWork
from .agent_tools_loop_next import PersonAction, review_calls
from .agent_tools_loops import LoopSummaryRow, loop_row
from .boards_settings import board_workflow_mode
from .lists import ListEntry, ListService
from .loop_plans import loop_phase_views, plan_readiness
from .loops import LoopEntry
from .loops_views import LoopFacts, board_loop_facts, loop_entry
from .plan_views import SummaryReadiness, unplanned_of

type WaitingAction = PersonAction | Literal["review_decisions"]


class WaitingLoop(TypedDict):
    """A Loop that waits for a person: ``kind`` ``next`` for its next step (``action`` names the
    decision), ``poc`` for its POC decisions or something missing (``review_decisions``)."""

    board_id: str
    board_name: str
    workflow_mode: str
    kind: Literal["next", "poc"]
    action: WaitingAction
    loop: LoopSummaryRow


class BoardLoops(TypedDict):
    """A board in use: its open Loops, and how many of them wait for a person's decision."""

    board_id: str
    open: int
    waiting: int


class WaitingLoops(TypedDict):
    items: list[WaitingLoop]
    total: int
    boards: list[BoardLoops]
    unreadable: list[str]


class PublicAddress(Protocol):
    """What the service reads of the settings: the address a decision link is built on."""

    @property
    def public_url(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class LoopRead:
    """One open Loop as its board's one reader read it."""

    entry: LoopEntry
    readiness: SummaryReadiness
    columns: list[ListEntry]
    marks: list[PocDecisionMark]


def _grouped[Row](rows: Iterable[Row], loop_of: Callable[[Row], str]) -> dict[str, list[Row]]:
    found: dict[str, list[Row]] = {}
    for row in rows:
        found.setdefault(loop_of(row), []).append(row)
    return found


def _read_board(repos: BoardRepositories, board_id: str) -> list[LoopRead]:
    """The board's open Loops with what their summaries read, each kind of row read once for every
    Loop of the board: a fixed number of statements, never one per Loop or per Ticket."""
    loops = repos.loops.listing(include_archived=False, include_completed=False, stage=None)
    if not loops:
        return []
    ids = [loop.id for loop in loops]
    facts = board_loop_facts(repos)
    plans = repos.plans.active_by_loop()
    phases = _grouped(repos.phases.of_active_plans(ids), lambda row: row.loop_id)
    items = _grouped(repos.plan_items.active_with_cards_of_loops(ids), lambda row: row.item.loop_id)
    edges = _grouped(repos.dependencies.for_loops(ids), lambda row: row.loop_id)
    manual = _grouped(repos.cards.manual_of_loops(ids), lambda row: row.loop_id)
    lists = _grouped(repos.lists.active_for_loops(ids), lambda row: row.loop_id)
    counts = repos.lists.active_card_counts_for_loops(ids)
    marks = _grouped(repos.poc_decisions.marks(ids), lambda mark: mark.loop_id)

    def readiness(loop: LoopsRow) -> SummaryReadiness:
        views = None
        if loop.id in plans:
            views = loop_phase_views(
                loop, phases.get(loop.id, []), items.get(loop.id, []), edges.get(loop.id, [])
            )
        return {
            **plan_readiness(loop, views),
            "unplanned": unplanned_of(loop, manual.get(loop.id, [])),
        }

    return [
        LoopRead(
            entry=loop_entry(board_id, loop, facts.get(loop.id, LoopFacts())),
            readiness=readiness(loop),
            columns=[
                ListService.serialize(board_id, row, counts.get(row.id, 0))
                for row in lists.get(loop.id, [])
            ],
            marks=marks.get(loop.id, []),
        )
        for loop in loops
    ]


def _waiting(
    board: BoardsRow,
    mode: str,
    kind: Literal["next", "poc"],
    action: WaitingAction,
    summary: LoopSummaryRow,
) -> WaitingLoop:
    return {
        "board_id": board.id,
        "board_name": board.name,
        "workflow_mode": mode,
        "kind": kind,
        "action": action,
        "loop": summary,
    }


def board_rows(
    board: BoardsRow, loops: list[LoopRead], *, public_url: str | None
) -> tuple[list[WaitingLoop], BoardLoops]:
    """A board's rows that wait for a person, in the order of its Loops (a Loop's next step
    before its POC decisions), and its count of open Loops and of those a person decides."""
    mode = board_workflow_mode(board)
    rows: list[WaitingLoop] = []
    deciding = 0
    for read in loops:
        # Only boards in use are read, so every one of them takes decisions.
        summary = loop_row(
            read.entry,
            read.readiness,
            read.columns,
            public_url=public_url,
            workflow_mode=mode,
            board_active=True,
            poc_marks=read.marks,
        )
        action = summary["person_action"]
        if action is not None:
            deciding += 1
            rows.append(_waiting(board, mode, "next", action, summary))
        if review_calls(summary["poc_decisions"], workflow_mode=mode):
            rows.append(_waiting(board, mode, "poc", "review_decisions", summary))
    return rows, {"board_id": board.id, "open": len(loops), "waiting": deciding}


class WaitingLoopService:
    """The Loops that wait for a person across the boards in use."""

    def __init__(
        self, settings: PublicAddress, registry: RegistryUnitOfWork, store: BoardUnitOfWork
    ) -> None:
        self.settings = settings
        self.registry = registry
        self.store = store

    def waiting(self, actor: ActorContext) -> WaitingLoops:
        """Every board in use, most recently changed first, each with its rows that wait for a
        person (``board_rows``). It names the boards and reads their Loops, so it needs
        ``boards:read`` and ``loops:read``."""
        actor.require("boards:read")
        actor.require("loops:read")
        with self.registry.reader() as repos:
            boards = [row for row in repos.boards.with_status("active") if not row.is_global]
        boards.sort(key=lambda row: row.id)
        boards.sort(key=lambda row: row.updated_at, reverse=True)
        public_url = self.settings.public_url
        items: list[WaitingLoop] = []
        counted: list[BoardLoops] = []
        unreadable: list[str] = []
        for board in boards:
            try:
                with self.store.reader(board.id) as repos:
                    loops = _read_board(repos, board.id)
            except (NotFound, ServiceUnavailable):
                unreadable.append(board.id)
                continue
            rows, count = board_rows(board, loops, public_url=public_url)
            items.extend(rows)
            counted.append(count)
        return {"items": items, "total": len(items), "boards": counted, "unreadable": unreadable}


__all__ = [
    "BoardLoops",
    "WaitingAction",
    "WaitingLoop",
    "WaitingLoopService",
    "WaitingLoops",
    "board_rows",
]
