"""Plain-language validation for ``for_you`` text in conversations, comments and Loop notes.

Built on ``plain_text.plain_rules`` so every AI-authored discussion, reply, Ticket comment,
completion summary and Loop note follows the same human-readability discipline as analysis
briefs, Ticket faces and local agent answers — with exact field and rule error messages so both
frontier models and smaller local models can repair a rejected call in one retry.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final, TypedDict

from ..core.errors import ValidationFailure
from .plain_text import plain_rules

FOR_YOU_MAX_CHARS: Final = 1_500
"""Maximum length for a concise human-readable ``for_you`` summary."""

FOR_YOU_REQUIRED: Final = "for_you_required"
"""Refusal code when an AI key omits ``for_you``."""

FOR_YOU_INVALID: Final = "for_you_invalid"
"""Refusal code when ``for_you`` contains code, paths, ids or exceeds the length limit."""

CONVERSATION_PLAIN_RULE: Final = (
    "Whenever you write a discussion, reply, Ticket comment, completion report or Loop note, "
    "write the full technical version in for_ai first and then simplify it into plain "
    "human-readable prose in for_you (at most 1500 characters; no code fences, backticks, "
    "file paths, file names, UUIDs or raw code symbols)."
)

FOR_AI_DESCRIPTION: Final = (
    "Full technical version for AI agents and developers (Markdown; may include file paths, "
    "code symbols, diffs or evidence). Write this first."
)

FOR_YOU_DESCRIPTION: Final = (
    "Plain human-readable summary for people (at most 1500 characters; no code fences, backticks, "
    "file paths, file names, UUIDs or raw code symbols). Write this second by simplifying for_ai."
)


class PlainProblem(TypedDict):
    """One plain-language rule violation on ``for_you``."""

    field: str
    rule: str
    message: str


def check_for_you(
    text: str, *, field: str = "for_you", known: Iterable[str] = ()
) -> list[PlainProblem]:
    """Return every plain-language problem found in ``text``; empty when valid."""
    cleaned = text.strip()
    if not cleaned:
        return [{"field": field, "rule": "required", "message": f"{field}: must not be empty"}]
    problems: list[PlainProblem] = []
    if len(cleaned) > FOR_YOU_MAX_CHARS:
        problems.append(
            {
                "field": field,
                "rule": "max_length",
                "message": f"{field}: at most {FOR_YOU_MAX_CHARS} characters (got {len(cleaned)})",
            }
        )
    for rule, phrase in plain_rules(cleaned, known):
        problems.append({"field": field, "rule": rule, "message": f"{field}: {phrase}"})
    return problems


def require_for_you(
    text: str | None, *, field: str = "for_you", known: Iterable[str] = ()
) -> str:
    """Validate and return ``for_you``, raising a structured 422 ``ValidationFailure`` on error."""
    if text is None or not text.strip():
        raise ValidationFailure(
            f"{field}: required for AI keys; write the technical version in for_ai first and "
            "a plain human-readable summary here",
            code=FOR_YOU_REQUIRED,
            details={"field": field, "rule": "required"},
        )
    cleaned = text.strip()
    problems = check_for_you(cleaned, field=field, known=known)
    if problems:
        raise ValidationFailure(
            "; ".join(problem["message"] for problem in problems),
            code=FOR_YOU_INVALID,
            details={"field": field, "problems": problems},
        )
    return cleaned


__all__ = [
    "CONVERSATION_PLAIN_RULE",
    "FOR_AI_DESCRIPTION",
    "FOR_YOU_DESCRIPTION",
    "FOR_YOU_INVALID",
    "FOR_YOU_MAX_CHARS",
    "FOR_YOU_REQUIRED",
    "PlainProblem",
    "check_for_you",
    "require_for_you",
]
