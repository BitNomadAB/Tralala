"""The Tickets a key took and has not reported on since, as the worker tools answer them, and the
rule of ``409 report_required`` in the words the worker texts give it."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, TypedDict

if TYPE_CHECKING:
    from .cards import UnreportedEntry


# The rule of 409 report_required in one sentence: move_ticket's description, the MCP instructions
# and /llms/workflow.md give it in these words.
REPORT_RULE: Final = (
    "A key that took another Ticket and has not reported on it since, with a comment, a wait or a "
    "completion, is refused with 409 report_required; moving a Ticket back to the first column "
    "never is."
)


# What next_step says first while the key has Tickets under unreported.
REPORT_FIRST: Final = (
    "Report on each Ticket under unreported with comment_ticket, set_ticket_wait or "
    "complete_ticket before you move another Ticket."
)


class UnreportedRow(TypedDict):
    """A Ticket a key took and has not reported on since, as the worker tools and the Loop
    summaries answer it under ``unreported``."""

    id: str
    key: str | None
    title: str
    loop: str
    taken_at: str


def unreported_rows(entries: Sequence[UnreportedEntry]) -> list[UnreportedRow]:
    """The Tickets a key took and has not reported on since, as the worker tools answer them under
    ``unreported``: id, key, title, the Loop's key and when the key first moved it."""
    return [
        {
            "id": entry["id"],
            "key": entry["key"],
            "title": entry["title"],
            "loop": entry["loop_key"],
            "taken_at": entry["taken_at"],
        }
        for entry in entries
    ]


def unreported_besides(entries: Sequence[UnreportedEntry], card_id: str) -> list[UnreportedRow]:
    """What ``read_ticket`` answers under ``unreported``: the Tickets other than ``card_id`` that
    the key has not reported on, the ones that make its move of this Ticket refused."""
    return unreported_rows([entry for entry in entries if entry["id"] != card_id])


def report_first(unreported: Sequence[object], advice: str) -> str:
    """A ``next_step``: ``advice``, after ``REPORT_FIRST`` while ``unreported`` is not empty."""
    return f"{REPORT_FIRST} {advice}" if unreported else advice


__all__ = [
    "REPORT_FIRST",
    "REPORT_RULE",
    "UnreportedRow",
    "report_first",
    "unreported_besides",
    "unreported_rows",
]
