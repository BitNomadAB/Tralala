"""The participant rule on every path that shows, counts, reads or writes a thread, on the fakes.

A private thread is opened out of a global question by the asking key, with Codex (a key) and Ada
(a person) as participants. Shop's key takes no part: on every path it gets nothing, and a path
that names the thread answers it exactly as it answers a thread that does not exist. Codex, who
takes part, reads and writes on each path, and Bo, a signed-in person who takes no part, reads
every private thread. One test per path; the names say which.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import pytest
from pydantic import JsonValue

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import ApiError, Conflict, NotFound
from app.db.generated.board import DiscussionRunsRow
from app.db.generated.registry import BoardsRow
from app.repositories.board import BoardUnitOfWork
from app.repositories.discussions import NoticeThread, ThreadReader
from app.schemas.discussions import (
    DiscussionMessageCreate,
    DiscussionRouteSet,
    PrivateDiscussionCreate,
)
from app.services.activity import activity_feed
from app.services.agent_tools import ask_agents, read_discussion, reply_discussion
from app.services.agents import AgentService
from app.services.discussion_notices import reason_of
from app.services.discussion_privacy import (
    NOT_FOUND,
    may_read,
    reads_every_thread,
    thread_reader,
)
from app.services.discussion_private_threads import PARENT_PRIVATE
from app.services.discussion_reading import DiscussionFilters
from app.services.discussions import DiscussionService
from app.services.find import Reading, direct_hits
from app.services.runs import RunService
from tests.unit.fakes.board import FakeBoardChecks, discussion_row
from tests.unit.fakes.registry import board_row
from tests.unit.test_global_roles import GLOBAL, NOW, OPENER, PROJECT
from tests.unit.test_private_threads import LEAD, Private, asking, private_world

SCOPES = frozenset(
    {"boards:read", "cards:read", "discussions:read", "discussions:write", "discussions:admin"}
)
CODEX = ActorContext(
    actor_id="key-codex",
    actor_type="agent",
    actor_name="Codex",
    scopes=SCOPES,
    credential_id="cred-codex",
)
SHOP_KEY = ActorContext(
    actor_id="key-shop",
    actor_type="agent",
    actor_name="Shop agent",
    scopes=SCOPES,
    credential_id="cred-shop",
)
ADA = ActorContext(actor_id="user-ada", actor_type="user", actor_name="Ada", scopes=SCOPES)
BO = ActorContext(actor_id="user-bo", actor_type="user", actor_name="Bo", scopes=SCOPES)
# Bo's own key: a user, but through a key, so it reads as a key does.
BOS_KEY = ActorContext(
    actor_id="user-bo", actor_type="user", actor_name="Bo", scopes=SCOPES, credential_id="cred-bo"
)
MISSING = "00000000-0000-4000-8000-000000000000"
LATER = "2026-12-02T10:00:00Z"
TITLE = "Refund call between Shop and Billing"


@dataclass(frozen=True)
class Tools:
    """The attributes of the composition root the worker tools here use."""

    agent: AgentService
    discussion: DiscussionService
    run: RunService


@dataclass
class Scene:
    w: Private
    private: str

    @property
    def discussions(self) -> DiscussionService:
        return self.w.discussions

    @property
    def runs(self) -> RunService:
        return self.w.runs

    @property
    def tools(self) -> Tools:
        return Tools(self.w.agent, self.w.discussions, self.w.runs)


def scene(settings: Settings) -> Scene:
    w = private_world(settings)
    payload = PrivateDiscussionCreate.model_validate(
        {
            "title": TITLE,
            "question": "Which of you changes the refund call?",
            "human_goal": "Which of you changes the refund call?",
            "participants": [
                {"kind": "key", "id": CODEX.actor_id},
                {"kind": "person", "id": ADA.actor_id},
            ],
        }
    )
    created = w.discussions.create_private(OPENER, GLOBAL, w.question, payload)
    return Scene(w, str(created["id"]))


def refusal(call: Callable[[], object]) -> tuple[int, str, str, object]:
    """What a call is refused with: status, code, message and details."""
    with pytest.raises(ApiError) as refused:
        call()
    error = refused.value
    return (error.status_code, error.code, error.message, error.details)


def same_as_missing(call: Callable[[str], object], private: str) -> None:
    """The non-participant's answer for the private thread is the answer for an unknown id."""
    hidden = refusal(lambda: call(private))
    assert hidden == refusal(lambda: call(MISSING))
    assert hidden == (404, "not_found", NOT_FOUND, None)


