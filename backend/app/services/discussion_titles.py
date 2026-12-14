"""A thread's title is text for people: a few plain words on one line.

Every list of threads shows the title as the row's link, so a title is held to a short form:
at most ``TITLE_MAX_CHARS`` characters, one line, and none of the plain-text rules' code fence,
code span, file path, file name or id (``plain_text.plain_rules``). The code-symbol check is not
applied: a product name (``GitHub``, ``JavaScript``) looks like one, and a title names products.

A thread on a Ticket keeps a title derived from its question (the web cuts the question to a title,
a worker may send none and the server names it after the Ticket), so it is held to the length
alone (``on_ticket``). A title the server derives is never longer than the limit
(``ticket_title``). A breach is ``422 title_invalid``, raised by the service on create and on edit,
naming each rule as the other plain-text refusals do. Rows written before the rule are read as
they are; nothing here runs on a read.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, TypedDict

from ..core.errors import ValidationFailure
from .plain_text import plain_rules

TITLE_MAX_CHARS: Final = 80
TITLE_INVALID: Final = "title_invalid"
TITLE_FIELD: Final = "title"

TITLE_PLAIN_RULES: Final[tuple[str, ...]] = ("code_fence", "code_span", "file_path", "id")
"""The plain-text rules a title keeps: a code fence, a code span, a file path or a file name
(``file_path`` names both) and a UUID (``id``). A finding id and a code symbol are left out: a
title is no review text, and a product name looks like a code symbol."""

TITLE_RULE: Final = (
    f"A short title for people: at most {TITLE_MAX_CHARS} characters, one line, "
    "no file path, file name, code or id (422 title_invalid otherwise)"
)
"""What a writer is told about a title, in the worker tools' argument descriptions."""

_TICKET_SUFFIX: Final = " — discussion"
_ELLIPSIS: Final = "…"


class TitleProblemEntry(TypedDict):
    field: str
    rule: str


@dataclass(frozen=True, slots=True)
class TitleProblem:
    """One rule a title breaks: the rule (``chars``, ``line_break``, ``code_fence``,
    ``code_span``, ``file_path``, ``id``) and the phrase a writer reads."""

    rule: str
    phrase: str

    def entry(self) -> TitleProblemEntry:
        return {"field": TITLE_FIELD, "rule": self.rule}


def title_problems(title: str, *, on_ticket: bool) -> list[TitleProblem]:
    """Every rule ``title`` breaks, in a fixed order: the length, then (off a Ticket) a line break
    and the plain-text rules. Empty when it keeps them."""
    problems: list[TitleProblem] = []
    if len(title) > TITLE_MAX_CHARS:
        phrase = f"{len(title)} characters, at most {TITLE_MAX_CHARS}"
        problems.append(TitleProblem("chars", phrase))
    if on_ticket:
        return problems
    if "\n" in title or "\r" in title:
        problems.append(TitleProblem("line_break", "holds a line break; a title is one line"))
    problems.extend(
        TitleProblem(rule, phrase)
        for rule, phrase in plain_rules(title)
        if rule in TITLE_PLAIN_RULES
    )
    return problems


class TitleRefusal(ValidationFailure):
    """``422 title_invalid``: the message names every rule the title breaks; the details name the
    field (``field``), every message (``errors``) and its count, and the structured problems
    (``fields``: ``field`` and ``rule``), as ``poc_decision_invalid`` does."""

    def __init__(self, problems: Sequence[TitleProblem]) -> None:
        self.problems = tuple(problems)
        phrases = [problem.phrase for problem in self.problems]
        super().__init__(
            "The title must be a few plain words for people: " + "; ".join(phrases) + ".",
            code=TITLE_INVALID,
            details={
                "field": TITLE_FIELD,
                "errors": [f"{TITLE_FIELD}: {phrase}." for phrase in phrases],
                "error_count": len(phrases),
                "fields": [dict(problem.entry()) for problem in self.problems],
            },
        )


def checked_title(title: str, *, on_ticket: bool) -> str:
    """``title`` without its outer whitespace, or ``TitleRefusal`` with every rule it breaks."""
    stripped = title.strip()
    problems = title_problems(stripped, on_ticket=on_ticket)
    if problems:
        raise TitleRefusal(problems)
    return stripped


def ticket_title(card_title: str) -> str:
    """The title the server names a thread on a Ticket by when none was given: the Ticket's title
    and `` — discussion``, the Ticket's title cut with an ellipsis so the whole stays within
    ``TITLE_MAX_CHARS``."""
    name = " ".join(card_title.split())
    room = TITLE_MAX_CHARS - len(_TICKET_SUFFIX)
    if len(name) > room:
        name = name[: room - len(_ELLIPSIS)].rstrip() + _ELLIPSIS
    return name + _TICKET_SUFFIX


__all__ = [
    "TITLE_FIELD",
    "TITLE_INVALID",
    "TITLE_MAX_CHARS",
    "TITLE_PLAIN_RULES",
    "TITLE_RULE",
    "TitleProblem",
    "TitleProblemEntry",
    "TitleRefusal",
    "checked_title",
    "ticket_title",
    "title_problems",
]
