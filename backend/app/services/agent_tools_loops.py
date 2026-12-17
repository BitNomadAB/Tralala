"""``loop_summaries``: where each Loop of a board stands and what it waits for, one row a Loop.

A row is computed from what the Loop already records (its stage, its documents' states, its
Tickets' readiness and the columns' counts), never written by anyone, so it is never older than
the Loop. ``next`` says in one sentence what has to happen now and ``waiting_on`` who it waits
for: a ``person`` (a decision only a signed-in person may make, an answer a Ticket waits for, or a
Ticket that is a person's task), an ``agent`` (a document a worker key or a board agent can write:
asking Tralala's agent for an analysis is decision support), ``anyone`` or ``nobody`` (a Loop that
is finished). Delivery never waits on an agent: a person owns every Ticket, and a ready one is
``anyone``'s to take. The Tickets count by state: ready, needs input, blocked, completed, and
``needs_person``. The documents, the Tickets and the notes themselves are read with ``read_loop``,
``list_tickets`` and ``read_document``. ``poc_decisions`` counts the Loop's POC decisions and what
is missing from a person (``poc_decision_rules.poc_counts``), read for the whole board at once.

Beside the rows, ``unreported`` names the Tickets on the board the calling key took and has not
reported on since (``CardService.unreported``), whatever the stage asked for, and ``next_step`` then
asks for those reports first; it is empty for a person.

When the next step is a person's decision, ``person_action`` names it (``person_action``, which
the web words) and ``can_quick_close`` says whether that decision may close the Loop at once, with
no QA, as the server accepts it (``can_quick_close``). The row's ``decision_link`` is the address
where the person takes it (``loop_decision_link``, which ``read_loop`` answers too): approving the
analysis or the RoadMap under review (a RoadMap handed in while the Loop is still in ``planning``
included), accepting the implementation once every Ticket is done (a Loop without a plan closes
in that one decision) and accepting or rejecting the result in QA. It is null for
everything else, a Ticket that waits for a person included: ``read_ticket`` links that one.

A draft is offered both paths: a plan, or a first Ticket that starts the Loop without one. A Loop
without a plan whose Tickets are all done waits for the person who closes it in one decision.

The rules behind ``next``, ``waiting_on``, ``person_action``, ``can_quick_close`` and
``decision_link`` live in ``agent_tools_loop_next``; a row is built here (``loop_row``). The handler
is public and typed on the attributes of the composition root it uses, so a unit test runs it with
the real services on the typed fakes. Its catalogue entry is built here too
(``loop_tools``) and placed by ``agent_tools.tool_catalog``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, Protocol, TypedDict

from ..core.context import ActorContext
from ..core.errors import ValidationFailure
from ..repositories.poc_decisions import PocDecisionMark
from ..schemas.loops import DOCUMENT_KINDS, LOOP_STAGES
from .agent_tools_args import ToolArguments, ToolResult, required_text, text_or_none
from .agent_tools_loop_next import (
    ALL_DONE,
    ALL_DONE_WITHOUT_PLAN,
    FINISHED_STAGES,
    PersonAction,
    WaitingOn,
    can_quick_close,
    loop_decision_link,
    next_step,
    person_action,
    ticket_counts,
)
from .agent_tools_reports import UnreportedRow, report_first, unreported_rows
from .agent_tools_schema import AgentTool, ArgumentSchema, object_schema, string_argument
from .poc_decision_rules import PocCounts, loop_progress, poc_counts

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from ..core.config import Settings
    from .cards import CardService
    from .lists import ListEntry, ListService
    from .loops import LoopEntry, LoopService
    from .plan_views import SummaryReadiness
    from .poc_decisions import PocDecisionService


GOAL_CHARS: Final = 280
"""The most of a Loop's goal a row shows; read_loop shows the whole goal."""


class LoopSummarising(Protocol):
    """What ``loop_summaries`` uses of the composition root."""

    @property
    def loop(self) -> LoopService: ...

    @property
    def list(self) -> ListService: ...

    @property
    def card(self) -> CardService: ...

    @property
    def settings(self) -> Settings: ...

    @property
    def poc_decisions(self) -> PocDecisionService: ...


class LoopTicketCounts(TypedDict):
    """A Loop's Tickets as its summary row answers them: by state (``TicketCounts``) and, under
    ``by_column``, each column's name with how many cards it holds."""

    ready: int
    needs_input: int
    blocked: int
    not_done: int
    completed: int
    total: int
    needs_person: int
    awaiting_confirmation: int
    by_column: dict[str, int]