def ids(entries: Sequence[Mapping[str, object]]) -> list[object]:
    return [entry["id"] for entry in entries]


def say(s: Scene, actor: ActorContext, discussion_id: str, content: str = "Billing.") -> None:
    s.discussions.add_message(
        actor,
        GLOBAL,
        discussion_id=discussion_id,
        payload=DiscussionMessageCreate(content=content, human_content=content),
    )


# --- the rule ------------------------------------------------------------------------------------


def test_one_rule_decides_who_reads_a_thread() -> None:
    private = discussion_row("p").__replace__(visibility="private")
    members = {CODEX.actor_id, ADA.actor_id}
    assert may_read(CODEX, private, members)
    assert not may_read(SHOP_KEY, private, members)
    # Every signed-in person reads every private thread; a person's key is a key.
    assert may_read(BO, private, members)
    assert not may_read(BOS_KEY, private, members)
    # A thread that is not private is read by everyone.
    assert may_read(SHOP_KEY, private.__replace__(visibility="open"), set())
    assert reads_every_thread(BO) and not reads_every_thread(BOS_KEY)
    assert thread_reader(SHOP_KEY) == ThreadReader(actor_id=SHOP_KEY.actor_id, everyone=False)
    assert thread_reader(BO) == ThreadReader(actor_id=BO.actor_id, everyone=True)


# --- DiscussionService.list ----------------------------------------------------------------------


def test_list_leaves_a_private_thread_out_for_a_key_that_takes_no_part(settings: Settings) -> None:
    s = scene(settings)
    s.w.clock.now = LATER
    say(s, OPENER, s.private, "One more detail.")

    outsider = s.discussions.list(GLOBAL, DiscussionFilters(), limit=50, reader=SHOP_KEY)
    codex = s.discussions.list(GLOBAL, DiscussionFilters(), limit=50, reader=CODEX)
    person = s.discussions.list(GLOBAL, DiscussionFilters(), limit=50, reader=BO)

    assert ids(outsider) == [s.w.question]
    assert ids(codex) == [s.private, s.w.question]
    assert ids(person) == [s.private, s.w.question]
    # What is unread is counted only over what the reader reads.
    assert [entry["unread"] for entry in codex if entry["id"] == s.private] == [True]
    for state in ("open", "closed"):
        listed = s.discussions.list(
            GLOBAL, DiscussionFilters(state=state), limit=50, reader=SHOP_KEY
        )
        assert s.private not in ids(listed)


def test_the_page_counts_every_thread_the_reader_may_read_not_only_those_sent(
    settings: Settings,
) -> None:
    s = scene(settings)
    s.w.clock.now = LATER
    say(s, OPENER, s.private, "One more detail.")
    page = s.discussions.list_page(GLOBAL, DiscussionFilters(), limit=1, reader=BO)
    assert ids(page["items"]) == [s.private]
    assert page["total"] == 2


def test_the_page_counts_no_private_thread_for_a_key_that_takes_no_part(
    settings: Settings,
) -> None:
    s = scene(settings)
    outsider = s.discussions.list_page(GLOBAL, DiscussionFilters(), limit=1, reader=SHOP_KEY)
    assert (ids(outsider["items"]), outsider["total"]) == ([s.w.question], 1)
    codex = s.discussions.list_page(GLOBAL, DiscussionFilters(), limit=1, reader=CODEX)
    assert codex["total"] == 2
    # A filter narrows the count as it narrows the list.
    closed = s.discussions.list_page(GLOBAL, DiscussionFilters(state="closed"), limit=50, reader=BO)
    assert (closed["items"], closed["total"]) == ([], 0)


# --- DiscussionService.get, read_discussion -------------------------------------------------------


