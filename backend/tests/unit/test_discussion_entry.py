"""A thread's entry is the typed ``DiscussionEntry``: ``serialize`` answers exactly its keys, in the
order the API has always answered them, with each column as stored."""

from __future__ import annotations

from dataclasses import asdict, fields

from app.db.generated.board import DiscussionThreadsRow
from app.services.discussion_views import DiscussionEntry, serialize
from tests.unit.fakes.board import BOARD_ID
from tests.unit.test_discussion_services import THREAD, world

# A global thread answers its route as ``route``, so the route's columns are not in the entry.
ROUTE_COLUMNS = ("route_json", "route_source", "route_changed_at")
# Each column as stored, but these two: the opener's kind, and an idle thread's empty run state.
RECOMPUTED = ("created_by_type", "run_state")
# What follows the columns, in this order.
COMPUTED = (
    "state",
    "closed_by_silence",
    "members",
    "parent_title",
    "unread",
    "opened_by_me",
    "participant_count",
    "message_count",
    "reply_count",
    "last_reply_by",
    "card_title",
    "ticket_key",
    "loop_id",
    "loop_key",
    "loop_name",
    "decided_by_name",
)
DETAIL = ("participants", "messages", "positions", "synthesis", "votes", "runs", "active_run")
ADDED_BY_THE_SERVICE = ("roles", "route", "private_threads", "route_keys", "auto_run")


def columns() -> list[str]:
    return [field.name for field in fields(DiscussionThreadsRow) if field.name not in ROUTE_COLUMNS]


def entry_of(*, with_detail: bool) -> DiscussionEntry:
    w = world("alpha")
    with w.store.reader(BOARD_ID) as repos:
        return serialize(repos, w.state.discussions[THREAD], with_detail=with_detail)


def test_a_listed_entry_has_exactly_the_required_keys_in_their_order() -> None:
    entry = entry_of(with_detail=False)
    assert set(entry) == DiscussionEntry.__required_keys__
    assert list(entry) == [*columns(), *COMPUTED]


def test_a_detail_adds_exactly_the_detail_keys_after_them() -> None:
    entry = entry_of(with_detail=True)
    assert set(entry) == DiscussionEntry.__required_keys__ | set(DETAIL)
    assert list(entry) == [*columns(), *COMPUTED, *DETAIL]


def test_the_optional_keys_are_the_detail_and_what_the_service_adds() -> None:
    assert DiscussionEntry.__optional_keys__ == frozenset({*DETAIL, *ADDED_BY_THE_SERVICE})


def test_each_column_is_answered_as_stored() -> None:
    w = world("alpha")
    thread = w.state.discussions[THREAD].__replace__(run_state="")
    with w.store.reader(BOARD_ID) as repos:
        answered = dict(serialize(repos, thread))
    stored = {
        name: value
        for name, value in asdict(thread).items()
        if name not in ROUTE_COLUMNS and name not in RECOMPUTED
    }
    assert {name: answered[name] for name in stored} == stored
    assert (answered["created_by_type"], answered["run_state"]) == ("person", "idle")
