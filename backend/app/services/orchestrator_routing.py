"""Who a global thread's round asks after its roles: the route a role's answer claims, the route
the roles' answers write on the thread and the routed agents who join it."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from ..db.generated.board import DiscussionParticipantsRow, DiscussionThreadsRow
from ..repositories.board import BoardRepositories
from .agents import RoleSnapshot
from .discussion_privacy import is_private
from .discussion_routes import (
    RoleClaim,
    Route,
    Routing,
    check_route,
    is_empty,
    role_may_route,
    route_json,
    route_view,
)
from .discussion_rows import agent_participant_row
from .orchestrator_round import RoundStep, Tally


def claimed_routing(step: RoundStep, claim: RoleClaim | None, tally: Tally) -> Routing | None:
    """What a role's answer said about the route, every name checked against the overview:
    an unknown name is struck, the rest counts towards the round's route. A private thread
    has no route of its own (its question has), so a role's answer there keeps none."""
    overview = step.place.overview
    if claim is None or overview is None or is_private(step.thread):
        return None
    checked = check_route(claim.names, overview)
    tally.routes.append(checked.route)
    tally.struck += len(checked.struck)
    return {"guidance": claim.guidance, "route": checked.route, "struck": list(checked.struck)}


def role_route(
    repos: BoardRepositories, thread: DiscussionThreadsRow, merged: Route, now: str
) -> tuple[DiscussionThreadsRow, dict[str, object] | None]:
    """The thread with the roles' valid routes together as its route, unless they name nothing
    or its opener or a person set one (a role moderates, it never decides); with the payload of
    the status event when the route was written."""
    if is_empty(merged) or not role_may_route(thread.route_source):
        return thread, None
    stored = route_json(merged)
    repos.threads.set_route(thread.id, route_json=stored, source="role", now=now)
    thread = thread.__replace__(route_json=stored, route_source="role", route_changed_at=now)
    return thread, {
        "status": thread.status,
        "run_state": thread.run_state or "idle",
        "route": route_view(thread),
    }


def join_routed(
    repos: BoardRepositories,
    snapshots: Sequence[RoleSnapshot],
    discussion_id: str,
    *,
    new_id: Callable[[], str],
    now: str,
) -> list[DiscussionParticipantsRow]:
    """The routed agents' snapshots added to the thread as participants, in order."""
    joined: list[DiscussionParticipantsRow] = []
    for entry in snapshots:
        row = agent_participant_row(entry, discussion_id, row_id=new_id(), now=now)
        repos.participants.add(row)
        joined.append(row)
    return joined
