"""What a Loop's Ticket list is asked to keep, read once for the REST list and the worker's
``list_tickets``: the filters as one value (``CardFilters``), whom a Ticket is assigned to from the
word a request gives (``assignee_filter``), and the priority and the sort, each one of a closed set;
anything else is ``422 validation_failed`` naming the parameter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, get_args

from ..core.errors import ValidationFailure
from ..repositories.cards import CARD_SORTS, AssignedTo, AssigneeFilter, CardSort
from ..schemas.common import Priority

PRIORITIES: Final[tuple[Priority, ...]] = get_args(Priority)
SORTS: Final[tuple[CardSort, ...]] = ("position", *CARD_SORTS)
ME: Final = "me"
NOBODY: Final = ("none", "unassigned")


@dataclass(frozen=True, slots=True, kw_only=True)
class CardFilters:
    """The Tickets of a Loop a list keeps, and their order; every field that is set narrows it.
    ``contains`` is text in the title or the description, ``label`` a label's id or name and
    ``due_before`` an ISO 8601 date or time, which the list checks."""

    list_id: str | None = None
    contains: str | None = None
    label: str | None = None
    priority: Priority | None = None
    due_before: str | None = None
    overdue: bool = False
    completed: bool | None = None
    assignee: AssigneeFilter | None = None
    include_archived: bool = False
    sort: CardSort = "position"
    descending: bool = False


def assignee_filter(word: str | None, *, actor_id: str) -> AssigneeFilter | None:
    """Whom the list keeps: ``me`` in any letter case is the calling actor (``actor_id``),
    ``none`` and ``unassigned`` in any letter case a Ticket nobody has, and anything else an
    actor's id, passed as it is written. No word (or an empty one) keeps every Ticket."""
    if not word:
        return None
    folded = word.casefold()
    if folded == ME:
        return AssignedTo(actor_id)
    if folded in NOBODY:
        return "unassigned"
    return AssignedTo(word)


def priority_filter(value: str | None) -> Priority | None:
    """One of :data:`PRIORITIES` as it is written; no value (or an empty one) asks for none."""
    if not value:
        return None
    for priority in PRIORITIES:
        if priority == value:
            return priority
    raise ValidationFailure(
        f"priority must be one of {', '.join(PRIORITIES)}",
        details={"priority": value, "allowed": list(PRIORITIES)},
    )


def card_sort(sort: str) -> CardSort:
    """One of :data:`SORTS` as it is written."""
    for name in SORTS:
        if name == sort:
            return name
    raise ValidationFailure(
        f"sort must be one of {', '.join(SORTS)}",
        details={"sort": sort, "allowed": list(SORTS)},
    )
