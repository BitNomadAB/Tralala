"""The keys a routed question reaches, as its detail lists them for a signed-in person, on the
fakes: a person reads the keys that worked with a routed board within the window, with those
boards' names in the route's order and the most recent worker first; a key reads none; a question
without a valid route, a private thread and a key that is disabled or worked before the window
give none."""

from __future__ import annotations

from app.core.config import Settings
from app.db.generated.registry import BoardWorkRow
from app.schemas.discussions import DiscussionRouteSet
from app.services.discussions import DiscussionEntry
from tests.unit.fakes.registry import actor_row
from tests.unit.test_global_roles import BILLING, GLOBAL, PROJECT
from tests.unit.test_private_threads import (
    ADA,
    CODEX,
    SHOP_KEY,
    Private,
    items,
    open_private,
    private_world,
)

BOTH = "key-both"
OLD = "key-old"
GONE = "key-gone"


def worked(w: Private, actor_id: str, board_id: str, at: str, *, name: str = "") -> None:
    """``actor_id``, a key's actor added when ``name`` is given, worked with the board at ``at``."""
    with w.discussions.board_work.store.writer() as repos:
        if name:
            repos.actors.add(actor_row(actor_id, type_="agent", name=name))
        repos.board_work.record(BoardWorkRow(actor_id=actor_id, board_id=board_id, worked_at=at))


def route_keys(entry: DiscussionEntry) -> list[tuple[object, object, object]]:
    return [(key["actor_id"], key["name"], key["boards"]) for key in items(entry.get("route_keys"))]


def routed(w: Private, *boards: str) -> None:
    w.discussions.set_route(
        ADA, GLOBAL, discussion_id=w.question, payload=DiscussionRouteSet(boards=list(boards))
    )


def test_a_person_reads_the_keys_that_worked_with_a_routed_board(settings: Settings) -> None:
    w = private_world(settings)
    # Shop's key worked with Shop at the clock's time; this key with both boards since.
    worked(w, BOTH, BILLING, "2026-12-02T09:30:00Z", name="Both boards")
    worked(w, BOTH, PROJECT, "2026-12-01T09:00:00Z")
    routed(w, "Shop", "Billing")

    entry = w.discussions.get(GLOBAL, discussion_id=w.question, reader=ADA)

    assert route_keys(entry) == [
        (BOTH, "Both boards", ["Shop", "Billing"]),
        (SHOP_KEY.actor_id, "Shop agent", ["Shop"]),
    ]


def test_a_key_reads_no_route_keys(settings: Settings) -> None:
    w = private_world(settings)
    routed(w, "Shop")

    assert w.discussions.get(GLOBAL, discussion_id=w.question, reader=CODEX).get("route_keys") == []
    shop = w.discussions.get(GLOBAL, discussion_id=w.question, reader=SHOP_KEY)
    assert shop.get("route_keys") == []


def test_a_question_without_a_valid_route_reaches_no_key(settings: Settings) -> None:
    w = private_world(settings)

    assert w.discussions.get(GLOBAL, discussion_id=w.question, reader=ADA).get("route_keys") == []
    routed(w, "Billing")
    # Billing is routed, but no key worked with it.
    assert w.discussions.get(GLOBAL, discussion_id=w.question, reader=ADA).get("route_keys") == []


def test_a_key_that_is_disabled_or_worked_before_the_window_is_not_listed(
    settings: Settings,
) -> None:
    w = private_world(settings)
    worked(w, OLD, PROJECT, "2026-11-01T09:00:00Z", name="Last month")
    worked(w, GONE, PROJECT, "2026-12-02T08:00:00Z", name="Revoked")
    with w.discussions.board_work.store.writer() as repos:
        repos.actors.disable(GONE, now="2026-12-02T08:30:00Z")
    routed(w, "Shop")

    entry = w.discussions.get(GLOBAL, discussion_id=w.question, reader=ADA)

    assert route_keys(entry) == [(SHOP_KEY.actor_id, "Shop agent", ["Shop"])]


def test_a_private_thread_lists_no_route_keys(settings: Settings) -> None:
    w = private_world(settings)
    routed(w, "Shop")
    thread = open_private(w, ADA, (("key", CODEX.actor_id),))

    private = w.discussions.get(GLOBAL, discussion_id=str(thread["id"]), reader=ADA)
    assert private.get("route_keys") == []
