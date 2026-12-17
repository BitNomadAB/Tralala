"""MCP transport for the worker tool catalogue, plus the plain-text bootstrap.

`/mcp` speaks two MCP revisions on the one address, 2026-07-28 and 2025-06-18, over the
Streamable HTTP transport: a client POSTs one JSON-RPC 2.0 message and gets one JSON response,
with no session and no stream in either. The rules of each revision live as pure functions in
`mcp_protocol` (2026-07-28) and `mcp_legacy` (2025-06-18), and `mcp_legacy.selects_legacy`
chooses between them; this module resolves the actor, reads the body, chooses the revision and
runs the handler. The endpoint is authenticated with the same Bearer token as REST, and the tool
list is filtered to the scopes the token actually holds, so a worker cannot even see a capability
it may not use.

In 2026-07-28 every request carries ``params._meta`` with
``io.modelcontextprotocol/protocolVersion`` (2026-07-28) and
``io.modelcontextprotocol/clientCapabilities``, and the headers ``MCP-Protocol-Version`` and
``Mcp-Method``; a ``tools/call`` also names its tool in ``Mcp-Name``. Its methods are
``server/discover`` (the supported versions, the capabilities and the instructions),
``tools/list`` and ``tools/call``; ``ping`` is a method it does not have (404, -32601).

In 2025-06-18 a client opens with ``initialize``, whose answer names 2025-06-18 and carries the
same instructions, and then sends ``MCP-Protocol-Version: 2025-06-18`` (or no such header) and no
``_meta`` version; its methods are ``initialize``, ``ping``, ``tools/list`` and ``tools/call``. No
session id is minted for it. A version neither revision speaks gets 400 with -32022 and the
versions that are spoken, and GET and DELETE answer 405 in both.

`/llms.txt` is public and deliberately boring: it says how a client connects and what it asks its
person for, and links the documents that describe the workflow, the tools and the REST API
(`llms_texts`, each served here by its literal path). None contains an id, data or a secret. They
exist so that an address plus a key is enough for an agent to start working, without inventing
endpoints.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeGuard

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import JsonValue
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import State

from ..core.errors import ApiError
from ..core.request_log import TOOL_CHARS, bounded_message
from ..services.agent_tools import (
    CLOSE_DISCUSSION_RULE,
    CONFIRMATION_RULE,
    CONVERSATION_PLAIN_RULE,
    DECISION_LINK_RULE,
    FASTTRACK_DECIDE_RULE,
    INFORMATION_RULE,
    NOTICES_RULE,
    OBSTACLE_RULE,
    PRIVATE_THREAD_RULE,
    REPORT_RULE,
    run_tool,
    run_tool_with_input,
)
from ..services.agent_tools_decisions import ASK_PERSON_RULE
from ..services.agent_tools_fasttrack import (
    FASTTRACK_ACTION_RULE,
    FASTTRACK_SHOWN_RULE,
    PLANNING_RULE,
)
from ..services.agent_tools_identity import KEY_PERMISSIONS_RULE
from ..services.loop_work_instruction import WORK_INSTRUCTION_RULE
from ..services.request_state import RequestStateRefused
from .body import read_limited_json
from .deps import get_context
from .llms_texts import document_text, llms_txt
from .mcp_legacy import call_failure, call_result, selects_legacy
from .mcp_legacy import dispatch as dispatch_legacy
from .mcp_protocol import (
    LEGACY_VERSION,
    PROTOCOL_VERSION,
    SUPPORTED_VERSIONS,
    Reply,
    ServerIdentity,
    ToolInvocation,
    asked_result,
    dispatch,
    method_not_allowed,
    origin_refusal,
    parse_error,
    state_refused,
    tool_failure,
    tool_input,
    tool_list,
    trusted_origins,
)

router = APIRouter(tags=["mcp"])

SERVER_NAME = "tralala"
SERVER_VERSION = "1.0.0"

INSTRUCTIONS = (
    "Tralala tracks planning documents and Tickets per Loop inside a Board. Start with whoami to "
    "see what your key may do, then list_boards to find a board id. loop_summaries says where "
    "each Loop stands and what comes next; list_tickets lists Tickets by id, key and title, "
    "narrowed by column, assignee (me), Phase, state (ready, needs_input, blocked), workplace "
    "or needs_person, never with their text. "
    "Work runs in a Loop with a published plan, or in a Loop without a plan that has "
    "Tickets, the unplanned path for a small change: create_ticket in a Loop with no plan, "
    "analysis or RoadMap starts it, and every Ticket there is keyed <LoopKey>-UNP-<nnn>. An "
    "analysis handed in puts the Loop on the planned path instead. "
    + PLANNING_RULE
    + " Work for a coding session is workplace codebase, "
    "state ready and human_action_required false. Read the one you chose with read_ticket "
    "before you change anything; read_loop and read_document give a Loop's overview and its "
    "documents; search_tickets finds a Ticket by words. "
    + INFORMATION_RULE
    + " A person owns every Ticket; you are a tool in their session. "
    + OBSTACLE_RULE
    + " "
    + WORK_INSTRUCTION_RULE
    + " "
    + CONFIRMATION_RULE
    + " Finish ordinary work with complete_ticket. Moving to Done never completes a Ticket. "
    "Review QA in the Loop. Never complete a QA task as delivery work. "
    + REPORT_RULE
    + " A person decides whether to approve plans, confirm human work, clear waits, approve "
    "POC decisions or close a Loop. "
    + DECISION_LINK_RULE
    + " "
    + ASK_PERSON_RULE
    + " "
    + FASTTRACK_DECIDE_RULE
    + " "
    + FASTTRACK_SHOWN_RULE
    + " "
    + FASTTRACK_ACTION_RULE
    + " "
    + KEY_PERMISSIONS_RULE
    + " The Loop "
    "is the plan: what you plan or log goes into the Loop, never into a file of a repository. "
    + NOTICES_RULE
    + " "
    + CONVERSATION_PLAIN_RULE
    + " "
    + CLOSE_DISCUSSION_RULE
    + " "
    + PRIVATE_THREAD_RULE
    + " Where Tralala, its models and the repositories run, and why you guide your person "
    "through Settings -> Agents instead of configuring an agent yourself, is under Where things "
    "run in /llms/workflow.md."
)

SERVER = ServerIdentity(SERVER_NAME, SERVER_VERSION, INSTRUCTIONS)


def send(reply: Reply) -> Response:
    """A protocol answer as one HTTP response: a single JSON body, or none at all."""
    headers = dict(reply.headers)
    if reply.body is None:
        return Response(status_code=reply.status, headers=headers)
    return JSONResponse(reply.body, status_code=reply.status, headers=headers)


# --- what the request log reads ----------------------------------------------------------------
# A call answers 200 whatever its tool did, so the route leaves on ``request.state`` what the
# status cannot say, as the API error handler does for REST (``core/request_log.py``): ``tool``,
# and for a refusal ``error_code``, ``error_message`` and ``answer_status``. Never the arguments
# or the answer.

JSONRPC_ERROR_STATUS = 400
"""The status a JSON-RPC error inside a 200 answer stands for: the call was refused."""


def called_tool(message: JsonValue) -> str | None:
    """The tool a ``tools/call`` message names, or None for any other message."""
    if not isinstance(message, dict) or message.get("method") != "tools/call":
        return None
    params = message.get("params")
    name = params.get("name") if isinstance(params, dict) else None
    return name if isinstance(name, str) else None


def _is_object(value: object) -> TypeGuard[Mapping[str, object]]:
    return isinstance(value, Mapping)


def note_refusal(state: State, error: ApiError) -> None:
    """A tool's refusal or failure: its code, the start of its message and its own status."""
    state.error_code = error.code
    state.error_message = bounded_message(error.message)
    state.answer_status = error.status_code


