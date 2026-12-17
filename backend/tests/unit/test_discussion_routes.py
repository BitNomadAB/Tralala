"""A global thread's route, on the fakes: the organisation's roles answer with guidance and a route,
Tralala counts and matches every name against the overview and strikes one that is not there, the
thread carries the valid route (and stays global without one), a routed agent with an address of
its own is asked in the same round, and only the opener or a signed-in person changes the route,
also through the worker tool ``route_discussion``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypeIs

import pytest
from pydantic import JsonValue

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden, ValidationFailure
from app.schemas.discussions import DiscussionCreate, DiscussionRouteSet
from app.services.agent_tools import route_discussion
from app.services.discussion_answers import AnswerShapeError
from app.services.discussion_routes import (
    RouteNames,
    check_route,
    merge_routes,
    read_route,
    read_routing,
    role_may_route,
)
from app.services.discussions import DiscussionService
from app.services.organisation_overview import (
    AgentLine,
    BoardLine,
    OrganisationOverview,
    RepositoryLine,
    organisation_briefing,
)
from app.services.role_answers import parse_role_answer, role_answer_schema
from app.services.runtime import Completion
from tests.unit.test_discussion_services import answer, said
from tests.unit.test_global_roles import GLOBAL, OPENER, PROJECT, World, ask, world

PERSON = ActorContext(
    actor_id="user-ada",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"discussions:read", "discussions:write"}),
)
OTHER_KEY = ActorContext(
    actor_id="key-codex",
    actor_type="agent",
    actor_name="Codex",
    scopes=frozenset({"discussions:read", "discussions:write"}),
    credential_id="cred-codex",
)
# A person's own key: a user, but through a key, so not a signed-in person.
PERSONS_KEY = ActorContext(
    actor_id="user-bo",
    actor_type="user",
    actor_name="Bo",
    scopes=frozenset({"discussions:read", "discussions:write"}),
    credential_id="cred-bo",
)

OVERVIEW = OrganisationOverview(
    boards=(
        BoardLine(
            id="board-shop", name="Shop", description="", status="active", loops=(), workers=()
        ),
        BoardLine(
            id="board-billing",
            name="Billing",
            description="",
            status="active",
            loops=(),
            workers=(),
        ),
        BoardLine(
            id="board-twin", name="Twin", description="", status="active", loops=(), workers=()
        ),
        BoardLine(
            id="board-twin-2", name="twin", description="", status="active", loops=(), workers=()
        ),
    ),
    repositories=(
        RepositoryLine(
            id="repo-api",
            name="shop-api",
            url="https://github.com/example/shop-api",
            boards=("Shop",),
        ),
    ),
    window_days=14,
    agents=(
        AgentLine(id="agent-review", name="Reviewer", role="Reviewer", reachable=True),
        AgentLine(id="agent-mute", name="Mute", role="own role", reachable=False),
    ),
)


def names(
    boards: list[str] | None = None,
    repositories: list[str] | None = None,
    agents: list[str] | None = None,
) -> RouteNames:
    return {"boards": boards or [], "repositories": repositories or [], "agents": agents or []}


# --- checking a route against the overview -------------------------------------------------------


def test_a_route_keeps_the_names_the_overview_holds_and_strikes_the_rest() -> None:
    checked = check_route(
        names(
            boards=["  shop ", "board-billing", "Nowhere"],
            repositories=["https://github.com/example/shop-api"],
            agents=["reviewer", "Ghost"],
        ),
        OVERVIEW,
    )
    assert checked.route == {
        "boards": [
            {"id": "board-shop", "name": "Shop"},
            {"id": "board-billing", "name": "Billing"},
        ],
        "repositories": [{"id": "repo-api", "name": "shop-api"}],
        "agents": [{"id": "agent-review", "name": "Reviewer"}],
    }
    assert checked.struck == ("Nowhere", "Ghost")


def test_a_name_two_entries_share_is_struck_and_a_repeated_one_counts_once() -> None:
    checked = check_route(names(boards=["TWIN", "Shop", "shop", ""]), OVERVIEW)
    assert checked.route["boards"] == [{"id": "board-shop", "name": "Shop"}]
    assert checked.struck == ("TWIN", "")


def test_without_a_valid_name_the_route_is_empty() -> None:
    checked = check_route(names(boards=["Mars"], repositories=["moon.git"]), OVERVIEW)
    assert merge_routes([checked.route]) == {"boards": [], "repositories": [], "agents": []}
    assert checked.struck == ("Mars", "moon.git")


def test_the_routes_of_a_round_merge_in_order_each_entry_once() -> None:
    first = check_route(names(boards=["Shop"]), OVERVIEW).route
    second = check_route(names(boards=["Billing", "Shop"], agents=["Reviewer"]), OVERVIEW).route
    merged = merge_routes([first, second])
    assert [point["name"] for point in merged["boards"]] == ["Shop", "Billing"]
    assert [point["name"] for point in merged["agents"]] == ["Reviewer"]


def test_a_role_routes_only_while_no_opener_or_person_has() -> None:
    assert role_may_route(None) and role_may_route("role")
    assert not role_may_route("opener") and not role_may_route("person")


def test_a_stored_route_that_cannot_be_read_is_no_route() -> None:
    assert read_route("not json") == {"boards": [], "repositories": [], "agents": []}
    assert read_route('{"boards": [{"id": 1}]}')["boards"] == []
    assert read_routing("{}") is None


def test_the_briefing_names_the_agents_a_route_may_point_at() -> None:
    text = organisation_briefing(OVERVIEW, "Q")
    assert "- Reviewer (Reviewer; can be asked)" in text
    assert "- Mute (own role; cannot be asked from here)" in text


# --- the roles' answer form -----------------------------------------------------------------------


def role_text(**fields: object) -> str:
    payload: dict[str, object] = {
        "position": "yes",
        "recommendation": "Ask the shop team first.",
        "confidence": "high",
        "reasoning": "The shop board owns the checkout.",
        "guidance": "This belongs to the shop team. Ask them on their board.",
        "route": {"boards": ["Shop"]},
    }
    payload.update(fields)
    return json.dumps(payload)


def test_a_role_answer_carries_guidance_and_the_names_as_written() -> None:
    parsed = parse_role_answer(role_text(route={"boards": ["Shop", "Mars"], "agents": []}))
    assert parsed.answer["position"] == "yes"
    assert parsed.content == "The shop board owns the checkout."
    assert parsed.claim is not None
    assert parsed.claim.guidance == "This belongs to the shop team. Ask them on their board."
    assert parsed.claim.names == names(boards=["Shop", "Mars"])


def test_a_role_answer_without_guidance_or_with_code_in_it_is_refused_field_by_field() -> None:
    with pytest.raises(AnswerShapeError) as missing:
        parse_role_answer(role_text(guidance=""))
    assert [(item.field, item.rule) for item in missing.value.findings] == [
        ("guidance", "missing")
    ]
    with pytest.raises(AnswerShapeError) as plain:
        parse_role_answer(role_text(guidance="Change Banner.tsx first."))
    assert ("guidance", "file_path") in [(item.field, item.rule) for item in plain.value.findings]


def test_a_route_is_counted_and_typed_but_never_judged() -> None:
    with pytest.raises(AnswerShapeError) as many:
        parse_role_answer(role_text(route={"boards": ["A", "B", "C", "D"]}))
    assert [(item.field, item.rule) for item in many.value.findings] == [
        ("route.boards", "too_many")
    ]
    with pytest.raises(AnswerShapeError) as shape:
        parse_role_answer(role_text(route=["Shop"]))
    assert [(item.field, item.rule) for item in shape.value.findings] == [("route", "type")]
    # No route at all is a valid answer: the thread then stays global.
    parsed = parse_role_answer(role_text(route=None))
    assert parsed.claim is not None and parsed.claim.names == names()


def test_the_role_schema_adds_guidance_and_route_to_the_standard() -> None:
    schema = role_answer_schema()
    assert schema["name"] == "organisation_role_answer"
    properties = schema["schema"]["properties"]
    assert isinstance(properties, dict)
    assert {"position", "guidance", "route"} <= set(properties)
    required = schema["schema"]["required"]
    assert isinstance(required, list) and "guidance" in required


# --- a round on a global thread -------------------------------------------------------------------


@dataclass
class Routed:
    w: World
    thread_id: str
    run_id: str


def routed_world(settings: Settings) -> Routed:
    w = world(settings)
    w.engine.role_snapshot = w.discussions.agent.role_snapshot
    thread_id = str(ask(w)["id"])
    (run,) = w.boards[GLOBAL].state.runs.values()
    return Routed(w, thread_id, run.id)


def routed(text: str, guidance: str, route: Mapping[str, list[str]] | None) -> Completion:
    """A role's answer: the standard one with ``text`` as its reasoning, a guidance and a route."""
    return answer(text, guidance=guidance, route=dict(route) if route is not None else None)


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def messages_of(thread: Mapping[str, object]) -> list[Mapping[str, object]]:
    messages = thread["messages"]
    assert _is_list(messages)
    return [message for message in messages if _is_mapping(message)]


