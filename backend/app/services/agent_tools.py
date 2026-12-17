"""One curated catalogue of what an external worker may do against a Board.

The catalogue is the single description of the worker surface. ``/mcp`` serves it as MCP tools,
and ``/llms/tools.md``, one of the documents ``/llms.txt`` links, describes every tool in text.
The browser WebMCP adapter is a separate, UI-contextual surface for a person's own browser
session; unifying it on this catalogue is deliberately left for later. Every handler calls the
same services as the REST routes, so authorization, version checks and workflow gates are exactly
the ones REST already enforces — a tool can be narrower than a scope, never wider.

Deliberately absent: board and list structure changes, planned Ticket creation, archiving and every
human decision. A worker lists the boards and finds its Ticket, agrees an intent, creates the Loop,
writes the Info while it is still speculative, writes its own analysis and RoadMap (or asks a board
agent for them), tracks and completes the Tickets and adds the follow-ups it finds outside the plan;
the board and Loop policy govern publication, and formal QA stays with a person.

The handlers live beside this module, in ``agent_tools_read``, ``agent_tools_write``,
``agent_tools_tickets``, ``agent_tools_work``, ``agent_tools_plan`` and
``agent_tools_discussions``, among others (``agent_tools_attachments`` reads a Ticket's files,
``agent_tools_board_discussions`` opens, lists, closes and reopens discussions on the board
and asks in the global threads,
``agent_tools_private_threads`` opens a private thread out of a question,
``agent_tools_decisions`` asks a person for a decision and reports it,
``agent_tools_poc_decisions`` records a POC decision or something missing from a person and lists
what the person answered), and the argument schemas
in ``agent_tools_schema``;
this module holds the catalogue and the dispatch and re-exports them.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final, Protocol

from ..core.context import ActorContext
from ..core.errors import Forbidden, NotFound
from .agent_tools_args import ToolArguments, ToolResult, text_or_none
from .agent_tools_attachments import attachment_tools, list_attachments, read_attachment
from .agent_tools_board_discussions import (
    CLOSE_DISCUSSION_RULE,
    ask_globally,
    board_discussion_tools,
    close_discussion,
    delete_discussion,
    edit_discussion,
    list_discussions,
    open_discussion,
    reopen_discussion,
    route_discussion,
)
from .agent_tools_decision_links import DECISION_LINK_RULE
from .agent_tools_decisions import ask_person, ask_person_with_input, decision_tools
from .agent_tools_discussions import OTHERS_WORDS, ask_agents, read_discussion, reply_discussion
from .agent_tools_documents import document_tools, read_document, read_loop
from .agent_tools_fasttrack import FASTTRACK_DECIDE_RULE, fasttrack_decide, fasttrack_tools
from .agent_tools_identity import identity_tools, whoami
from .agent_tools_listing import list_tickets, listing_tools, write_ticket_summaries
from .agent_tools_loops import loop_summaries, loop_tools
from .agent_tools_notes import read_notes, write_note
from .agent_tools_plan import (
    plan_tools,
    read_instructions,
    write_analysis,
    write_brief,
    write_roadmap,
)
from .agent_tools_plan_payload import map_plan_ids
from .agent_tools_poc_decisions import (
    CONFIRMATION_RULE,
    OBSTACLE_RULE,
    list_poc_decisions,
    poc_decision_tools,
    record_poc_decision,
    report_missing,
)
from .agent_tools_private_threads import (
    PRIVATE_THREAD_RULE,
    open_private_thread,
    private_thread_tools,
)
from .agent_tools_read import (
    INFORMATION_RULE,
    NOTICES_RULE,
    _read_board,
    _read_ticket,
    list_boards,
    search_tickets,
)
from .agent_tools_reference import propose_reference_material, reference_tools
from .agent_tools_reports import REPORT_RULE
from .agent_tools_schema import (
    NO_INPUT,
    AgentTool,
    ArgumentSchema,
    InputRequired,
    InputSchema,
    ToolInput,
    describe_scope,
    missing_scopes,
)
from .agent_tools_schema import object_schema as _object
from .agent_tools_schema import string_argument as _string
from .agent_tools_ticket_view import allowed_actions
from .agent_tools_tickets import comment_ticket, complete_ticket, create_ticket
from .agent_tools_work import set_ticket_wait, work_tools
from .agent_tools_write import (
    _assign_ticket,
    _create_loop,
    _move_ticket,
    _run_analysis,
    _run_roadmap,
    _write_info,
)
from .conversation_plain import (
    CONVERSATION_PLAIN_RULE,
    FOR_AI_DESCRIPTION,
    FOR_YOU_DESCRIPTION,
)
from .discussion_titles import TITLE_RULE

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from . import Services
    from .board_work import BoardWorkService
    from .discussions import DiscussionService

logger = logging.getLogger("tralala.agent_tools")

# The tools without a board_id whose answer carries the notices of every board; any other call
# without one carries those of the global board.
EVERY_BOARD_TOOLS: Final = frozenset({"whoami", "list_boards"})

_BOARD_ID = _string("Board identifier from list_boards")
_CARD_ID = _string("Ticket identifier from list_tickets or search_tickets")
_LOOP_ID = _string("Loop identifier from read_board")
_LOOP_REF = _string("Loop id or key (AN001), from loop_summaries or read_board")
_INCLUDE_PROSE: ArgumentSchema = {
    "type": "boolean",
    "description": "Also return the prose of every structured answer; defaults to false",
}
_BACKGROUND: ArgumentSchema = {
    "type": "boolean",
    "description": (
        "Run the round in the background and answer at once; read the answers with "
        "read_discussion. Defaults to false: wait for the round"
    ),
}
_DISCUSSION_ID = _string("Discussion identifier from list_discussions or ask_agents")


def _face_list(description: str) -> ArgumentSchema:
    return {"type": "array", "items": {"type": "string"}, "description": description}


def _run_arguments() -> InputSchema:
    """What run_analysis and run_roadmap take: a Loop, and optionally an agent and a wait."""
    return _object(
        {
            "board_id": _BOARD_ID,
            "loop_id": _string("Loop identifier"),
            "agent_id": _string("Optional agent to run; defaults to the Loop's choice"),
            "instructions": _string("Optional extra direction for this run"),
            "wait_seconds": {
                "type": "number",
                "minimum": 0,
                "maximum": 120,
                "description": "Poll the run for up to this long before returning",
            },
        },
        required=["board_id", "loop_id"],
    )


def tool_catalog() -> dict[str, AgentTool]:
    """The worker surface: how to find a task, read it, start one, track it and ask for advice."""
    read_instructions_tool, write_analysis_tool, write_roadmap_tool, write_brief_tool = plan_tools(
        _BOARD_ID
    )
    tools = [
        *identity_tools(),
        AgentTool(
            name="list_boards",
            description=(
                "List the project boards you may read, by name, with their status and Loop "
                "count. Start here: a board id comes from this list, never from a prompt or a "
                "guess. global_board names the board of global threads (threads that belong to no "
                "project), which is not in the list and never holds a Loop."
            ),
            scopes=("boards:read",),
            input_schema=_object(
                {
                    "query": _string("Optional text in the board's name or description"),
                    "status": _string(
                        "Optional: active, archived, maintenance, error or migration_failed"
                    ),
                    "include_archived": {
                        "type": "boolean",
                        "description": "Also list archived boards; off unless status is archived",
                    },
                }
            ),
            handler=list_boards,
        ),
        *loop_tools(_BOARD_ID),
        AgentTool(
            name="read_board",
            description=(
                "Name a board's Loops (id, key, name and stage), the people you can assign, the "
                "agents you can ask, the active_keys (enabled worker keys active on the board "
                "within the window, or on the global board across boards you may read) and "
                "reference_material: the board's current reference revision and a proposal "
                "waiting for a person. Where each Loop stands is loop_summaries."
            ),
            scopes=("boards:read", "loops:read"),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "include_completed": {
                        "type": "boolean",
                        "description": "Also list Loops that are already completed",
                    },
                },
                required=["board_id"],
            ),
            handler=_read_board,
        ),
        *reference_tools(_BOARD_ID),
        *document_tools(_BOARD_ID, _LOOP_REF),
        AgentTool(
            name="read_ticket",
            description=(
                "Read one Ticket with acceptance criteria, evidence, checklist, comments, the "
                "notes a person wrote on it (person_notes, which no key can write), its "
                "newest 50 attachments (read_attachment reads a text one), current column, "
                "version, the keys of the POC decisions recorded on it (poc_decisions), "
                "returned (why a person sent the work back from review, who and when; null "
                "unless it was) and the actions that are allowed right now. " + INFORMATION_RULE
            ),
            scopes=("cards:read",),
            input_schema=_object(
                {"board_id": _BOARD_ID, "card_id": _CARD_ID},
                required=["board_id", "card_id"],
            ),
            handler=_read_ticket,
        ),
        *attachment_tools(_BOARD_ID, _CARD_ID),
        AgentTool(
            name="search_tickets",
            description=(
                "Find Tickets by words in their title or description: in one Loop, in a board's "
                "open Loops, or across every active board. Text that is an id (a Ticket key, a "
                "Ticket's id or its first eight characters, a Loop or POC decision key) answers "
                "the Ticket that bears it first (match id), then the other Tickets that mention "
                "it in a title, description or comment (match says where), in every Loop, "
                "completed ones included. Each hit names its board, Loop, key and column; "
                "truncated says that more Tickets matched than the answer holds."
            ),
            scopes=("cards:read",),
            input_schema=_object(
                {
                    "query": _string("The words to look for, or an id such as a Ticket key"),
                    "board_id": _string("Optional: only this board"),
                    "loop_id": _string(
                        "Optional: only this Loop, by its id or its key; needs board_id"
                    ),
                    "include_completed": {
                        "type": "boolean",
                        "description": "With board_id alone: also search its completed Loops",
                    },
                    "limit": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": 100,
                        "description": "At most this many hits; 25 unless given",
                    },
                },
                required=["query"],
            ),
            handler=search_tickets,
        ),
        *listing_tools(_BOARD_ID),
        *work_tools(_BOARD_ID, _CARD_ID),
        *poc_decision_tools(_BOARD_ID, _LOOP_REF),
        AgentTool(
            name="assign_ticket",
            description=(
                "Set or clear the owner of a Ticket. Use a person id from read_board; the "
                "Ticket's current version is read for you."
            ),
            scopes=("cards:write",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "card_id": _CARD_ID,
                    "assignee_id": _string("Person id from read_board"),
                    "clear": {
                        "type": "boolean",
                        "description": "Remove the current assignee instead of setting one",
                    },
                },
                required=["board_id", "card_id"],
            ),
            handler=_assign_ticket,
        ),
        AgentTool(
            name="move_ticket",
            description=(
                "Move a Ticket to another Kanban column of its Loop. Accepts the column id or "
                "its name, and reads the Ticket version for you; omit version unless you need "
                "strict optimistic concurrency. " + REPORT_RULE
            ),
            scopes=("cards:write",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "card_id": _CARD_ID,
                    "column": _string("Target column id or name, for example \"In progress\""),
                    "position": {"type": "number", "minimum": 0},
                    "version": {"type": "number", "minimum": 1},
                },
                required=["board_id", "card_id", "column"],
            ),
            handler=_move_ticket,
        ),
        AgentTool(
            name="create_ticket",
            description=(
                "Add a Ticket, keyed <LoopKey>-UNP-<nnn>, to a Loop's first column: a follow-up "
                "you found while the Loop executes its plan, or work in a Loop without a plan. "
                "Outside a plan it never blocks the plan or the Loop's completion. In a Loop with "
                "no plan, analysis or RoadMap the first Ticket starts the fast track for a small "
                "change; a person closes that Loop once its Tickets are done. With follow_up_of, "
                "the origin Ticket gets a comment pointing "
                "at it. Asking for the same Ticket again answers the first one. Optionally give "
                "it a face for people (summary of at most 20 words, why and if_skipped in at most "
                "3 sentences each, at most 3 pros and 3 cons, 1 to 5 steps saying what changes "
                "for the person, plain text without file paths, code or ids): when any face field "
                "is given the whole face is checked and a problem is face_invalid."
            ),
            scopes=("cards:write", "comments:write"),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "loop_id": _string("Loop identifier from read_board"),
                    "title": _string("Short title of the work"),
                    "description": _string("Markdown: what was found and what is to be done"),
                    "summary": _string("Optional: what it means in at most 20 plain words"),
                    "follow_up_of": _string("Optional id of the Ticket this work came out of"),
                    "priority": _string("Optional: none, low, medium, high or urgent"),
                    "workplace": _string("Optional: codebase, outside or unknown (the default)"),
                    "waiting_for": _string(
                        "Optional: nothing (the default), decision, information, access or "
                        "third_party; a wait needs waiting_reason, and is only for a stop on the "
                        "Loop's stop list (read_loop)"
                    ),
                    "waiting_reason": _string("What the wait needs, at most 500 characters"),
                    "labels": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional area labels by the names the board has",
                    },
                    "why": _string("Optional face: why it is needed, at most 3 sentences"),
                    "if_skipped": _string(
                        "Optional face: what happens if we skip it, at most 3 sentences"
                    ),
                    "pros": _face_list("Optional face: at most 3 points for"),
                    "cons": _face_list("Optional face: at most 3 points against"),
                    "steps": _face_list(
                        "Optional face: 1 to 5 concrete steps, each saying what changes for the "
                        "person; no file paths or code symbols"
                    ),
                },
                required=["board_id", "loop_id", "title"],
            ),
            handler=create_ticket,
        ),
        AgentTool(
            name="comment_ticket",
            description=(
                "Add a comment to a Ticket, done or not, in a completed Loop too: progress, "
                "findings, a blocker, or a note on later work such as the Loop that replaced it. "
                + CONVERSATION_PLAIN_RULE
            ),
            scopes=("comments:write",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "card_id": _CARD_ID,
                    "for_ai": _string(FOR_AI_DESCRIPTION),
                    "for_you": _string(FOR_YOU_DESCRIPTION),
                },
                required=["board_id", "card_id", "for_ai", "for_you"],
            ),
            handler=comment_ticket,
        ),
        AgentTool(
            name="complete_ticket",
            description=(
                "Finish an ordinary Ticket and comment your summary and evidence. Completion "
                "moves it to a unique active Done column if present. A column named Done "
                "completes nothing. Review QA separately in the Loop. The "
                "summary is kept as a comment even when the Ticket is already done or the "
                "completion is refused (human-only, blocked), and the refusal says why. A "
                "Ticket held up only by a person's confirmation of earlier work is completed all "
                "the same and shows as done, awaiting confirmation. "
                + CONVERSATION_PLAIN_RULE
            ),
            scopes=("cards:write", "comments:write"),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "card_id": _CARD_ID,
                    "for_ai": _string(
                        "Technical completion report: what was done and how it meets the "
                        "criteria. " + FOR_AI_DESCRIPTION
                    ),
                    "for_you": _string(FOR_YOU_DESCRIPTION),
                    "evidence": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional proof, one item each: a commit, a test, a link",
                    },
                },
                required=["board_id", "card_id", "for_ai", "for_you"],
            ),
            handler=complete_ticket,
        ),
        AgentTool(
            name="create_loop",
            description=(
                "Create a Loop on a board: the place where one coherent change is planned and "
                "tracked. Columns default to the board's Loop columns."
            ),
            scopes=("loops:write",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "name": _string("Name of the change, for example \"Account enrolment\""),
                    "goal": _string("One sentence on the outcome"),
                    "columns": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional Kanban column names, in order",
                    },
                    "idempotency_key": _string(
                        "Send the same key when you retry, so a timeout cannot create a second Loop"
                    ),
                },
                required=["board_id", "name"],
            ),
            handler=_create_loop,
        ),
        AgentTool(
            name="write_info",
            description=(
                "Write the Loop's Info: requirements, constraints and the desired outcome. Allowed "
                "while the Loop is still draft or under analysis review; once planning has started "
                "the edit belongs to a signed-in person. A Loop without a plan leaves draft with "
                "its first Ticket, so its Info is a person's from then on."
            ),
            scopes=("loops:write",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "loop_id": _string("Loop identifier from read_board or create_loop"),
                    "content": _string(
                        "Markdown: what we want, what constrains us, what is out of scope"
                    ),
                    "note": _string("Optional short note recorded with the revision"),
                    "expected_revision_id": _string(
                        "Optional current Info revision id; a mismatch returns document_stale"
                    ),
                },
                required=["board_id", "loop_id", "content"],
            ),
            handler=_write_info,
        ),
        AgentTool(
            name="write_note",
            description=(
                "Add a note to a Loop's log: what belongs to the Loop and to no single Ticket, "
                "such as the baseline, the checks that passed, a merge, a deploy or what is still "
                "open. Notes are kept in order and never edited. " + CONVERSATION_PLAIN_RULE
            ),
            scopes=("loops:write",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "loop_id": _LOOP_ID,
                    "for_ai": _string(FOR_AI_DESCRIPTION),
                    "for_you": _string(FOR_YOU_DESCRIPTION),
                },
                required=["board_id", "loop_id", "for_ai", "for_you"],
            ),
            handler=write_note,
        ),
        AgentTool(
            name="read_notes",
            description=(
                "Read a Loop's notes, oldest first: the newest page, or the one before a note."
            ),
            scopes=("loops:read",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "loop_id": _LOOP_ID,
                    "limit": {"type": "number", "minimum": 1, "maximum": 200},
                    "before": _string("Optional note id; the answer's older value"),
                },
                required=["board_id", "loop_id"],
            ),
            handler=read_notes,
        ),
        AgentTool(
            name="run_analysis",
            description=(
                "Ask a board agent for the Analysis candidate of a Loop that has Info. Returns the "
                "generation run and analysis state. Check read_loop for the approval policy."
            ),
            scopes=("loops:generate",),
            input_schema=_run_arguments(),
            handler=_run_analysis,
        ),
        read_instructions_tool,
        write_analysis_tool,
        AgentTool(
            name="run_roadmap",
            description=(
                "Ask a board agent for a RoadMap after analysis approval or when autopilot "
                "allows planning. A valid RoadMap publishes automatically under analysis_gate "
                "or autopilot on Fasttrack boards."
            ),
            scopes=("loops:generate",),
            input_schema=_run_arguments(),
            handler=_run_roadmap,
        ),
        write_roadmap_tool,
        write_brief_tool,
        *decision_tools(_BOARD_ID),
        *fasttrack_tools(_BOARD_ID),
        AgentTool(
            name="ask_agents",
            description=(
                "Ask the local agents a question about one Ticket, or without card_id about the "
                "board itself under a title, and read their answers: each agent's position (yes, "
                "yes_with_conditions, no, unclear) with its recommendation, reasons and "
                "conditions, and Tralala's synthesis of the round. With background the round runs "
                "in the background and the answer comes at once with the discussion_id; read the "
                "answers later with read_discussion. They read and advise; they never change the "
                "Ticket, and a person decides. "
                + CONVERSATION_PLAIN_RULE
                + " "
                + OTHERS_WORDS
            ),
            scopes=("discussions:write",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "card_id": _string(
                        "Optional Ticket identifier from list_tickets or search_tickets; without "
                        "it the question is a discussion on the board and needs title"
                    ),
                    "title": _string(
                        TITLE_RULE + "; required without card_id. On a Ticket it may be left "
                        "out, and only its length counts"
                    ),
                    "for_ai": _string(FOR_AI_DESCRIPTION),
                    "for_you": _string(FOR_YOU_DESCRIPTION),
                    "agent_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Ask only these agents; omit to ask every agent on the board"
                        ),
                    },
                    "rounds": {"type": "number", "minimum": 1, "maximum": 4},
                    "background": _BACKGROUND,
                    "include_prose": _INCLUDE_PROSE,
                },
                required=["board_id", "for_ai", "for_you"],
            ),
            handler=ask_agents,
        ),
        AgentTool(
            name="read_discussion",
            description=(
                "Read one discussion thread: its title, state (open or closed) and when it was "
                "closed, how many messages anyone but the opener wrote (reply_count) and who "
                "wrote the newest (last_reply_by: name and type, null before any), Tralala's "
                "synthesis of the newest round (a suggestion, never a decision), each agent's "
                "current position and the messages with their structured answers, each saying "
                "whether it came after the close (after_closed), when it was last edited "
                "(edited_at, null if never) and which Ticket it points at (ref_ticket); a deleted "
                "message is gone. It says whether the thread is private (private); a private one "
                "names the question it came out of (question: id and title) and its members by "
                "kind and name, and a question on the board lists the private threads out of it "
                "that you take part in (private_threads). Reading marks the thread read for you. "
                "Use it after ask_agents, or before replying. " + NOTICES_RULE + " " + OTHERS_WORDS
            ),
            scopes=("discussions:read",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "discussion_id": _DISCUSSION_ID,
                    "include_prose": _INCLUDE_PROSE,
                },
                required=["board_id", "discussion_id"],
            ),
            handler=read_discussion,
        ),
        AgentTool(
            name="reply_discussion",
            description=(
                "Post a message in an existing thread, a closed one too (marked as after the "
                "close). In a thread on a Ticket that has local agents and is neither closed nor "
                "decided the agents answer it in one round unless run is false; in a discussion "
                "on the board only when run is true. A thread without local agents, or a closed "
                "or decided one, never runs a round: the message is kept and run_skipped says "
                "why. This is how a question becomes a conversation. In a global thread routed "
                "to project boards a key that works with none of them is refused with 403 "
                "routed_elsewhere, which names the boards. "
                + CONVERSATION_PLAIN_RULE
                + " "
                + OTHERS_WORDS
            ),
            scopes=("discussions:write",),
            input_schema=_object(
                {
                    "board_id": _BOARD_ID,
                    "discussion_id": _DISCUSSION_ID,
                    "for_ai": _string(FOR_AI_DESCRIPTION),
                    "for_you": _string(FOR_YOU_DESCRIPTION),
                    "parent_message_id": _string("Optional message being answered"),
                    "ticket": _string("Optional Ticket id or key on the board it points at"),
                    "run": {
                        "type": "boolean",
                        "description": (
                            "Start one answering round of the local agents; defaults to true in a "
                            "thread on a Ticket and to false in a discussion on the board"
                        ),
                    },
                    "background": _BACKGROUND,
                    "include_prose": _INCLUDE_PROSE,
                },
                required=["board_id", "discussion_id", "for_ai", "for_you"],
            ),
            handler=reply_discussion,
        ),
        *board_discussion_tools(_BOARD_ID),
        *private_thread_tools(_BOARD_ID),
    ]
    return {tool.name: tool for tool in tools}


def _runnable(name: str, actor: ActorContext) -> AgentTool:
    """The catalogue entry, or ``NotFound``; ``Forbidden`` for a scope the actor lacks, raised
    before any handler runs, so a tool never becomes an implicit privilege escalation."""
    tool = tool_catalog().get(name)
    if tool is None:
        raise NotFound("Unknown tool", code="unknown_tool", details={"tool": name})
    missing = missing_scopes(tool, actor)
    if missing:
        raise Forbidden(
            "Missing required scope: " + ", ".join(missing),
            details={"required_scopes": list(missing)},
        )
    return tool


def run_tool(
    services: Services, actor: ActorContext, name: str, args: ToolArguments
) -> ToolResult:
    """Run one catalogue entry as the calling actor; a call that names a board is remembered as
    the key's work there (``note_board_work``), and its answer carries the notices that wait for
    the actor (``with_notices``)."""
    tool = _runnable(name, actor)
    arguments = args or {}
    result = tool.handler(services, actor, arguments)
    note_board_work(services, actor, name, arguments)
    return with_notices(services, actor, name, arguments, result)


def run_tool_with_input(
    services: Services,
    actor: ActorContext,
    name: str,
    args: ToolArguments,
    given: ToolInput,
) -> ToolResult | InputRequired:
    """Run one catalogue entry with what its MCP 2026-07-28 call brought (``given``): a tool
    that asks for input (``AgentTool.asks``, only ``ask_person``) is handed it and may answer
    ``InputRequired``; any other tool runs as ``run_tool`` runs it. A complete answer carries the
    notices as every tool's does (``answer_with_notices``), and the call is remembered as
    ``run_tool`` remembers it (``note_board_work``)."""
    tool = _runnable(name, actor)
    arguments = args or {}
    if tool.asks is None:
        answer: ToolResult | InputRequired = tool.handler(services, actor, arguments)
    else:
        answer = tool.asks(services, actor, arguments, given)
    note_board_work(services, actor, name, arguments)
    return answer_with_notices(services, actor, name, arguments, answer)


def answer_with_notices(
    services: NoticeReading,
    actor: ActorContext,
    name: str,
    args: ToolArguments,
    answer: ToolResult | InputRequired,
) -> ToolResult | InputRequired:
    """A complete answer with its notices (``with_notices``); a question for the client
    (``InputRequired``) has no content to carry them, and the answer to the repeated call does."""
    if isinstance(answer, InputRequired):
        return answer
    return with_notices(services, actor, name, args, answer)


class WorkRecording(Protocol):
    """What ``note_board_work`` uses of the composition root."""

    @property
    def board_work(self) -> BoardWorkService: ...


def note_board_work(
    services: WorkRecording, actor: ActorContext, name: str, args: ToolArguments
) -> None:
    """Remember that the key worked with the board its call named (``BoardWorkService.record``:
    at most once a minute per key and board, never the global board). Only a call that came
    through a key and names a ``board_id`` is remembered, after its handler answered. A failure
    to write never fails the tool: it is logged with the error's type."""
    board_id = text_or_none(args.get("board_id"))
    if board_id is None or actor.credential_id is None:
        return
    try:
        services.board_work.record(actor_id=actor.actor_id, board_id=board_id)
    except Exception as error:  # noqa: BLE001 - remembering the work never fails the tool
        logger.warning(
            "tool_board_work_failed",
            extra={"tool": name, "board_id": board_id, "error": type(error).__name__},
        )