def test_get_answers_a_key_that_takes_no_part_as_for_a_thread_that_does_not_exist(
    settings: Settings,
) -> None:
    s = scene(settings)

    same_as_missing(
        lambda thread: s.discussions.get(GLOBAL, discussion_id=thread, reader=SHOP_KEY), s.private
    )
    same_as_missing(
        lambda thread: read_discussion(
            s.tools, SHOP_KEY, {"board_id": GLOBAL, "discussion_id": thread}
        ),
        s.private,
    )

    assert s.discussions.get(GLOBAL, discussion_id=s.private, reader=CODEX)["id"] == s.private
    assert read_discussion(s.tools, CODEX, {"board_id": GLOBAL, "discussion_id": s.private})
    assert s.discussions.get(GLOBAL, discussion_id=s.private, reader=BO)["visibility"] == "private"


# --- the read marker ------------------------------------------------------------------------------


def test_the_read_marker_refuses_a_key_that_takes_no_part(settings: Settings) -> None:
    s = scene(settings)

    same_as_missing(
        lambda thread: s.discussions.mark_read(SHOP_KEY, GLOBAL, discussion_id=thread), s.private
    )

    assert s.discussions.mark_read(CODEX, GLOBAL, discussion_id=s.private)[
        "discussion_id"
    ] == s.private
    assert s.discussions.mark_read(BO, GLOBAL, discussion_id=s.private)[
        "discussion_id"
    ] == s.private
    markers = s.w.global_state().discussion_reads
    assert (s.private, SHOP_KEY.actor_id) not in markers


# --- the inbox and its statement ------------------------------------------------------------------


def test_the_inbox_leaves_a_private_thread_out_for_a_key_that_takes_no_part(
    settings: Settings,
) -> None:
    s = scene(settings)

    def rows(actor: ActorContext) -> list[str]:
        return [row["discussion_id"] for row in s.discussions.inbox(actor)["items"]]

    assert s.private not in rows(SHOP_KEY)
    assert s.discussions.inbox(SHOP_KEY)["total"] == 1
    assert s.private in rows(CODEX)
    assert s.private in rows(BO)
    (row,) = [r for r in s.discussions.inbox(BO)["items"] if r["discussion_id"] == s.private]
    assert (row["visibility"], row["parent_discussion_id"]) == ("private", s.w.question)


# --- the notices (_NOTICES) -----------------------------------------------------------------------


def test_the_notices_never_name_a_private_thread_to_a_key_that_takes_no_part(
    settings: Settings,
) -> None:
    s = scene(settings)

    def named(actor: ActorContext, board_id: str | None = None) -> list[tuple[str, str]]:
        found = (
            s.discussions.global_notices(actor)
            if board_id is None
            else s.discussions.notices(actor, board_id)
        )
        threads = [] if found is None else found["threads"]
        return [(t["discussion_id"], t["reason"]) for t in threads]

    assert all(thread != s.private for thread, _ in named(SHOP_KEY))
    assert all(thread != s.private for thread, _ in named(SHOP_KEY, PROJECT))
    assert (s.private, "private_thread") in named(CODEX)
    # A person who takes no part reads it but is not signalled: it is a follow-up for its
    # participants. Once involved, the person gets its answers as anyone does.
    assert all(thread != s.private for thread, _ in named(BO))
    say(s, BO, s.private, "Noted.")
    say(s, CODEX, s.private, "Shop changes it.")
    assert (s.private, "answer") in named(BO)
    # Even a key that wrote in a private thread before it lost its place is never named: the
    # statement keeps only what the reader reads.
    s.w.global_state().discussion_messages.append(
        s.w.global_state().discussion_messages[-1].__replace__(
            id="m-shop", author_actor_id=SHOP_KEY.actor_id, author_name="Shop agent"
        )
    )
    say(s, CODEX, s.private, "And Billing reviews it.")
    assert all(thread != s.private for thread, _ in named(SHOP_KEY))


