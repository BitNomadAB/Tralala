"""Who a routed global thread reaches, on the fakes: a key that worked with a routed board within
the window gets its open question in the notices as ``routed_question`` and any other key none;
before a route, and with a route whose boards are archived, deleted or absent, every key gets it
as before; a key outside the route is refused when it writes in the thread (``403
routed_elsewhere``, naming the boards), while the opener, a person and a key inside the route
never are."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest
from pydantic import JsonValue

from app.api.llms_documents import workflow_md
from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Forbidden
from app.db.generated.board import DiscussionMessagesRow
from app.db.generated.registry import BoardWorkRow
from app.repositories.discussions import NoticeThread
from app.schemas.discussions import DiscussionMessageCreate, DiscussionRouteSet
from app.services.agent_tools import NOTICES_RULE, reply_discussion, tool_catalog
from app.services.board_work import BoardReach
from app.services.discussion_notices import Notices, reason_of
from app.services.discussion_route_access import (
    ROUTED_ELSEWHERE,
    ROUTED_QUESTION,
    ensure_route_admits,
    routed_boards,
)
from app.services.discussions import DiscussionService
from app.services.runs import RunService
from tests.unit.fakes.board import discussion_row
from tests.unit.fakes.registry import actor_row
from tests.unit.test_global_roles import (
    ARCHIVED,
    BILLING,
    GLOBAL,
    OPENER,
    PROJECT,
    World,
    ask,
    world,
)
from tests.unit.test_instruction_files import REPO_ROOT

READ_WRITE = frozenset({"discussions:read", "discussions:write"})
# A key that works with the Shop board, one that works with Billing, and one that worked with Shop
# before the window.
SHOP_KEY = ActorContext(
    actor_id="key-shop",
    actor_type="agent",
    actor_name="Shop agent",
    scopes=READ_WRITE,
    credential_id="cred-shop",
)
BILLING_KEY = ActorContext(
    actor_id="key-billing",
    actor_type="agent",
    actor_name="Billing agent",
    scopes=READ_WRITE,
    credential_id="cred-billing",
)
STALE_KEY = ActorContext(
    actor_id="key-stale",
    actor_type="agent",
    actor_name="Old agent",
    scopes=READ_WRITE,
    credential_id="cred-stale",
)
PERSON = ActorContext(
    actor_id="user-ada", actor_type="user", actor_name="Ada", scopes=READ_WRITE, role="member"
)
# A person's own key with the right to decide discussions: a user, but through a key.
PERSONS_KEY = ActorContext(
    actor_id="user-bo",
    actor_type="user",
    actor_name="Bo",
    scopes=READ_WRITE | {"discussions:admin"},
    credential_id="cred-bo",
)


@dataclass(frozen=True)
class Tools:
    """The attributes of the composition root ``reply_discussion`` uses."""

    discussion: DiscussionService
    run: RunService


def messages(w: World) -> list[DiscussionMessagesRow]:
    return list(w.boards[GLOBAL].state.discussion_messages)


def routed_world(settings: Settings) -> tuple[World, str]:
    """A global thread the opening key asked, without the roles, with the keys' work recorded:
    Shop's key and Billing's key within the window, the stale key 20 days before it ends."""
    w = world(settings, roles=False)
    for key in (SHOP_KEY, BILLING_KEY, STALE_KEY, OPENER):
        w.registry.actors[key.actor_id] = actor_row(key.actor_id, type_="agent")
    assert w.work.record(actor_id=SHOP_KEY.actor_id, board_id=PROJECT)
    assert w.work.record(actor_id=BILLING_KEY.actor_id, board_id=BILLING)
    w.registry.board_work[(STALE_KEY.actor_id, PROJECT)] = BoardWorkRow(
        actor_id=STALE_KEY.actor_id, board_id=PROJECT, worked_at="2026-11-12T09:00:00Z"
    )
    return w, str(ask(w)["id"])


def route_to_shop(w: World, thread_id: str) -> None:
    w.discussions.set_route(
        PERSON, GLOBAL, discussion_id=thread_id, payload=DiscussionRouteSet(boards=["Shop"])
    )


def global_reasons(w: World, actor: ActorContext) -> list[tuple[str, str]]:
    found: Notices | None = w.discussions.global_notices(actor)
    if found is None:
        return []
    return [(entry["discussion_id"], entry["reason"]) for entry in found["threads"]]


def say(w: World, actor: ActorContext, thread_id: str, content: str = "Shop owns it.") -> None:
    w.discussions.add_message(
        actor,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(content=content, human_content=content),
    )


# --- acceptance 1: the routed key gets the notice, another key none ------------------------------


def test_a_key_that_worked_with_the_routed_board_gets_the_routed_question_and_no_other_key(
    settings: Settings,
) -> None:
    w, thread_id = routed_world(settings)
    route_to_shop(w, thread_id)
    assert global_reasons(w, SHOP_KEY) == [(thread_id, ROUTED_QUESTION)]
    # A call that names the routed board carries it too, beside that board's own notices.
    on_shop = w.discussions.notices(SHOP_KEY, PROJECT)
    assert on_shop is not None
    assert [(t["board_id"], t["reason"]) for t in on_shop["threads"]] == [
        (GLOBAL, ROUTED_QUESTION)
    ]
    assert global_reasons(w, BILLING_KEY) == []
    assert w.discussions.notices(BILLING_KEY, BILLING) is None
    # Work before the window does not count.
    assert global_reasons(w, STALE_KEY) == []
    # Read, it leaves the routed key's notices as an open question does.
    w.discussions.mark_read(SHOP_KEY, GLOBAL, discussion_id=thread_id)
    assert global_reasons(w, SHOP_KEY) == []


def test_the_opener_key_keeps_its_notices_outside_the_route(settings: Settings) -> None:
    w, thread_id = routed_world(settings)
    route_to_shop(w, thread_id)
    say(w, SHOP_KEY, thread_id)
    assert global_reasons(w, OPENER) == [(thread_id, "answer")]


# --- acceptance 2: without a valid route every key gets it as before -----------------------------


def test_a_thread_without_a_route_gives_every_key_the_open_question(settings: Settings) -> None:
    w, thread_id = routed_world(settings)
    for key in (SHOP_KEY, BILLING_KEY, STALE_KEY):
        assert global_reasons(w, key) == [(thread_id, "open_question")], key.actor_id
    assert global_reasons(w, PERSON) == [(thread_id, "open_question")]


def test_a_route_whose_boards_are_archived_or_deleted_reaches_every_key(
    settings: Settings,
) -> None:
    w, thread_id = routed_world(settings)
    route_to_shop(w, thread_id)
    w.registry.boards[PROJECT] = w.registry.boards[PROJECT].__replace__(status="archived")
    assert global_reasons(w, BILLING_KEY) == [(thread_id, "open_question")]
    # The key that worked with the archived board is just one key among all.
    assert global_reasons(w, SHOP_KEY) == [(thread_id, "open_question")]
    del w.registry.boards[PROJECT]
    assert global_reasons(w, BILLING_KEY) == [(thread_id, "open_question")]
    say(w, BILLING_KEY, thread_id, "Then I take it.")


def test_a_route_to_repositories_or_agents_alone_names_no_board_and_narrows_nothing(
    settings: Settings,
) -> None:
    w, thread_id = routed_world(settings)
    w.discussions.set_route(
        PERSON,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionRouteSet(repositories=["shop-api"]),
    )
    assert global_reasons(w, BILLING_KEY) == [(thread_id, "open_question")]
    say(w, BILLING_KEY, thread_id, "I call that API too.")


def test_a_person_still_sees_a_routed_question_as_an_open_question(settings: Settings) -> None:
    w, thread_id = routed_world(settings)
    route_to_shop(w, thread_id)
    assert global_reasons(w, PERSON) == [(thread_id, "open_question")]


# --- acceptance 3: a key outside the route is refused, a person never -----------------------------


def test_a_key_outside_the_route_is_refused_with_the_routed_boards_named(
    settings: Settings,
) -> None:
    w, thread_id = routed_world(settings)
    w.discussions.set_route(
        PERSON,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionRouteSet(boards=["Shop", "Billing"]),
    )
    with pytest.raises(Forbidden) as both:
        say(w, STALE_KEY, thread_id)
    assert both.value.message.startswith("This question was routed to Shop, Billing.")
    # Billing is archived: it is no longer where the question was routed, and the key that worked
    # with it is outside the route.
    w.registry.boards[BILLING] = w.registry.boards[BILLING].__replace__(status="archived")
    for key in (BILLING_KEY, STALE_KEY):
        with pytest.raises(Forbidden) as refused:
            say(w, key, thread_id)
        assert refused.value.status_code == 403
        assert refused.value.code == ROUTED_ELSEWHERE
        assert refused.value.message == (
            "This question was routed to Shop. Only a key that works with one of those boards, "
            "the one who asked and a person can write in it"
        )
        assert refused.value.details == {
            "discussion_id": thread_id,
            "routed_to": [{"id": PROJECT, "name": "Shop"}],
        }
    assert all(m.author_actor_id != BILLING_KEY.actor_id for m in messages(w))


def test_every_write_path_of_a_key_outside_the_route_is_refused(settings: Settings) -> None:
    w, thread_id = routed_world(settings)
    route_to_shop(w, thread_id)
    arguments: dict[str, JsonValue] = {
        "board_id": GLOBAL,
        "discussion_id": thread_id,
        "for_ai": "Mine.",
        "for_you": "Mine.",
    }
    with pytest.raises(Forbidden) as by_tool:
        reply_discussion(Tools(w.discussions, w.runs), BILLING_KEY, arguments)
    assert by_tool.value.code == ROUTED_ELSEWHERE
    with pytest.raises(Forbidden) as by_round:
        w.runs.start(BILLING_KEY, GLOBAL, discussion_id=thread_id, rounds=1)
    assert by_round.value.code == ROUTED_ELSEWHERE
    outsider = PERSONS_KEY
    with pytest.raises(Forbidden) as by_review:
        w.discussions.review(outsider, GLOBAL, discussion_id=thread_id, decision="approve")
    assert by_review.value.code == ROUTED_ELSEWHERE
    w.discussions.close(OPENER, GLOBAL, discussion_id=thread_id)
    with pytest.raises(Forbidden) as by_reopen:
        w.discussions.reopen(outsider, GLOBAL, discussion_id=thread_id)
    assert by_reopen.value.code == ROUTED_ELSEWHERE


def test_a_key_inside_the_route_the_opener_and_a_person_write(settings: Settings) -> None:
    w, thread_id = routed_world(settings)
    route_to_shop(w, thread_id)
    say(w, SHOP_KEY, thread_id, "Shop owns it.")
    say(w, OPENER, thread_id, "Thanks.")
    say(w, PERSON, thread_id, "Agreed.")
    w.discussions.close(OPENER, GLOBAL, discussion_id=thread_id)
    w.discussions.reopen(OPENER, GLOBAL, discussion_id=thread_id)
    authors = [m.author_actor_id for m in messages(w)]
    assert authors[-3:] == [SHOP_KEY.actor_id, OPENER.actor_id, PERSON.actor_id]


def test_a_person_is_never_refused(settings: Settings) -> None:
    w, thread_id = routed_world(settings)
    route_to_shop(w, thread_id)
    say(w, PERSON, thread_id, "I answer anyway.")
    w.discussions.close(OPENER, GLOBAL, discussion_id=thread_id)
    w.discussions.reopen(PERSON, GLOBAL, discussion_id=thread_id)


# --- the pure rules -------------------------------------------------------------------------------


def reach(*, worked: frozenset[str] = frozenset()) -> BoardReach:
    return BoardReach(
        global_id=GLOBAL, live={PROJECT: "Shop", BILLING: "Billing"}, worked=worked
    )


def test_the_reason_of_an_open_question_follows_the_route() -> None:
    stranger = NoticeThread(
        thread=discussion_row("t"),
        involved=False,
        marked=False,
        news=False,
        news_after_closed=False,
        run_failed=False,
    )
    assert reason_of(stranger) == "open_question"
    assert reason_of(stranger.__replace__(route_valid=True)) is None
    assert reason_of(stranger.__replace__(route_valid=True, routed_here=True)) == ROUTED_QUESTION
    # The facts that come first keep their order.
    involved = stranger.__replace__(involved=True, news=True, route_valid=True)
    assert reason_of(involved) == "answer"


def test_the_routed_boards_are_the_live_ones_under_their_names_now() -> None:
    route = {
        "boards": [
            {"id": ARCHIVED, "name": "Old"},
            {"id": PROJECT, "name": "Web shop"},
            {"id": "gone", "name": "Gone"},
        ],
        "repositories": [],
        "agents": [],
    }
    thread = discussion_row("t").__replace__(route_json=json.dumps(route))
    assert routed_boards(thread, reach()) == [{"id": PROJECT, "name": "Shop"}]
    assert routed_boards(thread.__replace__(route_json="not json"), reach()) == []


def test_the_refusal_names_every_routed_board_and_no_key_inside_is_refused() -> None:
    route = {
        "boards": [{"id": PROJECT, "name": "Shop"}, {"id": BILLING, "name": "Billing"}],
        "repositories": [],
        "agents": [],
    }
    thread = discussion_row("t").__replace__(
        route_json=json.dumps(route), created_by_actor_id=OPENER.actor_id
    )
    with pytest.raises(Forbidden) as refused:
        ensure_route_admits(STALE_KEY, thread, reach())
    assert refused.value.message.startswith("This question was routed to Shop, Billing.")
    ensure_route_admits(STALE_KEY, thread, reach(worked=frozenset({BILLING})))
    ensure_route_admits(OPENER, thread, reach())
    ensure_route_admits(PERSON, thread, reach())


# --- the texts ------------------------------------------------------------------------------------


def test_the_new_reason_and_the_refusal_are_in_the_texts_an_agent_and_a_person_read(
    settings: Settings,
) -> None:
    assert "routed to a board you work with" in NOTICES_RULE
    assert ROUTED_QUESTION in workflow_md(settings)
    catalogue = tool_catalog()
    for name in ("reply_discussion", "reopen_discussion", "ask_globally", "route_discussion"):
        assert ROUTED_ELSEWHERE in catalogue[name].description or (
            ROUTED_QUESTION in catalogue[name].description
        ), name
    usage = (REPO_ROOT / "public_docs" / "Agent_usage.md").read_text(encoding="utf-8")
    api = (REPO_ROOT / "public_docs" / "API.md").read_text(encoding="utf-8")
    for document in (usage, api):
        assert f"`{ROUTED_QUESTION}`" in document
        assert f"`403 {ROUTED_ELSEWHERE}`" in document