def run_round(r: Routed) -> None:
    r.w.engine.run_round(
        GLOBAL, discussion_id=r.thread_id, run_id=r.run_id, round_number=1, token_budget=None
    )


def test_a_role_answer_that_names_a_board_routes_the_thread_and_strikes_the_unknown(
    settings: Settings,
) -> None:
    r = routed_world(settings)
    r.w.agents.scripts = {
        "agent-arch": [
            routed(
                "Shop owns it.", "Ask the shop team.", {"boards": ["shop"], "repositories": ["x"]}
            )
        ],
        "agent-coord": [routed("Agreed.", "Ask the shop team.", {"boards": ["Mars"]})],
    }
    run_round(r)
    assert [schema and schema["name"] for schema in r.w.agents.schemas] == [
        "organisation_role_answer",
        "organisation_role_answer",
    ]
    assert "Tralala checks every name against the overview" in str(r.w.agents.prompts[0])
    thread = r.w.discussions.get(GLOBAL, discussion_id=r.thread_id, reader=PERSON)
    assert thread.get("route") == {
        "boards": [{"id": PROJECT, "name": "Shop"}],
        "repositories": [],
        "agents": [],
        "source": "role",
        "changed_at": "2026-12-02T09:00:00Z",
    }
    routings = [message["routing"] for message in messages_of(thread)]
    assert routings[1:] == [
        {
            "guidance": "Ask the shop team.",
            "route": {
                "boards": [{"id": PROJECT, "name": "Shop"}],
                "repositories": [],
                "agents": [],
            },
            "struck": ["x"],
        },
        {
            "guidance": "Ask the shop team.",
            "route": {"boards": [], "repositories": [], "agents": []},
            "struck": ["Mars"],
        },
    ]
    assert routings[0] is None  # the opener's question


