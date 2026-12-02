"""A global thread's route: where the question belongs, checked against the overview.

The organisation's roles answer a global thread with guidance and a route that names project
boards, code repositories and registered agents (``role_answers``). Tralala never takes such a
name on trust: ``check_route`` counts and matches it against the installation's overview
(``organisation_overview``), a board by its name or id, a repository by its name or address, an
agent by its name or id, case and spacing aside. A name that is not there, or that two entries
share, is struck; it is never judged by a model. Without a valid name the thread stays global.

The route is stored on the thread (``discussion_threads.route_json``) with who set it
(``route_source``): ``role`` when the roles' answers set it, ``opener`` when the key that opened
the thread changed it, ``person`` when a signed-in person did. A role moderates and never decides:
its answer sets the route only while nobody else has (``role_may_route``). The opener or a
signed-in person changes it (``ensure_may_route``, ``403 not_opener`` for anyone else), and a name
they give that the overview does not hold is refused (``422 route_unknown``) rather than struck,
because they can correct it at once.

A routed agent that is a registered agent with an address of its own (``AgentLine.reachable``)
joins the thread as a participant with its role snapshot, so a round asks it: the round that
routed to it asks it at once, after the roles (``Orchestrator``).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal, TypedDict, TypeIs

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.errors import Conflict, Forbidden, ValidationFailure
from ..db.generated.board import DiscussionParticipantsRow, DiscussionThreadsRow
from .agents import RoleSnapshot
from .organisation_overview import OrganisationOverview

type RouteSource = Literal["role", "opener", "person"]

ROUTE_KINDS: Final = ("boards", "repositories", "agents")
ROUTE_ITEMS: Final = 3
"""The most names a route holds of each kind: the answer form's limit, and the thread's."""
NAME_CHARS: Final = 200
NOT_GLOBAL: Final = "route_not_global"
UNKNOWN: Final = "route_unknown"


class RoutePoint(TypedDict):
    """One entry of a route: the registry's id and the name it had when it was routed."""

    id: str
    name: str


class Route(TypedDict):
    boards: list[RoutePoint]
    repositories: list[RoutePoint]
    agents: list[RoutePoint]


class RouteNames(TypedDict):
    """A route as someone wrote it: names (or ids) of each kind, not yet checked."""

    boards: list[str]
    repositories: list[str]
    agents: list[str]


class RouteView(TypedDict):
    """The route a thread answers: its three lists, who set it and when; empty lists and no
    source while the thread is not routed."""

    boards: list[RoutePoint]
    repositories: list[RoutePoint]
    agents: list[RoutePoint]
    source: str | None
    changed_at: str | None


class Routing(TypedDict):
    """What a role's answer said about where the question belongs, as the message keeps it: its
    guidance, the route as checked and the names that were struck."""

    guidance: str
    route: Route
    struck: list[str]


@dataclass(frozen=True, slots=True)
class RoleClaim:
    """What a role's answer states beside its position, before Tralala checks a name."""

    guidance: str
    names: RouteNames


@dataclass(frozen=True, slots=True)
class RouteCheck:
    route: Route
    struck: tuple[str, ...]


def empty_route() -> Route:
    return {"boards": [], "repositories": [], "agents": []}


def no_names() -> RouteNames:
    return {"boards": [], "repositories": [], "agents": []}


def is_empty(route: Route) -> bool:
    return not (route["boards"] or route["repositories"] or route["agents"])


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


type _Entry = tuple[RoutePoint, tuple[str, ...]]


def _entries(overview: OrganisationOverview) -> dict[str, list[_Entry]]:
    """Each kind's entries with the keys a name may match: the name and the id, a repository's
    address too."""
    return {
        "boards": [
            ({"id": board.id, "name": board.name}, (board.name, board.id))
            for board in overview.boards
        ],
        "repositories": [
            ({"id": repo.id, "name": repo.name}, (repo.name, repo.url, repo.id))
            for repo in overview.repositories
        ],
        "agents": [
            ({"id": agent.id, "name": agent.name}, (agent.name, agent.id))
            for agent in overview.agents
        ],
    }


def _match(name: str, entries: Sequence[_Entry]) -> RoutePoint | None:
    """The one entry the name names; None when none does or more than one does."""
    folded = _fold(name)
    if not folded:
        return None
    found = {
        point["id"]: point
        for point, keys in entries
        if any(_fold(key) == folded for key in keys if key)
    }
    return next(iter(found.values())) if len(found) == 1 else None


def check_route(names: RouteNames, overview: OrganisationOverview) -> RouteCheck:
    """The route the names hold, each matched against the overview; a name that matches no entry,
    or more than one, is struck. Each kind keeps its first ``ROUTE_ITEMS`` entries, once each."""
    entries = _entries(overview)
    route = empty_route()
    struck: list[str] = []
    for kind in ROUTE_KINDS:
        kept: list[RoutePoint] = route[kind]
        for name in names[kind]:
            point = _match(name, entries[kind])
            if point is None:
                struck.append(name)
            elif all(point["id"] != entry["id"] for entry in kept) and len(kept) < ROUTE_ITEMS:
                kept.append(point)
    return RouteCheck(route=route, struck=tuple(struck))


def merge_routes(routes: Iterable[Route]) -> Route:
    """The routes of one round together, in the order they came, each entry once and each kind
    held to ``ROUTE_ITEMS``."""
    merged = empty_route()
    for route in routes:
        for kind in ROUTE_KINDS:
            kept: list[RoutePoint] = merged[kind]
            for point in route[kind]:
                if all(point["id"] != entry["id"] for entry in kept) and len(kept) < ROUTE_ITEMS:
                    kept.append(point)
    return merged


