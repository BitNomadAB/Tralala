"""The arguments of a worker tool call, read the same way by every handler, and its answer.

An MCP ``tools/call`` carries its arguments as an untrusted JSON object (``ToolArguments``) and is
answered with a JSON object (``ToolResult``). A handler reads a text with ``text_or_none`` or
``required_text`` and a count with ``whole_number``; a refusal is ``422`` and names the argument.
``seconds_since`` tells how long ago a timestamp a handler read was written, so a repeated call
can be recognised.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from pydantic import JsonValue

from ..core.errors import ValidationFailure

# A tool's arguments: the JSON object an MCP ``tools/call`` carried, untrusted.
type ToolArguments = Mapping[str, JsonValue]
# A tool's answer: an object built from the services' entries, sent back as JSON.
type ToolResult = dict[str, object]


def text_or_none(value: object) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def required_text(args: ToolArguments, key: str) -> str:
    value = text_or_none(args.get(key))
    if value is None:
        raise ValidationFailure(f"{key} is required", details={"argument": key})
    return value


def whole_number(args: ToolArguments, key: str, *, default: int, maximum: int) -> int:
    """An optional whole number from 1 to ``maximum``; a refusal names the argument."""
    value = args.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int | float) or value != int(value):
        raise ValidationFailure(f"{key} must be a whole number", details={"argument": key})
    number = int(value)
    if not 1 <= number <= maximum:
        raise ValidationFailure(
            f"{key} must be between 1 and {maximum}",
            details={"argument": key, "minimum": 1, "maximum": maximum},
        )
    return number


def seconds_since(timestamp: str) -> float:
    """Age of an ISO 8601 timestamp in seconds; a malformed one counts as ancient."""
    try:
        moment = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return float("inf")
    return (datetime.now(UTC) - moment).total_seconds()


__all__ = [
    "ToolArguments",
    "ToolResult",
    "required_text",
    "seconds_since",
    "text_or_none",
    "whole_number",
]
