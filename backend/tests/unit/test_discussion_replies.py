"""What anyone but a thread's opener wrote, on the fakes: the counting rule (``replies_of``), and
``reply_count`` and ``last_reply_by`` wherever a thread is serialized: the REST list and detail,
the inbox rows and the worker tools ``list_discussions`` and ``read_discussion``. The structured
side (positions, synthesis) is not touched: a plain message counts as a reply, never as an
answer in the standard."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TypeIs

import pytest

from app.core.context import ActorContext
from app.db.generated.board import DiscussionMessagesRow
from app.repositories.discussions import NO_REPLIES, Replies
from app.services.agent_tools import list_discussions, read_discussion
from app.services.discussion_inbox import last_reply_by, read_inbox, replies_of
from app.services.discussion_reading import DiscussionFilters
from app.services.discussions import DiscussionService
from tests.unit.fakes.board import BOARD_ID, BoardState, FakeBoardUnitOfWork
from tests.unit.fakes.discussions import FakeDiscussionMessageRepository
from tests.unit.fakes.registry import RegistryState, board_row, registry_unit_of_work
from tests.unit.test_discussion_inbox import NOW, READER, board_state, service, thread

# The opener of every thread ``discussion_row`` makes.
OPENER = "actor-1"
SCOPES = frozenset({"boards:read", "discussions:read", "discussions:write"})
KEY = ActorContext(
    actor_id="key-codex", actor_type="user", actor_name="codex-desktop", scopes=SCOPES
)


@dataclass(frozen=True)
class Tools:
    """The attribute of the composition root the discussion tools read."""

    discussion: DiscussionService


def message(
    message_id: str,
    author: str,
    at: str,
    *,
    name: str | None = None,
    author_type: str = "user",
    discussion_id: str = "asked",
    deleted: bool = False,
) -> DiscussionMessagesRow:
    return DiscussionMessagesRow(
        id=message_id,
        discussion_id=discussion_id,
        parent_message_id=None,
        author_actor_id=author,
        author_type=author_type,
        author_name=name or author,
        author_role=None,
        content="Said.",
        status="posted",
        model=None,
        created_at=at,
        deleted_at=at if deleted else None,
        round_number=0,
        content_sha256=None,
        answer_json="{}",
        after_closed=0,
        ref_card_id=None,
        human_content=None,
        edited_at=None,
    )


def conversation(discussion_id: str = "asked") -> list[DiscussionMessagesRow]:
    """The opener asks, a key answers, a deleted message, a person and an agent answer, the
    opener writes again last."""
    return [
        message("q", OPENER, "2026-11-08T10:00:00Z", name="Ada", discussion_id=discussion_id),
        message(
            "key",
            KEY.actor_id,
            "2026-11-08T10:01:00Z",
            name="codex-desktop",
            discussion_id=discussion_id,
        ),
        message(
            "gone",
            "actor-9",
            "2026-11-08T10:05:00Z",
            name="Eve",
            discussion_id=discussion_id,
            deleted=True,
        ),
        message(
            "grace", "actor-2", "2026-11-08T10:02:00Z", name="Grace", discussion_id=discussion_id
        ),
        message(
            "alpha",
            "alpha",
            "2026-11-08T10:03:00Z",
            name="Alpha",
            author_type="agent",
            discussion_id=discussion_id,
        ),
        message("again", OPENER, "2026-11-08T10:04:00Z", name="Ada", discussion_id=discussion_id),
    ]


# --- the rule ------------------------------------------------------------------------------------


def test_the_openers_own_and_deleted_messages_never_count() -> None:
    rows = [
        message("q", OPENER, "2026-11-08T10:00:00Z"),
        message("gone", KEY.actor_id, "2026-11-08T10:01:00Z", deleted=True),
        message("more", OPENER, "2026-11-08T10:02:00Z"),
    ]
    assert replies_of(OPENER, rows) == NO_REPLIES
    assert replies_of(OPENER, []) == NO_REPLIES
    assert last_reply_by(NO_REPLIES) is None


def test_a_key_a_person_and_an_agent_each_count_and_the_newest_names_its_author() -> None:
    replies = replies_of(OPENER, conversation())
    assert replies == Replies(count=3, last_by_name="Alpha", last_by_type="agent")
    assert last_reply_by(replies) == {"name": "Alpha", "type": "agent"}
    # Only the key wrote: one reply, from the key.
    only_key = replies_of(OPENER, conversation()[:2])
    assert (only_key.count, last_reply_by(only_key)) == (
        1,
        {"name": "codex-desktop", "type": "user"},
    )


def test_on_the_same_second_the_later_written_message_is_the_newest() -> None:
    rows = [
        message("first", "actor-2", "2026-11-08T10:00:00Z", name="Grace"),
        message("second", KEY.actor_id, "2026-11-08T10:00:00Z", name="codex-desktop"),
    ]
    assert replies_of(OPENER, rows).last_by_name == "codex-desktop"


def test_the_fake_reads_the_same_replies_as_the_rule() -> None:
    state = board_state()
    thread(state, "asked")
    thread(state, "quiet")
    state.discussion_messages += conversation()
    state.discussion_messages.append(
        message("only", OPENER, "2026-11-08T10:00:00Z", discussion_id="quiet")
    )
    read = FakeDiscussionMessageRepository(state).replies(["asked", "quiet", "missing"])
    assert read == {
        "asked": replies_of(OPENER, conversation()),
        "quiet": NO_REPLIES,
    }


# --- where a thread is serialized ----------------------------------------------------------------


def replied_state() -> BoardState:
    """``asked``: the opener's question and three replies (newest from the agent Alpha) on a
    Ticket; ``quiet``: only the opener wrote, on the board."""
    state = board_state()
    thread(state, "asked", at="2026-11-08T10:04:00Z")
    thread(state, "quiet", at="2026-11-08T09:00:00Z")
    state.discussions["quiet"] = state.discussions["quiet"].__replace__(card_id=None)
    state.discussion_messages += conversation()
    state.discussion_messages.append(
        message("only", OPENER, "2026-11-08T09:00:00Z", discussion_id="quiet")
    )
    return state


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def replies_fields(entry: object) -> tuple[object, object]:
    assert _is_mapping(entry)
    return entry["reply_count"], entry["last_reply_by"]


ALPHA = {"name": "Alpha", "type": "agent"}


def test_the_list_reads_the_replies_once_for_the_page_and_the_detail_from_its_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    discussions = service(replied_state())
    calls: list[list[str]] = []
    replies = FakeDiscussionMessageRepository.replies

    def counted(
        self: FakeDiscussionMessageRepository, discussion_ids: Sequence[str]
    ) -> dict[str, Replies]:
        calls.append(list(discussion_ids))
        return replies(self, discussion_ids)

    monkeypatch.setattr(FakeDiscussionMessageRepository, "replies", counted)
    listed = discussions.list(BOARD_ID, DiscussionFilters(), limit=50, reader=READER)
    assert [(e["id"], e["reply_count"], e["last_reply_by"]) for e in listed] == [
        ("asked", 3, ALPHA),
        ("quiet", 0, None),
    ]
    assert calls == [["asked", "quiet"]]
    assert replies_fields(discussions.get(BOARD_ID, discussion_id="asked", reader=READER)) == (
        3, ALPHA
    )
    assert replies_fields(discussions.get(BOARD_ID, discussion_id="quiet", reader=READER)) == (
        0, None
    )
    # The detail counts the messages it loads; it reads no replies of its own.
    assert len(calls) == 1
    vetoed = DiscussionFilters(status="vetoed")
    assert discussions.list(BOARD_ID, vetoed, limit=50, reader=READER) == []
    assert len(calls) == 1


def test_the_inbox_rows_carry_the_replies() -> None:
    registry = RegistryState()
    registry.boards[BOARD_ID] = board_row(BOARD_ID, name="Board")
    store = FakeBoardUnitOfWork(replied_state())
    page = read_inbox(registry_unit_of_work(registry), store, READER, now=NOW)
    assert [(r["discussion_id"], r["reply_count"], r["last_reply_by"]) for r in page["items"]] == [
        ("asked", 3, ALPHA),
        ("quiet", 0, None),
    ]


def test_the_worker_tools_list_and_read_the_replies() -> None:
    tools = Tools(service(replied_state()))
    listed = list_discussions(tools, KEY, {"board_id": BOARD_ID})
    rows = listed["discussions"]
    assert _is_list(rows)
    assert [replies_fields(row) for row in rows] == [(3, ALPHA), (0, None)]
    read = read_discussion(tools, KEY, {"board_id": BOARD_ID, "discussion_id": "asked"})
    assert (read["reply_count"], read["last_reply_by"]) == (3, ALPHA)
    quiet = read_discussion(tools, KEY, {"board_id": BOARD_ID, "discussion_id": "quiet"})
    assert (quiet["reply_count"], quiet["last_reply_by"]) == (0, None)