class NoticeReading(Protocol):
    """What ``with_notices`` uses of the composition root."""

    @property
    def discussion(self) -> DiscussionService: ...


def with_notices(
    services: NoticeReading,
    actor: ActorContext,
    name: str,
    args: ToolArguments,
    result: ToolResult,
) -> ToolResult:
    """The tool's answer with ``notices`` when a discussion waits for the actor (NOTICES_RULE),
    otherwise the answer untouched. The boards read are the call's ``board_id`` and the global
    board, which holds the threads of no project; without one only ``EVERY_BOARD_TOOLS`` read
    every board, for a key that may list them, and any other call reads the global board alone.
    It needs ``discussions:read``. Reading notices never fails the tool: a failure is logged and
    the answer goes out without them."""
    if not actor.has_scope("discussions:read"):
        return result
    board_id = text_or_none(args.get("board_id"))
    every_board = name in EVERY_BOARD_TOOLS and actor.has_scope("boards:read")
    try:
        if board_id is None and not every_board:
            found = services.discussion.global_notices(actor)
        else:
            found = services.discussion.notices(actor, board_id)
    except Exception as error:  # noqa: BLE001 - a notice is a courtesy and never fails the tool
        logger.warning(
            "tool_notices_failed",
            extra={"tool": name, "board_id": board_id, "error": type(error).__name__},
        )
        return result
    if found is None:
        return result
    return {**result, "notices": found}