def test_without_a_valid_name_the_thread_stays_global(settings: Settings) -> None:
    r = routed_world(settings)
    r.w.agents.scripts = {
        "agent-arch": [routed("No idea.", "Nobody owns it yet.", {"boards": ["X"]})],
        "agent-coord": [routed("Same.", "Keep it here for now.", None)],
    }
    run_round(r)
    route = r.w.discussions.get(GLOBAL, discussion_id=r.thread_id, reader=PERSON).get("route")
    assert route == {
        "boards": [],
        "repositories": [],
        "agents": [],
        "source": None,
        "changed_at": None,
    }


def test_a_routed_agent_with_an_address_is_asked_in_the_same_round(settings: Settings) -> None:
    r = routed_world(settings)
    r.w.agents.scripts = {
        "agent-arch": [routed("Lead knows.", "Ask Lead.", {"agents": ["Lead"]})],
        "agent-coord": [routed("Yes.", "Ask Lead.", {"agents": ["lead"]})],
        "agent-lead": [answer("I own the payment API.", "yes")],
    }
    run_round(r)
    assert r.w.agents.calls == ["agent-arch", "agent-coord", "agent-lead"]
    # The routed agent answers in the standard: it is not one of the organisation's roles.
    assert r.w.agents.schemas[2] is not None and r.w.agents.schemas[2]["name"] == (
        "discussion_answer"
    )
    joined = [
        p for p in r.w.boards[GLOBAL].state.participants if p.participant_id == "agent-lead"
    ]
    assert len(joined) == 1
    assert joined[0].role_template_name == "Lead Developer"
    assert joined[0].system_prompt_sha256
    thread = r.w.discussions.get(GLOBAL, discussion_id=r.thread_id, reader=PERSON)
    route = thread.get("route")
    assert isinstance(route, dict) and route["agents"] == [{"id": "agent-lead", "name": "Lead"}]


def test_a_route_a_person_set_is_not_changed_by_the_roles(settings: Settings) -> None:
    r = routed_world(settings)
    r.w.discussions.set_route(
        PERSON, GLOBAL, discussion_id=r.thread_id, payload=DiscussionRouteSet(boards=["Billing"])
    )
    r.w.agents.scripts = {
        "agent-arch": [routed("Shop.", "Ask the shop team.", {"boards": ["Shop"]})],
        "agent-coord": [routed("Shop.", "Ask the shop team.", {"boards": ["Shop"]})],
    }
    run_round(r)
    route = r.w.discussions.get(GLOBAL, discussion_id=r.thread_id, reader=PERSON).get("route")
    assert isinstance(route, dict)
    assert route["boards"] == [{"id": "22222222-2222-4222-8222-222222222222", "name": "Billing"}]
    assert route["source"] == "person"