def note_reply(state: State, reply: Reply) -> None:
    """A JSON-RPC error answer (an unknown tool, a missing scope, a header that does not match):
    its code and the start of its message; inside a 200 answer also :data:`JSONRPC_ERROR_STATUS`.
    Any other answer leaves nothing."""
    error = None if reply.body is None else reply.body.get("error")
    if not _is_object(error):
        return
    code, message = error.get("code"), error.get("message")
    state.error_code = str(code) if isinstance(code, int) else None
    state.error_message = bounded_message(message) if isinstance(message, str) else None
    if reply.status < JSONRPC_ERROR_STATUS:
        state.answer_status = JSONRPC_ERROR_STATUS


def _answer(state: State, reply: Reply) -> Response:
    note_reply(state, reply)
    return send(reply)


@router.post("/mcp")
async def mcp_endpoint(request: Request) -> Response:
    # Every method is authenticated, server/discover included: an unauthenticated MCP surface would
    # be a second, undocumented entry point into the installation. The actor is resolved before the
    # body is read, so an unauthenticated caller cannot make the process parse or buffer anything.
    # Resolving it reads the registry, so it runs in the thread pool like every other blocking call.
    ctx = await run_in_threadpool(get_context, request)
    settings = ctx.services.settings
    state = request.state
    trusted = trusted_origins(settings.allowed_origins, settings.public_url)
    refusal = origin_refusal(request.headers.get("origin"), trusted)
    if refusal is not None:
        return _answer(state, refusal)
    try:
        message = await read_limited_json(request)
    except ValueError:
        return _answer(state, parse_error())
    tool = called_tool(message)
    if tool is not None:
        state.tool = tool[:TOOL_CHARS]
    # The one choice this route makes: which revision's rules answer the message.
    headers = request.headers.items()
    if selects_legacy(headers, message):
        step = dispatch_legacy(
            headers, message, ctx.actor, SERVER, editor_decisions=settings.editor_decisions
        )
    else:
        step = dispatch(
            headers, message, ctx.actor, SERVER, editor_decisions=settings.editor_decisions
        )
    if isinstance(step, Reply):
        return _answer(state, step)
    name, arguments = step.tool.name, step.arguments
    if isinstance(step, ToolInvocation) and step.tool.asks is not None:
        # Only a tool that asks for input (ask_person) is given what the call brought for it: the
        # client's elicitation modes, its inputResponses and the requestState. Its answer carries
        # notices as every tool's does (run_tool_with_input).
        given = tool_input(step.input_context)
        try:
            answer = await run_in_threadpool(
                run_tool_with_input, ctx.services, ctx.actor, name, arguments, given
            )
        except RequestStateRefused as refusal:
            note_refusal(state, refusal)
            return send(state_refused(step.message_id, name, refusal.reason))
        except ApiError as error:
            note_refusal(state, error)
            return send(tool_failure(step, SERVER, error))
        return send(asked_result(step, SERVER, answer))
    try:
        # Handlers touch SQLite and may poll a generation run, so they never run on the event loop.
        # The call goes through run_tool, which adds the notices that wait for the key.
        payload = await run_in_threadpool(run_tool, ctx.services, ctx.actor, name, arguments)
    except ApiError as error:
        note_refusal(state, error)
        return send(call_failure(step, SERVER, error))
    return send(call_result(step, SERVER, payload))