__all__ = [
    "CLOSE_DISCUSSION_RULE",
    "CONFIRMATION_RULE",
    "CONVERSATION_PLAIN_RULE",
    "DECISION_LINK_RULE",
    "EVERY_BOARD_TOOLS",
    "FASTTRACK_DECIDE_RULE",
    "FOR_AI_DESCRIPTION",
    "FOR_YOU_DESCRIPTION",
    "INFORMATION_RULE",
    "NOTICES_RULE",
    "NO_INPUT",
    "OBSTACLE_RULE",
    "PRIVATE_THREAD_RULE",
    "REPORT_RULE",
    "AgentTool",
    "ArgumentSchema",
    "InputRequired",
    "InputSchema",
    "NoticeReading",
    "ToolArguments",
    "ToolInput",
    "ToolResult",
    "WorkRecording",
    "_assign_ticket",
    "_create_loop",
    "_move_ticket",
    "_read_board",
    "_read_ticket",
    "_run_analysis",
    "_run_roadmap",
    "_write_info",
    "allowed_actions",
    "answer_with_notices",
    "ask_agents",
    "ask_globally",
    "ask_person",
    "ask_person_with_input",
    "close_discussion",
    "comment_ticket",
    "complete_ticket",
    "create_ticket",
    "delete_discussion",
    "describe_scope",
    "edit_discussion",
    "fasttrack_decide",
    "list_attachments",
    "list_boards",
    "list_discussions",
    "list_poc_decisions",
    "list_tickets",
    "loop_summaries",
    "map_plan_ids",
    "missing_scopes",
    "note_board_work",
    "open_discussion",
    "open_private_thread",
    "propose_reference_material",
    "read_attachment",
    "read_discussion",
    "read_document",
    "read_instructions",
    "read_loop",
    "read_notes",
    "record_poc_decision",
    "reopen_discussion",
    "reply_discussion",
    "report_missing",
    "route_discussion",
    "run_tool",
    "run_tool_with_input",
    "search_tickets",
    "set_ticket_wait",
    "tool_catalog",
    "whoami",
    "with_notices",
    "write_analysis",
    "write_brief",
    "write_note",
    "write_roadmap",
    "write_ticket_summaries",
]
