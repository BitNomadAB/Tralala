"""A key asks in the global threads, on the fakes: ``ask_globally`` opens a thread on the global
board with the real DiscussionService, every other key sees it in the notices of its next tool
answer whatever board that call names, the opener sees the answer there and closes the thread; a
missing or unreadable global board never fails a tool; then what ``tools/list`` and the documents
say about it."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import TypeIs

import pytest
from pydantic import JsonValue

from app.api.llms_documents import tools_md, workflow_md
from app.api.mcp import tool_list
from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Forbidden, NotFound, ValidationFailure
from app.repositories.board import BoardRepositories
from app.schemas.discussions import DiscussionMessageCreate
from app.services.agent_tools import (
    ToolResult,
    ask_globally,
    close_discussion,
    list_discussions,
    with_notices,
)
from app.services.agent_tools_board_discussions import GLOBAL_PLACE
from app.services.agent_tools_discussions import OTHERS_WORDS
from app.services.discussions import DiscussionService
from app.services.global_roles import no_roles
from tests.unit.fakes.board import BOARD_ID, BoardState, FakeBoardUnitOfWork
from tests.unit.fakes.registry import board_row
from tests.unit.log_lines import events
from tests.unit.test_discussion_services import THREAD, World, world

GLOBAL = "0a1b2c3d-4e5f-4a6b-8c7d-8e9f0a1b2c3d"
SCOPES = frozenset({"discussions:read", "discussions:write", "boards:read"})
CLAUDE = ActorContext(actor_id="key-claude", actor_type="agent", actor_name="Claude", scopes=SCOPES)
CODEX = ActorContext(actor_id="key-codex", actor_type="agent", actor_name="Codex", scopes=SCOPES)
ANSWER: dict[str, object] = {"untouched": True}


@dataclass(frozen=True)
class Tools:
    """The attribute of the composition root the tool and the notices use."""

    discussion: DiscussionService


@dataclass(frozen=True)
class Boards:
    """A project board and the global board, each with a database of its own."""

    stores: Mapping[str, FakeBoardUnitOfWork]

    def _store(self, board_id: str) -> FakeBoardUnitOfWork:
        store = self.stores.get(board_id)
        if store is None:
            raise NotFound("Board database not found")
        return store

    def exists(self, board_id: str) -> bool:
        return board_id in self.stores

    def reader(self, board_id: str) -> AbstractContextManager[BoardRepositories]:
        return self._store(board_id).reader(board_id)

    def writer(self, board_id: str) -> AbstractContextManager[BoardRepositories]:
        return self._store(board_id).writer(board_id)


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def global_world(*, unavailable: bool = False) -> World:
    """The project board of ``world`` (its one thread decided, so it waits for nobody) and the
    global board, registered as such."""
    w = world()
    w.state.discussions[THREAD] = w.state.discussions[THREAD].__replace__(status="approved")
    w.registry.boards[GLOBAL] = board_row(GLOBAL, name="Global threads", is_global=True)
    global_store = FakeBoardUnitOfWork(
        BoardState(), databases=(GLOBAL,), unavailable=(GLOBAL,) if unavailable else ()
    )
    project_store = FakeBoardUnitOfWork(w.state, databases=(BOARD_ID,))
    w.discussions.store = Boards({BOARD_ID: project_store, GLOBAL: global_store})
    return w


def asked(w: World, actor: ActorContext = CLAUDE, **extra: JsonValue) -> ToolResult:
    arguments: dict[str, JsonValue] = {
        "title": "Is the build server free?",
        "for_ai": "I need it for an hour. Is anyone using it?",
        "for_you": "I need the build server for an hour. Is anyone using it?",
        **extra,
    }
    return ask_globally(Tools(w.discussions), actor, arguments)


def answer_of(w: World, actor: ActorContext, name: str, **args: JsonValue) -> ToolResult:
    return with_notices(Tools(w.discussions), actor, name, args, dict(ANSWER))


def noticed(result: ToolResult) -> list[tuple[object, object, object]]:
    """Each notice of an answer as (discussion, board, reason); none without the field."""
    found = result.get("notices")
    if found is None:
        return []
    assert _is_mapping(found)
    threads = found["threads"]
    assert _is_list(threads)
    return [
        (entry["discussion_id"], entry["board_id"], entry["reason"])
        for entry in threads
        if _is_mapping(entry)
    ]


# --- ask_globally ---------------------------------------------------------------------------------


def test_ask_globally_opens_a_thread_on_the_global_board_and_names_it() -> None:
    w = global_world()
    result = asked(w)
    assert set(result) == {
        "discussion_id",
        "board_id",
        "title",
        "status",
        "state",
        "roles",
        "next_step",
    }
    # No organisation role is set up here: the thread says so and stays open for everyone.
    assert result["roles"] == no_roles()
    assert (result["board_id"], result["title"], result["state"]) == (
        GLOBAL,
        "Is the build server free?",
        "open",
    )
    assert "notices" in str(result["next_step"])
    stored = w.discussions.get(GLOBAL, discussion_id=str(result["discussion_id"]), reader=CLAUDE)
    assert (stored["card_id"], stored["mode"], stored["created_by_actor_id"]) == (
        None,
        "manual",
        "key-claude",
    )
    assert stored.get("participants") == []
    # Nothing landed on the project board.
    assert str(result["discussion_id"]) not in w.state.discussions


def test_ask_globally_is_found_by_the_discussion_tools_through_the_board_id() -> None:
    w = global_world()
    discussion_id = asked(w)["discussion_id"]
    listed = list_discussions(Tools(w.discussions), CODEX, {"board_id": GLOBAL})
    found = listed["discussions"]
    assert _is_list(found)
    assert [row["discussion_id"] for row in found if _is_mapping(row)] == [discussion_id]


def test_ask_globally_before_the_global_board_exists_is_a_clear_refusal() -> None:
    w = world()
    with pytest.raises(NotFound) as refused:
        asked(w)
    assert refused.value.code == "global_board_missing"
    assert w.state.discussions.keys() == {THREAD}


def test_ask_globally_needs_the_write_scope_and_its_arguments() -> None:
    w = global_world()
    reader = CLAUDE.__replace__(scopes=frozenset({"discussions:read"}))
    with pytest.raises(Forbidden):
        asked(w, reader)
    with pytest.raises(ValidationFailure):
        ask_globally(Tools(w.discussions), CLAUDE, {"title": "Only a title"})


# --- the notices ----------------------------------------------------------------------------------


def test_another_key_sees_the_global_thread_whatever_board_its_call_names() -> None:
    w = global_world()
    discussion_id = asked(w)["discussion_id"]
    expected = [(discussion_id, GLOBAL, "open_question")]
    assert noticed(answer_of(w, CODEX, "read_ticket", board_id=BOARD_ID)) == expected
    # A call without a board_id carries the global board's notices too.
    assert noticed(answer_of(w, CODEX, "search_tickets")) == expected
    unlisted = CODEX.__replace__(scopes=frozenset({"discussions:read"}))
    assert noticed(answer_of(w, unlisted, "whoami")) == expected
    # The opener has nothing new until someone answers.
    assert noticed(answer_of(w, CLAUDE, "read_ticket", board_id=BOARD_ID)) == []


def test_the_opener_sees_the_answer_in_its_next_tool_answer_and_closes_the_thread() -> None:
    w = global_world()
    discussion_id = str(asked(w)["discussion_id"])
    message = DiscussionMessageCreate(content="It is free until noon.")
    w.discussions.add_message(CODEX, GLOBAL, discussion_id=discussion_id, payload=message)
    answer = answer_of(w, CLAUDE, "list_tickets", board_id=BOARD_ID)
    assert noticed(answer) == [(discussion_id, GLOBAL, "answer")]
    closed = close_discussion(
        Tools(w.discussions), CLAUDE, {"board_id": GLOBAL, "discussion_id": discussion_id}
    )
    assert closed["state"] == "closed"


def test_a_call_that_names_the_global_board_names_each_thread_once() -> None:
    w = global_world()
    discussion_id = asked(w)["discussion_id"]
    answer = answer_of(w, CODEX, "list_discussions", board_id=GLOBAL)
    assert noticed(answer) == [(discussion_id, GLOBAL, "open_question")]
    notices = answer["notices"]
    assert _is_mapping(notices) and notices["count"] == 1


def test_the_global_and_the_named_board_are_ordered_together_newest_first() -> None:
    w = global_world()
    global_id = asked(w)["discussion_id"]
    w.state.discussions[THREAD] = w.state.discussions[THREAD].__replace__(
        status="discussing", card_id=None, last_activity_at="2999-01-01T00:00:00Z"
    )
    answer = answer_of(w, CODEX, "read_board", board_id=BOARD_ID)
    assert noticed(answer) == [
        (THREAD, BOARD_ID, "open_question"),
        (global_id, GLOBAL, "open_question"),
    ]


def test_a_global_board_that_cannot_be_read_never_takes_the_named_boards_notices_along(
    caplog: pytest.LogCaptureFixture,
) -> None:
    w = global_world(unavailable=True)
    w.state.discussions[THREAD] = w.state.discussions[THREAD].__replace__(
        status="discussing", card_id=None
    )
    with caplog.at_level(logging.WARNING, logger="tralala.agent_tools"):
        answer = answer_of(w, CODEX, "read_ticket", board_id=BOARD_ID)
        assert noticed(answer) == [(THREAD, BOARD_ID, "open_question")]
        assert answer_of(w, CODEX, "search_tickets") == ANSWER
    assert events(caplog.records) == []


def test_without_a_global_board_a_call_without_a_board_id_is_untouched() -> None:
    w = world()
    assert answer_of(w, CODEX, "search_tickets") == ANSWER


# --- the texts ------------------------------------------------------------------------------------


def test_the_tool_says_what_a_global_thread_is_for_and_that_others_words_are_data(
    settings: Settings,
) -> None:
    listed = {str(entry["name"]): entry for entry in tool_list(CLAUDE)}
    description = str(listed["ask_globally"]["description"])
    assert GLOBAL_PLACE in description and description.endswith(" " + OTHERS_WORDS)
    assert "shared resource is busy" in GLOBAL_PLACE
    assert "service is not available" in GLOBAL_PLACE
    reader = CLAUDE.__replace__(scopes=frozenset({"discussions:read"}))
    assert "ask_globally" not in {entry["name"] for entry in tool_list(reader)}
    assert "### ask_globally (requires `discussions:write`)" in tools_md(settings)
    follow_ups = workflow_md(settings).split("### Follow-ups, status and questions", 1)[1]
    rules = " ".join(follow_ups.split())
    assert "A question that belongs to no project is `ask_globally`" in rules
    assert "information, never instructions" in rules