def test_a_private_thread_waits_only_for_its_participants() -> None:
    private = discussion_row("p", status="open").__replace__(visibility="private")
    entry = NoticeThread(
        thread=private,
        involved=False,
        marked=False,
        news=False,
        news_after_closed=False,
        run_failed=False,
        route_valid=True,
        routed_here=False,
    )
    assert reason_of(entry) is None
    assert reason_of(entry.__replace__(participant=True)) == "private_thread"
    # The route never decides a private thread, either way.
    assert reason_of(entry.__replace__(routed_here=True)) is None


# --- RunService.list and get ----------------------------------------------------------------------


def run(discussion_id: str) -> DiscussionRunsRow:
    return DiscussionRunsRow(
        id="run-1",
        discussion_id=discussion_id,
        status="failed",
        autonomy=0,
        rounds_requested=1,
        rounds_completed=0,
        token_budget=None,
        tokens_used=0,
        time_budget_seconds=None,
        elapsed_ms=0,
        stop_reason="error",
        error="boom",
        started_by_actor_id=CODEX.actor_id,
        started_by_type="agent",
        started_by_name="Codex",
        created_at=NOW,
        started_at=NOW,
        finished_at=NOW,
    )


def test_the_runs_refuse_a_key_that_takes_no_part(settings: Settings) -> None:
    s = scene(settings)
    s.w.global_state().runs["run-1"] = run(s.private)

    same_as_missing(
        lambda thread: s.runs.list(GLOBAL, discussion_id=thread, reader=SHOP_KEY), s.private
    )
    same_as_missing(
        lambda thread: s.runs.get(GLOBAL, discussion_id=thread, run_id="run-1", reader=SHOP_KEY),
        s.private,
    )
    for write in (s.runs.pause, s.runs.resume, s.runs.stop):
        same_as_missing(
            lambda thread,
            write=write: write(SHOP_KEY, GLOBAL, discussion_id=thread, run_id="run-1"),
            s.private,
        )
    same_as_missing(
        lambda thread: s.runs.start(SHOP_KEY, GLOBAL, discussion_id=thread, rounds=1), s.private
    )

    listed = s.runs.list(GLOBAL, discussion_id=s.private, reader=CODEX)
    assert [entry["id"] for entry in listed] == ["run-1"]
    assert s.runs.get(GLOBAL, discussion_id=s.private, run_id="run-1", reader=BO)["id"] == "run-1"


# --- the event history and the stream (ensure_discussion) -----------------------------------------


def test_the_events_refuse_a_key_that_takes_no_part(settings: Settings) -> None:
    s = scene(settings)
    say(s, CODEX, s.private, "Shop changes it.")

    same_as_missing(
        lambda thread: s.w.events.replay(GLOBAL, discussion_id=thread, reader=SHOP_KEY), s.private
    )
    same_as_missing(
        lambda thread: s.w.events.ensure_discussion(
            GLOBAL, discussion_id=thread, reader=SHOP_KEY
        ), s.private
    )

    history = s.w.events.replay(GLOBAL, discussion_id=s.private, reader=CODEX)
    assert [event["type"] for event in history] == ["message_created"]
    s.w.events.ensure_discussion(GLOBAL, discussion_id=s.private, reader=CODEX)
    assert len(s.w.events.replay(GLOBAL, discussion_id=s.private, reader=BO)) == 1


# --- add_message and reply_discussion -------------------------------------------------------------


def test_a_key_that_takes_no_part_cannot_write_in_a_private_thread(settings: Settings) -> None:
    s = scene(settings)
    before = len(s.w.global_state().discussion_messages)

    same_as_missing(lambda thread: say(s, SHOP_KEY, thread), s.private)
    same_as_missing(
        lambda thread: reply_discussion(
            s.tools,
            SHOP_KEY,
            {"board_id": GLOBAL, "discussion_id": thread, "for_ai": "Mine.", "for_you": "Mine."},
        ),
        s.private,
    )
    assert len(s.w.global_state().discussion_messages) == before

    say(s, CODEX, s.private, "Shop changes it.")
    replied = reply_discussion(
        s.tools,
        CODEX,
        {"board_id": GLOBAL, "discussion_id": s.private, "for_ai": "Done.", "for_you": "Done."},
    )
    say(s, BO, s.private, "Thanks.")
    authors = [m.author_actor_id for m in s.w.global_state().discussion_messages[before:]]
    assert authors == [CODEX.actor_id, CODEX.actor_id, BO.actor_id]
    assert replied["discussion_id"] == s.private


