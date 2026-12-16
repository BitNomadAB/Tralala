"""Who a routed global thread reaches: the keys whose notices name its open question, and the keys
that may write in it.

A global thread belongs to no project until its route (``discussion_routes``) points it at project
boards. From then on it is a question for the keys that work with one of those boards: a key
counts as working with a board for the window after its last tool call that named it
(``BoardWorkService``, the registry's ``board_work``). Only such a key gets the thread's open
question in its notices, with ``ROUTED_QUESTION`` as the reason, and only such a key may write in
the thread (a reply, reopening it, a round, a decision); any other key is refused with
``403 routed_elsewhere``, which names the routed boards.

The route narrows keys alone. A signed-in person, and an internal actor such as the organisation's
roles, is never narrowed (``narrowed``), and the key that opened the thread always keeps its
notices and may always write in it. A route that names no board that still exists and is not
archived is no route: the thread reaches everyone, as before it was routed. A route that names only
repositories or agents names no board, so it narrows nothing either.

The rules are pure functions of the actor, the thread and the boards (``BoardReach``), read from
the registry in one reader, so a unit test decides them without a database.
"""

from __future__ import annotations

from typing import Final

from ..core.context import ActorContext
from ..core.errors import Forbidden
from ..db.generated.board import DiscussionThreadsRow
from ..repositories.discussions import UNROUTED, RouteReach
from .board_work import BoardReach, BoardWorkService
from .discussion_routes import RoutePoint, read_route

ROUTED_QUESTION: Final = "routed_question"
"""The notice reason of an open question in the global threads routed to a board the key works
with."""
ROUTED_ELSEWHERE: Final = "routed_elsewhere"
"""The refusal of a key outside the route that writes in a routed global thread."""


def narrowed(actor: ActorContext) -> bool:
    """Whether a route narrows what the actor is signalled and may write: only a call that came
    through a key."""
    return actor.credential_id is not None


class WriteReach:
    """The boards as a route reads them for an actor, read from the registry's board work.

    The discussion service checks every write in a thread against it, and the run service each
    round (``RunService``'s ``write_reach``). One object over one ``BoardWorkService``, built before
    both, gives both the same reading, and the run service needs nothing of the discussion service:
    it is built first and handed to the discussion service, which starts its runs."""

    def __init__(self, board_work: BoardWorkService) -> None:
        self.board_work = board_work

    def of(self, actor: ActorContext) -> BoardReach:
        """The boards as a route reads them for the actor: what it worked with only when a route
        narrows it (``narrowed``)."""
        return self.board_work.reach(actor.actor_id if narrowed(actor) else None)

    def __call__(self, actor: ActorContext, board_id: str) -> BoardReach | None:
        """The reach a write by the actor on the board is checked against: ``None`` when no route
        can narrow it, for a person or on a board that is not the global one. It is read before
        the board's transaction opens; the thread, its route and its participants are read inside
        the transaction that writes (``discussion_privacy.ensure_may_write``)."""
        if not narrowed(actor):
            return None
        reach = self.of(actor)
        return reach if reach.global_id == board_id else None


def route_reach(actor: ActorContext, reach: BoardReach) -> RouteReach:
    """What the notices statement needs of the boards: the live ones and those the actor worked
    with; ``UNROUTED`` for an actor no route narrows."""
    if not narrowed(actor):
        return UNROUTED
    live = frozenset(reach.live)
    return RouteReach(live=live, worked=reach.worked & live)


def routed_boards(thread: DiscussionThreadsRow, reach: BoardReach) -> list[RoutePoint]:
    """The boards of the thread's route that still exist and are not archived, each with its name
    now, in the route's order; empty when the thread has no valid route."""
    return [
        {"id": point["id"], "name": reach.live[point["id"]]}
        for point in read_route(thread.route_json)["boards"]
        if point["id"] in reach.live
    ]


def ensure_route_admits(
    actor: ActorContext, thread: DiscussionThreadsRow, reach: BoardReach
) -> None:
    """A key outside a routed global thread's route may not write in it (``403
    routed_elsewhere``, naming the routed boards); a person, the opener, a thread without a valid
    route and a key that worked with a routed board within the window always may."""
    if not narrowed(actor) or actor.actor_id == thread.created_by_actor_id:
        return
    boards = routed_boards(thread, reach)
    if not boards or any(point["id"] in reach.worked for point in boards):
        return
    names = ", ".join(point["name"] for point in boards)
    raise Forbidden(
        f"This question was routed to {names}. Only a key that works with one of those boards, "
        "the one who asked and a person can write in it",
        code=ROUTED_ELSEWHERE,
        details={"discussion_id": thread.id, "routed_to": boards},
    )


__all__ = [
    "ROUTED_ELSEWHERE",
    "ROUTED_QUESTION",
    "WriteReach",
    "ensure_route_admits",
    "narrowed",
    "route_reach",
    "routed_boards",
]