class LoopSummaryRow(TypedDict):
    """One Loop as ``loop_summaries`` answers it (``loop_row``): the fields ``LoopSummaryOut``
    declares, each built here, never a row copied whole."""

    id: str
    key: str
    name: str
    goal: str
    stage: str
    execution_policy: str
    without_plan: bool
    next: str
    waiting_on: WaitingOn
    decision_link: str | None
    person_action: PersonAction | None
    can_quick_close: bool
    execution_allowed: bool
    tickets: LoopTicketCounts
    documents: dict[str, str]
    poc_decisions: PocCounts


class LoopSummariesEntry(TypedDict):
    """``loop_summaries``' answer, which ``GET /boards/{id}/loop-summaries`` answers too: the
    fields ``LoopSummariesOut`` declares."""

    board_id: str
    workflow_mode: str
    default_execution_policy: str
    loops: list[LoopSummaryRow]
    count: int
    unreported: list[UnreportedRow]
    next_step: str


def _document(entry: LoopEntry, kind: str) -> str:
    """A document's state and current revision in a few words, e.g. ``approved r12``."""
    document = entry["documents"][kind]
    current = document["current"]
    return (
        document["state"]
        if current is None
        else f"{document['state']} r{current['revision_number']}"
    )


def _goal(goal: str) -> str:
    text = " ".join(goal.split())
    return text if len(text) <= GOAL_CHARS else text[: GOAL_CHARS - 1].rstrip() + "…"


def poc_summary(marks: Sequence[PocDecisionMark], readiness: SummaryReadiness) -> PocCounts:
    """A Loop's POC decisions and what is missing from a person, counted against its progress,
    as ``loop_summaries`` and ``read_loop`` both answer them."""
    return poc_counts(marks, loop_progress(readiness, readiness["unplanned"]))


def _count(count: int, one: str, many: str) -> str:
    return f"1 {one}" if count == 1 else f"{count} {many}"


def review_waiting(open_count: int, missing_open: int) -> str:
    """The sentence ``next`` adds once every Ticket is done while records wait for a person's
    review, or "" when none does."""
    decisions = open_count - missing_open
    parts = [
        *([_count(decisions, "POC decision", "POC decisions")] if decisions else []),
        *(
            [_count(missing_open, "report of something missing", "reports of something missing")]
            if missing_open
            else []
        ),
    ]
    if not parts:
        return ""
    verb = "waits" if open_count == 1 else "wait"
    return f"{' and '.join(parts)} {verb} for the person's review."


def loop_row(
    entry: LoopEntry,
    readiness: SummaryReadiness,
    columns: list[ListEntry],
    *,
    public_url: str | None,
    workflow_mode: str,
    board_active: bool,
    poc_marks: Sequence[PocDecisionMark] = (),
) -> LoopSummaryRow:
    """One Loop as ``loop_summaries`` shows it; ``poc_marks`` are the Loop's POC decisions and
    what is missing from a person, counted against the Loop's progress. ``workflow_mode`` and
    ``board_active`` are its board's, which decide whether a quick close is open
    (``can_quick_close``). Once every Ticket is done
    (``ALL_DONE``, ``ALL_DONE_WITHOUT_PLAN``), ``next`` also says how many of them wait for the
    person's review (``review_waiting``); the decision link stays the implementation's."""
    counts = ticket_counts(readiness)
    sentence, waiting_on = next_step(entry, readiness, counts)
    poc = poc_summary(poc_marks, readiness)
    if sentence in (ALL_DONE, ALL_DONE_WITHOUT_PLAN):
        waiting = review_waiting(poc["open"], poc["missing_open"])
        sentence = f"{sentence} {waiting}" if waiting else sentence
    return {
        "id": entry["id"],
        "key": entry["key"],
        "name": entry["name"],
        "goal": _goal(entry["goal"]),
        "stage": entry["stage"],
        "execution_policy": entry["execution_policy"],
        "without_plan": entry["without_plan"],
        "next": sentence,
        "waiting_on": waiting_on,
        "decision_link": loop_decision_link(entry, readiness, public_url=public_url),
        "person_action": person_action(entry, readiness, counts),
        "can_quick_close": can_quick_close(
            entry, readiness, counts, workflow_mode=workflow_mode, board_active=board_active
        ),
        "execution_allowed": readiness["execution_allowed"],
        "tickets": {
            "ready": counts.ready,
            "needs_input": counts.needs_input,
            "blocked": counts.blocked,
            "not_done": counts.not_done,
            "completed": counts.completed,
            "total": counts.total,
            "needs_person": counts.needs_person,
            "awaiting_confirmation": counts.awaiting_confirmation,
            "by_column": {column["name"]: column["card_count"] for column in columns},
        },
        "documents": {kind: _document(entry, kind) for kind in DOCUMENT_KINDS},
        "poc_decisions": poc,
    }


