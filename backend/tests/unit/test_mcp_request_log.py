"""What ``/mcp`` leaves on ``request.state`` for the request log: the tool a call names, and for a
refusal its code, the start of its message and the status the 200 answer stands for, never the
call's arguments or the tool's answer."""

from __future__ import annotations

import pytest
from pydantic import JsonValue
from starlette.datastructures import State

from app.api.mcp import JSONRPC_ERROR_STATUS, called_tool, note_refusal, note_reply
from app.api.mcp_protocol import Reply
from app.core.errors import ApiError, NotFound, VersionConflict
from app.core.request_log import ERROR_MESSAGE_CHARS
from app.services.request_state import RequestStateRefused


def noted(state: State) -> dict[str, object]:
    return {
        key: getattr(state, key, None)
        for key in ("tool", "error_code", "error_message", "answer_status")
        if getattr(state, key, None) is not None
    }


def test_a_tool_call_names_its_tool() -> None:
    message: JsonValue = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "move_ticket", "arguments": {"card_id": "secret-card"}},
    }
    assert called_tool(message) == "move_ticket"


@pytest.mark.parametrize(
    "message",
    [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": 7}},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": "move_ticket"},
        ["move_ticket"],
        None,
    ],
)
def test_any_other_message_names_no_tool(message: JsonValue) -> None:
    assert called_tool(message) is None


def test_a_refused_tool_leaves_its_code_message_and_status() -> None:
    state = State()
    note_refusal(state, VersionConflict("Card was modified by another actor"))
    assert noted(state) == {
        "error_code": "version_conflict",
        "error_message": "Card was modified by another actor",
        "answer_status": 409,
    }


def test_a_tool_that_failed_leaves_its_5xx_status_and_a_bounded_message() -> None:
    state = State()
    note_refusal(state, ApiError("x" * 1000, code="generation_unavailable", status_code=503))
    assert noted(state) == {
        "error_code": "generation_unavailable",
        "error_message": "x" * ERROR_MESSAGE_CHARS,
        "answer_status": 503,
    }


def test_a_refused_request_state_is_a_refusal() -> None:
    state = State()
    note_refusal(state, RequestStateRefused("expired"))
    assert (getattr(state, "error_code", None), getattr(state, "answer_status", None)) == (
        "request_state_refused",
        422,
    )


def test_a_json_rpc_error_inside_a_200_is_a_refusal() -> None:
    state = State()
    error: dict[str, object] = {"code": -32602, "message": "Missing required scope: cards:write"}
    note_reply(state, Reply(200, {"jsonrpc": "2.0", "id": 1, "error": error}))
    assert noted(state) == {
        "error_code": "-32602",
        "error_message": "Missing required scope: cards:write",
        "answer_status": JSONRPC_ERROR_STATUS,
    }


def test_a_json_rpc_error_with_its_own_4xx_leaves_no_answer_status() -> None:
    state = State()
    error: dict[str, object] = {"code": -32601, "message": "Method not found: ping"}
    note_reply(state, Reply(404, {"jsonrpc": "2.0", "id": 1, "error": error}))
    assert noted(state) == {"error_code": "-32601", "error_message": "Method not found: ping"}


@pytest.mark.parametrize(
    "reply",
    [
        Reply(200, {"jsonrpc": "2.0", "id": 1, "result": {"isError": True, "content": []}}),
        Reply(202, None),
    ],
)
def test_a_result_leaves_nothing(reply: Reply) -> None:
    state = State()
    note_reply(state, reply)
    assert noted(state) == {}


def test_a_refusal_never_leaves_the_errors_details() -> None:
    state = State()
    note_refusal(state, NotFound("Unknown tool", details={"arguments": {"secret": "s"}}))
    assert "secret" not in repr(noted(state))
