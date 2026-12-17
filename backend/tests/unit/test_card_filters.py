"""The filters of a Loop's Ticket list, read alike by the REST list and the worker's
``list_tickets``: whom a Ticket is assigned to from the word a request gives, and the priority and
the sort, each one of a closed set and refused by name otherwise.

The REST side is the route's ``Depends`` provider called as a plain function; the worker side is
``list_tickets`` on the typed fakes (``test_agent_tools_listing``).
"""

from __future__ import annotations

import pytest

from app.api.v1.cards import card_filters
from app.core.context import ActorContext
from app.core.errors import ValidationFailure
from app.repositories.cards import AssignedTo, AssigneeFilter
from app.services.cards_filters import CardFilters, assignee_filter, card_sort, priority_filter

ACTOR = ActorContext(
    actor_id="actor-1", actor_type="user", actor_name="Ada", scopes=frozenset({"cards:read"})
)
PRIORITIES = ["none", "low", "medium", "high", "urgent"]
SORTS = ["position", "created_at", "updated_at", "due_at", "title"]


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("me", AssignedTo("actor-1")),
        ("ME", AssignedTo("actor-1")),
        ("Me", AssignedTo("actor-1")),
        ("none", "unassigned"),
        ("None", "unassigned"),
        ("NONE", "unassigned"),
        ("unassigned", "unassigned"),
        ("Unassigned", "unassigned"),
        ("person-7", AssignedTo("person-7")),
        # Anything else is an id, passed as it is written.
        ("Person-7", AssignedTo("Person-7")),
        ("mine", AssignedTo("mine")),
        (None, None),
        ("", None),
    ],
)
def test_the_assignee_word_means_the_same_from_rest_and_from_the_worker(
    word: str | None, expected: AssigneeFilter | None
) -> None:
    assert assignee_filter(word, actor_id="actor-1") == expected
    assert card_filters(ACTOR, assignee=word).assignee == expected


def test_the_rest_provider_names_every_filter_of_the_list() -> None:
    assert card_filters(ACTOR) == CardFilters()
    assert card_filters(
        ACTOR,
        list_id="todo",
        q="docs",
        label="Bug",
        priority="high",
        due_before="2026-10-15",
        overdue=True,
        completed=False,
        assignee="me",
        include_archived=True,
        sort="due_at",
        order="desc",
    ) == CardFilters(
        list_id="todo",
        contains="docs",
        label="Bug",
        priority="high",
        due_before="2026-10-15",
        overdue=True,
        completed=False,
        assignee=AssignedTo("actor-1"),
        include_archived=True,
        sort="due_at",
        descending=True,
    )


def test_each_priority_and_sort_of_the_closed_sets_is_taken() -> None:
    assert [priority_filter(name) for name in PRIORITIES] == PRIORITIES
    assert [card_sort(name) for name in SORTS] == SORTS
    # A blank priority asks for none, as an empty parameter always did.
    assert priority_filter(None) is None
    assert priority_filter("") is None
    assert card_filters(ACTOR, priority="").priority is None


@pytest.mark.parametrize("priority", ["huge", "HIGH", " high"])
def test_an_unknown_priority_is_refused_by_name(priority: str) -> None:
    refusals = (lambda: priority_filter(priority), lambda: card_filters(ACTOR, priority=priority))
    for refuse in refusals:
        with pytest.raises(ValidationFailure, match="priority must be one of") as refused:
            refuse()
        assert refused.value.details == {"priority": priority, "allowed": PRIORITIES}


@pytest.mark.parametrize("sort", ["bogus", "Title", "", "position; DROP TABLE cards"])
def test_an_unknown_sort_is_refused_by_name(sort: str) -> None:
    refusals = (lambda: card_sort(sort), lambda: card_filters(ACTOR, sort=sort))
    for refuse in refusals:
        with pytest.raises(ValidationFailure, match="sort must be one of") as refused:
            refuse()
        assert refused.value.details == {"sort": sort, "allowed": SORTS}