def loop_summaries(
    services: LoopSummarising, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    """The tool's handler: ``loop_summary_answer`` as a worker tool answers it."""
    return dict(loop_summary_answer(services, actor, args))


def loop_summary_answer(
    services: LoopSummarising, actor: ActorContext, args: ToolArguments
) -> LoopSummariesEntry:
    """Where each Loop of the board stands, one row a Loop, as the tool and the board route
    answer it."""
    actor.require("loops:read")
    board_id = required_text(args, "board_id")
    stage = text_or_none(args.get("stage"))
    if stage is not None and stage not in LOOP_STAGES:
        raise ValidationFailure(
            "stage must be one of " + ", ".join(LOOP_STAGES),
            details={"argument": "stage", "allowed": list(LOOP_STAGES)},
        )
    include_completed = args.get("include_completed") is True or stage in FINISHED_STAGES
    loops = services.loop.list(board_id, include_completed=include_completed, stage=stage)
    public_url = services.settings.public_url
    marks = services.poc_decisions.board_marks(actor, board_id, [entry["id"] for entry in loops])
    workflow_mode, default_execution_policy = services.loop.board_policy(board_id)
    board_active = services.loop.board_active(board_id)
    rows = [
        loop_row(
            entry,
            services.loop.readiness(board_id, loop_id=entry["id"]),
            services.list.list(board_id, loop_id=entry["id"]),
            public_url=public_url,
            workflow_mode=workflow_mode,
            board_active=board_active,
            poc_marks=marks.get(entry["id"], ()),
        )
        for entry in loops
    ]
    unreported = unreported_rows(services.card.unreported(board_id, actor))
    return {
        "board_id": board_id,
        "workflow_mode": workflow_mode,
        "default_execution_policy": default_execution_policy,
        "loops": rows,
        "count": len(rows),
        "unreported": unreported,
        "next_step": report_first(
            unreported,
            "list_tickets with a loop_id (or key) lists its Tickets, narrowed by column, "
            "assignee me, state or needs_person; read_loop gives one Loop's documents, Phases "
            "and notes.",
        ),
    }


def loop_tools(board_id: ArgumentSchema) -> list[AgentTool]:
    """The catalogue entry of the Loop summaries."""
    return [
        AgentTool(
            name="loop_summaries",
            description=(
                "Say where each Loop of a board stands, one row a Loop: its goal and stage, what "
                "has to happen next and who it waits for (a person, an agent for a document, "
                "anyone or nobody), its Tickets by state (ready, needs_input, blocked, not_done, "
                "completed, total, needs_person) and by column, and each document's state. "
                "person_action names the decision a person takes next (approve_analysis, "
                "approve_roadmap, clear_wait, confirm_ticket, accept_work, close_loop, review_qa) "
                "or is null; can_quick_close is true when that decision closes the Loop at once, "
                "with no QA. Open "
                "Loops unless include_completed is true. unreported names the Tickets on the "
                "board this key took and has not reported on yet. without_plan is true for a "
                "Loop that runs its Tickets without a plan, which a person closes in one decision. "
                "poc_decisions counts its POC decisions and what is missing from a person (open, "
                "built_on_open, missing_open, due for review, answered); list_poc_decisions "
                "lists them."
            ),
            scopes=("loops:read",),
            input_schema=object_schema(
                {
                    "board_id": board_id,
                    "stage": string_argument("Optional: only Loops in this stage"),
                    "include_completed": {
                        "type": "boolean",
                        "description": "Also completed and cancelled Loops",
                    },
                },
                required=["board_id"],
            ),
            handler=loop_summaries,
        ),
    ]


__all__ = [
    "GOAL_CHARS",
    "LoopSummariesEntry",
    "LoopSummarising",
    "LoopSummaryRow",
    "LoopTicketCounts",
    "loop_row",
    "loop_summaries",
    "loop_summary_answer",
    "loop_tools",
    "poc_summary",
    "review_waiting",
]