def role_may_route(source: str | None) -> bool:
    """A role's answer sets the route only while no opener or person has set it."""
    return source is None or source == "role"


def reachable_agents(route: Route, overview: OrganisationOverview) -> list[str]:
    """The routed agents that are registered agents with an address of their own, by id."""
    reachable = {agent.id for agent in overview.agents if agent.reachable}
    return [point["id"] for point in route["agents"] if point["id"] in reachable]


def _is_object(value: JsonValue) -> TypeIs[dict[str, JsonValue]]:
    return isinstance(value, dict)


def _points(value: JsonValue) -> list[RoutePoint]:
    if not isinstance(value, list):
        return []
    points: list[RoutePoint] = []
    for entry in value:
        if _is_object(entry):
            point_id = entry.get("id")
            name = entry.get("name")
            if isinstance(point_id, str) and isinstance(name, str):
                points.append({"id": point_id, "name": name})
    return points


def route_json(route: Route) -> str:
    """The route as the thread stores it; ``{}`` for no route."""
    return "{}" if is_empty(route) else json.dumps(route)


def read_route(stored: str) -> Route:
    """A stored route; anything unreadable reads as no route."""
    try:
        payload: JsonValue = json.loads(stored or "{}")
    except ValueError:
        return empty_route()
    if not _is_object(payload):
        return empty_route()
    return {
        "boards": _points(payload.get("boards")),
        "repositories": _points(payload.get("repositories")),
        "agents": _points(payload.get("agents")),
    }


def route_view(thread: DiscussionThreadsRow) -> RouteView:
    route = read_route(thread.route_json)
    return {**route, "source": thread.route_source, "changed_at": thread.route_changed_at}


def read_routing(stored: str) -> Routing | None:
    """What a role's stored answer said about the route; None for every other message."""
    try:
        payload: JsonValue = json.loads(stored or "{}")
    except ValueError:
        return None
    routing = payload.get("routing") if _is_object(payload) else None
    if not _is_object(routing):
        return None
    guidance = routing.get("guidance")
    struck = routing.get("struck")
    route = routing.get("route")
    return {
        "guidance": guidance if isinstance(guidance, str) else "",
        "route": read_route(json.dumps(route)) if _is_object(route) else empty_route(),
        "struck": [name for name in struck if isinstance(name, str)]
        if isinstance(struck, list)
        else [],
    }


def ensure_may_route(actor: ActorContext, thread: DiscussionThreadsRow) -> None:
    """The opener (a person or a key) or a signed-in person changes the route; another key may
    not (``403 not_opener``)."""
    signed_in = actor.is_user and actor.credential_id is None
    if not (actor.actor_id == thread.created_by_actor_id or signed_in):
        raise Forbidden(
            "Only the one who opened the discussion, or a person, can change its route",
            code="not_opener",
            details={"discussion_id": thread.id},
        )


def source_of(actor: ActorContext) -> RouteSource:
    """Who a change of the route was: a signed-in person, else the opener's key."""
    return "person" if actor.is_user and actor.credential_id is None else "opener"


def ensure_global(on_global: bool, discussion_id: str) -> None:
    if not on_global:
        raise Conflict(
            "Only a thread in the global threads has a route",
            code=NOT_GLOBAL,
            details={"discussion_id": discussion_id},
        )


def checked_or_refused(names: RouteNames, overview: OrganisationOverview) -> Route:
    """The route a person or an opener gave, every name matched; one that is not in the overview
    is ``422 route_unknown`` with the names it could not place."""
    checked = check_route(names, overview)
    if checked.struck:
        raise ValidationFailure(
            "The route names something that is not in the overview",
            code=UNKNOWN,
            details={"field": "route", "unknown": list(checked.struck)},
        )
    return checked.route


def participant_row(
    snapshot: RoleSnapshot, discussion_id: str, *, row_id: str, now: str
) -> DiscussionParticipantsRow:
    """An agent taking part in a thread with its role as it is now (AGENTS.md rule 11)."""
    return DiscussionParticipantsRow(
        id=row_id,
        discussion_id=discussion_id,
        participant_id=snapshot["agent_id"],
        participant_type="agent",
        display_name=snapshot["agent_name"],
        role_template_id=snapshot["role_template_id"],
        role_template_name=snapshot["role_template_name"],
        role_template_updated_at=snapshot["role_template_updated_at"],
        role_source=snapshot["role_source"],
        system_prompt=snapshot["system_prompt"],
        system_prompt_sha256=snapshot["system_prompt_sha256"],
        snapshot_at=now,
        joined_at=now,
    )


def joining(
    agent_ids: Sequence[str],
    present: Iterable[str],
    snapshot: Callable[[str], RoleSnapshot],
) -> list[RoleSnapshot]:
    """The snapshots of the routed agents that do not take part yet."""
    taken = set(present)
    return [snapshot(agent_id) for agent_id in dict.fromkeys(agent_ids) if agent_id not in taken]


__all__ = [
    "NAME_CHARS",
    "NOT_GLOBAL",
    "ROUTE_ITEMS",
    "ROUTE_KINDS",
    "UNKNOWN",
    "RoleClaim",
    "Route",
    "RouteCheck",
    "RouteNames",
    "RoutePoint",
    "RouteSource",
    "RouteView",
    "Routing",
    "check_route",
    "checked_or_refused",
    "empty_route",
    "ensure_global",
    "ensure_may_route",
    "is_empty",
    "joining",
    "merge_routes",
    "no_names",
    "participant_row",
    "reachable_agents",
    "read_route",
    "read_routing",
    "role_may_route",
    "route_json",
    "route_view",
    "source_of",
]