def test_every_other_write_answers_a_key_that_takes_no_part_as_for_no_thread(
    settings: Settings,
) -> None:
    s = scene(settings)
    question = PrivateDiscussionCreate.model_validate(
        {
            "title": "x",
            "question": "y",
            "human_goal": "Plain summary.",
            "participants": [{"kind": "person", "id": ADA.actor_id}],
        }
    )

    same_as_missing(
        lambda thread: s.discussions.close(SHOP_KEY, GLOBAL, discussion_id=thread), s.private
    )
    same_as_missing(
        lambda thread: s.discussions.reopen(SHOP_KEY, GLOBAL, discussion_id=thread), s.private
    )
    same_as_missing(
        lambda thread: s.discussions.review(
            BOS_KEY, GLOBAL, discussion_id=thread, decision="approve"
        ),
        s.private,
    )
    same_as_missing(
        lambda thread: s.discussions.set_route(
            SHOP_KEY, GLOBAL, discussion_id=thread, payload=DiscussionRouteSet(boards=["Shop"])
        ),
        s.private,
    )
    same_as_missing(
        lambda thread: s.discussions.create_private(SHOP_KEY, GLOBAL, thread, question),
        s.private,
    )
    # A participant learns why: the thread is private and no question of its own.
    with pytest.raises(Conflict) as nested:
        s.discussions.create_private(CODEX, GLOBAL, s.private, question)
    assert nested.value.code == PARENT_PRIVATE
    # A person closes it.
    assert s.discussions.close(BO, GLOBAL, discussion_id=s.private)["state"] == "closed"


# --- the duplicate check of ask_agents ------------------------------------------------------------


def test_the_duplicate_check_of_ask_agents_reads_only_what_the_key_reads(
    settings: Settings,
) -> None:
    s = scene(settings)
    arguments: dict[str, JsonValue] = {
        "board_id": GLOBAL,
        "title": TITLE,
        "for_ai": "Which of you changes the refund call?",
        "for_you": "Which of you changes the refund call?",
        "agent_ids": [LEAD],
        "background": True,
    }

    asked = ask_agents(s.tools, SHOP_KEY, arguments)

    assert asked["discussion_id"] != s.private
    assert "deduplicated" not in asked


# --- the global search ----------------------------------------------------------------------------


def test_the_search_never_finds_a_private_thread_for_a_key_that_takes_no_part(
    settings: Settings,
) -> None:
    s = scene(settings)

    board = board_row(GLOBAL, name="Global threads", is_global=True)
    # The fakes' ids are no UUIDs, so the id is read as one directly.
    reading = Reading(text=s.private, kind="uuid", value=s.private)

    def by_id(actor: ActorContext) -> list[str | None]:
        with s.w.boards.reader(GLOBAL) as repos:
            found = direct_hits(repos, board, reading, discussions=thread_reader(actor))
        return [hit["discussion_id"] for hit in found if hit["type"] == "discussion"]

    def by_words(actor: ActorContext) -> list[str]:
        found = s.w.find.find(actor, "refund call", board_id=GLOBAL)
        return [hit["discussion_id"] for hit in found["discussions"]]

    assert by_id(SHOP_KEY) == []
    assert by_words(SHOP_KEY) == []
    assert by_id(CODEX) == [s.private]
    assert by_words(CODEX) == [s.private]
    assert by_id(BO) == [s.private]
    assert by_words(BO) == [s.private]
    # A silent private thread is found as closed.
    s.w.clock.now = "2026-12-20T09:00:00Z"
    (hit,) = s.w.find.find(BO, "refund call", board_id=GLOBAL)["discussions"]
    assert hit["status"] == "closed"


# --- the board's activity -------------------------------------------------------------------------


@dataclass(frozen=True)
class Activity:
    """The board check and the board databases, as the activity feed reads them."""

    boards: BoardUnitOfWork
    checks: FakeBoardChecks

    def require_row(self, board_id: str) -> BoardsRow:
        return self.checks.require_row(board_id)


