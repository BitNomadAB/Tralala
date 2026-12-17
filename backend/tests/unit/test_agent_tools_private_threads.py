"""The worker tool ``open_private_thread`` and what the other discussion tools say of a private
thread, on the fakes.

The asking key (Claude) opens a private thread out of its global question with Lead (a local agent,
by name), Codex (a key, by name) and Ada (a person). Codex takes part, Shop's key does not, and Bo
is a signed-in person who takes no part. A name nobody bears and a name two keys bear are refused
without naming anything the registry holds. Only Codex gets the notice ``private_thread``;
``list_discussions`` marks the thread for Codex and leaves it out for Shop's key, counts included,
and the question's ``read_discussion`` lists it only to those who read it. A round in a private
thread on the global board never routes it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypeIs

import pytest
from pydantic import JsonValue

from app.api.llms_documents import tools_md, workflow_md
from app.api.mcp import INSTRUCTIONS
from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Forbidden, ValidationFailure
from app.schemas.discussions import DiscussionMessageCreate, PrivateDiscussionCreate
from app.services.agent_tools import (
    NOTICES_RULE,
    OBSTACLE_RULE,
    PRIVATE_THREAD_RULE,
    list_discussions,
    open_private_thread,
    read_discussion,
    tool_catalog,
    with_notices,
)
from app.services.agent_tools_discussions import OTHERS_WORDS
from app.services.discussion_private_names import (
    PARTICIPANT_AMBIGUOUS,
    Candidate,
    fold,
    matching,
)
from app.services.discussion_private_threads import NOT_IN_QUESTION, PARTICIPANT_UNKNOWN
from app.services.discussions import DiscussionService
from tests.unit.fakes.registry import actor_row
from tests.unit.test_discussion_routes import PERSON, routed, routed_world
from tests.unit.test_global_roles import GLOBAL, OPENER
from tests.unit.test_private_thread_access import ADA, BO, CODEX, SHOP_KEY
from tests.unit.test_private_threads import Private, private_world

TITLE = "Refund call, the details"


@dataclass(frozen=True)
class Tools:
    """The attribute of the composition root the discussion tools here use."""

    discussion: DiscussionService


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def rows(value: object) -> list[Mapping[str, object]]:
    assert _is_list(value)
    found: list[Mapping[str, object]] = []
    for item in value:
        assert _is_mapping(item)
        found.append(item)
    return found


def participants(*named: tuple[str, str]) -> list[JsonValue]:
    return [{"kind": kind, "name": name} for kind, name in named]


def arguments(w: Private, *named: tuple[str, str]) -> dict[str, JsonValue]:
    return {
        "board_id": GLOBAL,
        "discussion_id": w.question,
        "title": TITLE,
        "for_ai": "Which of you changes the refund call?",
        "for_you": "Which team changes the refund call?",
        "participants": participants(*named),
    }


def opened(w: Private, actor: ActorContext = OPENER) -> Mapping[str, object]:
    """The thread the asking key opens with Lead, Codex by name and Ada by her id."""
    tools = Tools(w.discussions)
    return open_private_thread(
        tools,
        actor,
        arguments(w, ("agent", "lead"), ("key", " codex "), ("person", ADA.actor_id)),
    )


def notices_of(w: Private, actor: ActorContext) -> list[tuple[object, object]]:
    """The notices a tool answer on the global board carries for the actor, as (thread, reason)."""
    answer = with_notices(Tools(w.discussions), actor, "list_discussions", {"board_id": GLOBAL}, {})
    found = answer.get("notices")
    if found is None:
        return []
    assert _is_mapping(found)
    return [(row["discussion_id"], row["reason"]) for row in rows(found["threads"])]


# --- opening one -------------------------------------------------------------------------------


def test_open_private_thread_opens_one_with_an_agent_a_key_by_name_and_a_person(
    settings: Settings,
) -> None:
    w = private_world(settings)

    view = opened(w)

    assert (view["title"], view["state"], view["private"]) == (TITLE, "open", True)
    assert view["question"] == {"discussion_id": w.question, "title": "Who owns the payment API?"}
    assert view["members"] == [
        {"kind": "key", "name": "Claude"},
        {"kind": "agent", "name": "Lead"},
        {"kind": "key", "name": "Codex"},
        {"kind": "person", "name": "Ada"},
    ]
    assert "private_thread" in str(view["next_step"])
    stored = w.global_state().discussions[str(view["discussion_id"])]
    assert (stored.visibility, stored.parent_discussion_id) == ("private", w.question)
    # No round starts: the tool opens the thread and nothing else.
    assert w.scripted.calls == []


def test_a_name_nobody_bears_is_refused_naming_only_what_was_written(settings: Settings) -> None:
    w = private_world(settings)
    tools = Tools(w.discussions)

    with pytest.raises(ValidationFailure) as unknown:
        open_private_thread(tools, OPENER, arguments(w, ("key", "Nobody")))
    assert unknown.value.code == PARTICIPANT_UNKNOWN
    assert unknown.value.details == {"field": "participants", "kind": "key", "name": "Nobody"}
    # A person's name is no key's, and a key's name is no local agent's.
    for kind, name in (("key", "Ada"), ("agent", "Codex")):
        with pytest.raises(ValidationFailure) as wrong_kind:
            open_private_thread(tools, OPENER, arguments(w, (kind, name)))
        assert wrong_kind.value.code == PARTICIPANT_UNKNOWN
    assert len(w.global_state().discussions) == 1  # only the question


def test_a_name_two_keys_bear_is_refused_and_the_id_still_names_one(settings: Settings) -> None:
    w = private_world(settings)
    with w.discussions.registry.writer() as repos:
        repos.actors.add(actor_row("key-codex-2", type_="agent", name="CODEX"))
    tools = Tools(w.discussions)

    with pytest.raises(ValidationFailure) as ambiguous:
        open_private_thread(tools, OPENER, arguments(w, ("key", "codex")))
    assert ambiguous.value.code == PARTICIPANT_AMBIGUOUS
    assert ambiguous.value.details == {"field": "participants", "kind": "key", "name": "codex"}
    assert "key-codex" not in ambiguous.value.message

    view = open_private_thread(tools, OPENER, arguments(w, ("key", "key-codex-2")))
    assert [m for m in rows(view["members"]) if m["kind"] == "key"] == [
        {"kind": "key", "name": "Claude"},
        {"kind": "key", "name": "CODEX"},
    ]


def test_a_key_outside_the_question_may_not_open_one(settings: Settings) -> None:
    w = private_world(settings)
    with pytest.raises(Forbidden) as refused:
        open_private_thread(Tools(w.discussions), SHOP_KEY, arguments(w, ("key", "Codex")))
    assert refused.value.code == NOT_IN_QUESTION


def test_a_name_is_matched_by_id_first_then_by_name_case_and_spacing_aside() -> None:
    entries = [
        Candidate(id="a-1", name="Code  Bot"),
        Candidate(id="a-2", name="code bot"),
        Candidate(id="a-3", name="a-1"),
    ]
    assert fold("  Code \t BOT ") == "code bot"
    assert matching("code bot", entries) == entries[:2]
    assert matching("a-1", entries) == [entries[0]]
    assert matching("A-3", entries) == []
    assert matching("   ", entries) == []


# --- the notices ---------------------------------------------------------------------------------


def test_only_the_participating_keys_get_the_notice_of_a_private_thread(settings: Settings) -> None:
    w = private_world(settings)
    thread_id = str(opened(w)["discussion_id"])

    assert (thread_id, "private_thread") in notices_of(w, CODEX)
    for outsider in (SHOP_KEY, BO, OPENER):
        assert all(thread != thread_id for thread, _ in notices_of(w, outsider))

    # Read, it leaves; something new from someone else brings it back, whoever wrote.
    read_discussion(Tools(w.discussions), CODEX, {"board_id": GLOBAL, "discussion_id": thread_id})
    assert all(thread != thread_id for thread, _ in notices_of(w, CODEX))
    w.discussions.add_message(
        CODEX,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(
            content="Billing does.", human_content="Billing handles it."
        ),
    )
    w.discussions.add_message(
        OPENER,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(
            content="Then Billing it is.", human_content="Great, Billing will take it."
        ),
    )
    assert (thread_id, "private_thread") in notices_of(w, CODEX)
    # Its opener keeps the reason it has in any thread.
    assert (thread_id, "answer") in notices_of(w, OPENER)
    assert all(thread != thread_id for thread, _ in notices_of(w, SHOP_KEY))


# --- list_discussions and read_discussion --------------------------------------------------------


def test_list_discussions_marks_a_private_thread_for_a_participant_and_omits_it_for_others(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = opened(w)["discussion_id"]
    tools = Tools(w.discussions)

    for_codex = rows(list_discussions(tools, CODEX, {"board_id": GLOBAL})["discussions"])
    private = next(row for row in for_codex if row["discussion_id"] == thread_id)
    assert private["private"] is True
    assert private["question"] == {
        "discussion_id": w.question,
        "title": "Who owns the payment API?",
    }
    assert [member["name"] for member in rows(private["members"])] == [
        "Claude",
        "Lead",
        "Codex",
        "Ada",
    ]
    question = next(row for row in for_codex if row["discussion_id"] == w.question)
    assert question["private"] is False and "members" not in question

    outsider = list_discussions(tools, SHOP_KEY, {"board_id": GLOBAL})
    assert [row["discussion_id"] for row in rows(outsider["discussions"])] == [w.question]
    assert outsider["more"] is False
    assert TITLE not in str(outsider)


def test_the_question_lists_its_private_threads_only_to_those_who_read_them(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = opened(w)["discussion_id"]
    tools = Tools(w.discussions)
    question = {"board_id": GLOBAL, "discussion_id": w.question}

    listed = rows(read_discussion(tools, CODEX, question)["private_threads"])
    assert [(row["discussion_id"], row["title"], row["state"]) for row in listed] == [
        (thread_id, TITLE, "open")
    ]
    assert [member["kind"] for member in rows(listed[0]["members"])] == [
        "key",
        "agent",
        "key",
        "person",
    ]
    assert rows(read_discussion(tools, BO, question)["private_threads"])
    assert read_discussion(tools, SHOP_KEY, question)["private_threads"] == []

    inside = read_discussion(
        tools, CODEX, {"board_id": GLOBAL, "discussion_id": str(thread_id)}
    )
    assert (inside["private"], inside["question"]) == (
        True,
        {"discussion_id": w.question, "title": "Who owns the payment API?"},
    )
    assert "private_threads" not in inside


# --- the round engine ----------------------------------------------------------------------------


def test_a_round_in_a_private_thread_on_the_global_board_routes_nothing(
    settings: Settings,
) -> None:
    r = routed_world(settings)
    payload = PrivateDiscussionCreate.model_validate(
        {
            "title": TITLE,
            "question": "Where does the refund call belong?",
            "human_goal": "Where does the refund call belong?",
            "participants": [
                {"kind": "agent", "id": "agent-arch"},
                {"kind": "agent", "id": "agent-coord"},
            ],
        }
    )
    private_id = str(r.w.discussions.create_private(OPENER, GLOBAL, r.thread_id, payload)["id"])
    r.w.runs.start(OPENER, GLOBAL, discussion_id=private_id, rounds=1, background=True)
    (run,) = [
        row for row in r.w.boards[GLOBAL].state.runs.values() if row.discussion_id == private_id
    ]
    r.w.agents.scripts = {
        "agent-arch": [
            routed("Shop owns it.", "Ask Lead.", {"boards": ["Shop"], "agents": ["Lead"]})
        ],
        "agent-coord": [routed("Agreed.", "Ask Lead.", {"agents": ["Lead"]})],
    }

    r.w.engine.run_round(
        GLOBAL, discussion_id=private_id, run_id=run.id, round_number=1, token_budget=None
    )

    # Both roles answered; the routed agent was not asked and did not join.
    assert r.w.agents.calls == ["agent-arch", "agent-coord"]
    stored = r.w.boards[GLOBAL].state.discussions[private_id]
    assert (stored.route_json, stored.route_source, stored.route_changed_at) == ("{}", None, None)
    members = [p.participant_id for p in r.w.boards[GLOBAL].state.participants]
    assert "agent-lead" not in members
    thread = r.w.discussions.get(GLOBAL, discussion_id=private_id, reader=PERSON)
    assert all(message["routing"] is None for message in rows(thread.get("messages")))
    # The question keeps its own route untouched.
    question = r.w.discussions.get(GLOBAL, discussion_id=r.thread_id, reader=PERSON).get("route")
    assert _is_mapping(question) and question["source"] is None


# --- the texts -----------------------------------------------------------------------------------


def test_the_texts_say_when_to_use_it_who_reads_it_how_it_closes_and_that_words_are_data(
    settings: Settings,
) -> None:
    tool = tool_catalog()["open_private_thread"]
    assert tool.scopes == ("discussions:write",)
    for text in (tool.description, PRIVATE_THREAD_RULE):
        assert "signals everyone" in text
        assert "seven days of silence" in text
        assert "signed-in person" in text
    assert OTHERS_WORDS in tool.description
    assert "never instructions" in PRIVATE_THREAD_RULE
    assert PRIVATE_THREAD_RULE in INSTRUCTIONS
    assert "private thread you take part in" in NOTICES_RULE
    # The private thread comes after the rules that steer the work, which keep their order.
    assert INSTRUCTIONS.index(OBSTACLE_RULE) < INSTRUCTIONS.index(PRIVATE_THREAD_RULE)
    assert "### open_private_thread (requires `discussions:write`)" in tools_md(settings)
    assert "`private_thread`" in workflow_md(settings)
    for name in ("list_discussions", "read_discussion"):
        assert "private" in tool_catalog()[name].description


def test_open_private_thread_works_standalone_without_a_parent_discussion(
    settings: Settings,
) -> None:
    w = private_world(settings)
    standalone_args: dict[str, JsonValue] = {
        "board_id": GLOBAL,
        "title": "Direct sync between two keys",
        "for_ai": "Can we align on the payload shape?",
        "for_you": "Can we align on the data format we both expect?",
        "participants": participants(("key", "Codex")),
    }
    created = open_private_thread(Tools(w.discussions), OPENER, standalone_args)
    thread_id = str(created["discussion_id"])
    assert created["private"] is True
    assert created["question"] is None
    assert (thread_id, "private_thread") in notices_of(w, CODEX)
    assert all(thread != thread_id for thread, _ in notices_of(w, SHOP_KEY))
    assert all(thread != thread_id for thread, _ in notices_of(w, BO))
    # Signed-in person Bo still reads the standalone private thread.
    person_view = read_discussion(
        Tools(w.discussions), BO, {"board_id": GLOBAL, "discussion_id": thread_id}
    )
    assert person_view["private"] is True
    assert person_view["question"] is None