@router.api_route("/mcp", methods=["GET", "DELETE"])
def mcp_not_allowed() -> Response:
    """Neither revision gets a stream to GET or a session to DELETE: 2026-07-28 has neither, and
    in 2025-06-18 both are a server's choice. No session id is ever minted, and
    ``Mcp-Session-Id`` and ``Last-Event-ID`` are never read."""
    return send(method_not_allowed())


NO_STORE = {"Cache-Control": "no-store"}


@router.get("/llms.txt", response_class=PlainTextResponse)
def llms_txt_route(request: Request) -> Response:
    """The entry: how to connect, what to ask the person for, and the documents it links."""
    return PlainTextResponse(llms_txt(request.app.state.settings), headers=NO_STORE)


def _markdown(path: str, request: Request) -> Response:
    """One of the documents ``/llms.txt`` links to, by its literal path, never the request's."""
    text = document_text(path, request.app.state.settings)
    return Response(text, media_type="text/markdown; charset=utf-8", headers=NO_STORE)


@router.get("/llms/workflow.md", response_class=Response)
def llms_workflow(request: Request) -> Response:
    return _markdown("/llms/workflow.md", request)


@router.get("/llms/tools.md", response_class=Response)
def llms_tools(request: Request) -> Response:
    return _markdown("/llms/tools.md", request)


@router.get("/llms/rest.md", response_class=Response)
def llms_rest(request: Request) -> Response:
    return _markdown("/llms/rest.md", request)


__all__ = [
    "INSTRUCTIONS",
    "JSONRPC_ERROR_STATUS",
    "LEGACY_VERSION",
    "PROTOCOL_VERSION",
    "SERVER",
    "SUPPORTED_VERSIONS",
    "called_tool",
    "note_refusal",
    "note_reply",
    "router",
    "send",
    "tool_list",
]