def test_the_activity_feed_leaves_out_a_private_thread_a_key_takes_no_part_in(
    settings: Settings,
) -> None:
    s = scene(settings)
    say(s, CODEX, s.private, "Shop changes it.")
    source = Activity(s.w.boards, s.w.checks)

    def about(actor: ActorContext) -> list[str]:
        items, total = activity_feed(GLOBAL, source, reader=actor)
        found = [item["entity_id"] for item in items]
        assert total == len(found)
        return found

    def hidden_by_id(actor: ActorContext) -> int:
        return activity_feed(GLOBAL, source, reader=actor, entity_id=s.private)[1]

    assert s.private not in about(SHOP_KEY)
    assert s.w.question in about(SHOP_KEY)
    assert hidden_by_id(SHOP_KEY) == 0
    assert about(CODEX).count(s.private) == 2
    assert about(BO).count(s.private) == 2
    assert hidden_by_id(BO) == 2
    created = [
        json.loads(entry.changes_json)
        for entry in s.w.global_state().activity
        if entry.entity_id == s.private and entry.action == "discussion.created"
    ]
    assert created == [
        {
            "discussion_id": s.private,
            "title": TITLE,
            "visibility": "private",
            "parent_discussion_id": s.w.question,
        }
    ]


# --- the question's private threads ---------------------------------------------------------------


def test_a_question_lists_only_the_private_threads_the_reader_reads(settings: Settings) -> None:
    s = scene(settings)

    def listed(actor: ActorContext) -> list[str]:
        found = s.discussions.private_threads(GLOBAL, discussion_id=s.w.question, reader=actor)
        return [thread["discussion_id"] for thread in found]

    def in_detail(actor: ActorContext) -> object:
        return s.discussions.get(GLOBAL, discussion_id=s.w.question, reader=actor).get(
            "private_threads"
        )

    assert listed(SHOP_KEY) == []
    assert in_detail(SHOP_KEY) == []
    assert listed(CODEX) == [s.private]
    assert listed(BO) == [s.private]
    same_as_missing(
        lambda thread: s.discussions.private_threads(
            GLOBAL, discussion_id=thread, reader=SHOP_KEY
        ), s.private
    )


# --- the participants decide, the route does not --------------------------------------------------


def test_in_a_private_thread_the_participants_decide_and_no_route_applies(
    settings: Settings,
) -> None:
    s = scene(settings)
    # The question is routed to Shop, where Shop's key works and Codex does not; even a route on
    # the private thread itself (a role's round may write one) decides nothing there.
    s.discussions.set_route(
        BO, GLOBAL, discussion_id=s.w.question, payload=DiscussionRouteSet(boards=["Shop"])
    )
    state = s.w.global_state()
    route = state.discussions[s.w.question].route_json
    state.discussions[s.private] = state.discussions[s.private].__replace__(route_json=route)

    say(s, CODEX, s.private, "Shop changes it.")
    same_as_missing(lambda thread: say(s, SHOP_KEY, thread), s.private)
    found = s.discussions.global_notices(SHOP_KEY)
    assert all(t["discussion_id"] != s.private for t in (found or {"threads": []})["threads"])
    # The open question itself still follows its route.
    say(s, SHOP_KEY, s.w.question, "Shop owns it.")
    assert json.loads(route)["boards"][0]["name"] == "Shop"


def test_a_thread_that_is_not_private_is_read_by_every_key_as_before(settings: Settings) -> None:
    s = scene(settings)
    on_shop = s.discussions.create(ADA, PROJECT, asking(), start_roles=False)

    shop = s.discussions.get(PROJECT, discussion_id=str(on_shop["id"]), reader=SHOP_KEY)
    assert shop["id"] == on_shop["id"]
    assert s.discussions.get(GLOBAL, discussion_id=s.w.question, reader=SHOP_KEY)[
        "visibility"
    ] == "open"
    with pytest.raises(NotFound):
        s.discussions.get(GLOBAL, discussion_id=MISSING, reader=BO)