# --- who changes the route ------------------------------------------------------------------------


def test_the_opener_and_a_person_change_the_route_and_another_key_may_not(
    settings: Settings,
) -> None:
    r = routed_world(settings)
    by_opener = r.w.discussions.set_route(
        OPENER,
        GLOBAL,
        discussion_id=r.thread_id,
        payload=DiscussionRouteSet(repositories=["shop-api"]),
    )
    route = by_opener.get("route")
    assert isinstance(route, dict)
    assert route["repositories"] == [{"id": "repo-api", "name": "shop-api"}]
    assert route["source"] == "opener"
    for stranger in (OTHER_KEY, PERSONS_KEY):
        with pytest.raises(Forbidden) as refused:
            r.w.discussions.set_route(
                stranger,
                GLOBAL,
                discussion_id=r.thread_id,
                payload=DiscussionRouteSet(boards=["Shop"]),
            )
        assert refused.value.code == "not_opener"
    cleared = r.w.discussions.set_route(
        PERSON, GLOBAL, discussion_id=r.thread_id, payload=DiscussionRouteSet()
    )
    route = cleared.get("route")
    assert isinstance(route, dict)
    assert (route["boards"], route["repositories"], route["source"]) == ([], [], "person")


def test_a_name_the_overview_lacks_is_refused_to_a_person(settings: Settings) -> None:
    r = routed_world(settings)
    with pytest.raises(ValidationFailure) as refused:
        r.w.discussions.set_route(
            PERSON,
            GLOBAL,
            discussion_id=r.thread_id,
            payload=DiscussionRouteSet(boards=["Shop", "Mars"]),
        )
    assert refused.value.code == "route_unknown"
    assert refused.value.details == {"field": "route", "unknown": ["Mars"]}


def test_a_thread_outside_the_global_threads_has_no_route(settings: Settings) -> None:
    r = routed_world(settings)
    payload = DiscussionCreate.model_validate(
        {
            "title": "Status",
            "goal": "Anyone?",
            "human_goal": "Anyone?",
            "mode": "manual",
            "participant_ids": [],
        }
    )
    created = r.w.discussions.create(OPENER, PROJECT, payload)
    assert "route" not in created and "route_json" not in created
    with pytest.raises(Conflict) as refused:
        r.w.discussions.set_route(
            OPENER,
            PROJECT,
            discussion_id=str(created["id"]),
            payload=DiscussionRouteSet(boards=["Shop"]),
        )
    assert refused.value.code == "route_not_global"


def test_routing_to_an_agent_with_an_address_makes_it_a_participant(settings: Settings) -> None:
    r = routed_world(settings)
    r.w.discussions.set_route(
        PERSON, GLOBAL, discussion_id=r.thread_id, payload=DiscussionRouteSet(agents=["Lead"])
    )
    ids = [p.participant_id for p in r.w.boards[GLOBAL].state.participants]
    assert sorted(ids) == ["agent-arch", "agent-coord", "agent-lead"]


# --- the worker tool ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tools:
    discussion: DiscussionService


def test_route_discussion_lets_the_opening_key_route_and_refuses_another(
    settings: Settings,
) -> None:
    r = routed_world(settings)
    arguments: dict[str, JsonValue] = {
        "board_id": GLOBAL,
        "discussion_id": r.thread_id,
        "boards": ["Shop"],
    }
    view = route_discussion(Tools(r.w.discussions), OPENER, arguments)
    route = view["route"]
    assert isinstance(route, dict)
    assert route["boards"] == [{"id": PROJECT, "name": "Shop"}]
    assert route["source"] == "opener"
    with pytest.raises(Forbidden):
        route_discussion(Tools(r.w.discussions), OTHER_KEY, arguments)
    with pytest.raises(ValidationFailure) as too_many:
        route_discussion(
            Tools(r.w.discussions), OPENER, {**arguments, "boards": ["A", "B", "C", "D"]}
        )
    assert too_many.value.details == {"argument": "boards"}


def test_a_failed_role_answer_keeps_no_routing(settings: Settings) -> None:
    r = routed_world(settings)
    r.w.agents.scripts = {"agent-arch": [said("I think shop.", 3), said("Still prose.", 3)]}
    run_round(r)
    thread = r.w.discussions.get(GLOBAL, discussion_id=r.thread_id, reader=PERSON)
    assert all(message["routing"] is None for message in messages_of(thread))
