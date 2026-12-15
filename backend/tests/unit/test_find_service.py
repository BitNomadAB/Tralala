"""FindService on in-memory boards: how the text is read (a Ticket, Loop or POC decision key, a UUID
or its start, else words), which boards are read, the direct hit an id gives on each board: a
Ticket, a Loop, a POC decision or a discussion, the last only for an actor who may read discussions,
and the boards whose name or description holds the text.

The service runs its real code; the board databases and the registry are the typed fakes in
``tests/unit/fakes``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from app.core.context import ActorContext
from app.core.errors import Forbidden, NotFound, ValidationFailure
from app.db.generated.board import (
    CardsRow,
    DiscussionMessagesRow,
    DiscussionThreadsRow,
    PocDecisionsRow,
)
from app.services.find import (
    GROUP_LIMIT,
    FindService,
    ReadingKind,
    read_text,
    searchable_boards,
)
from app.services.loop_identifiers import (
    format_loop_key,
    format_poc_key,
    format_ticket_key,
    format_unplanned_key,
)
from tests.unit.fakes.board import (
    CREATED,
    BoardState,
    card_row,
    comment_row,
    discussion_row,
    loop_row,
)
from tests.unit.fakes.board_files import FakeBoardDatabases
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState, board_row

FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"
SHELVED = "33333333-3333-4333-8333-333333333333"
CARD = "a1b2c3d4-564c-5405-a738-6e1f80af88b3"
OTHER_CARD = "a1b2c3d5-0000-4000-8000-000000000000"
READER = frozenset({"cards:read", "discussions:read"})


def actor(scopes: frozenset[str] = READER) -> ActorContext:
    return ActorContext(actor_id="u-1", actor_type="user", actor_name="Ada", scopes=scopes)


# --- reading the text ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("GL014-ET01-001", "ticket_key", "GL014-ET01-001"),
        ("  gl014-et01-001 ", "ticket_key", "GL014-ET01-001"),
        ("gl014-unp-012", "ticket_key", "GL014-UNP-012"),
        ("GL014-QA02-003", "ticket_key", "GL014-QA02-003"),
        ("GL1000-ET100-1000", "ticket_key", "GL1000-ET100-1000"),
        ("gl014-poc-007", "poc_key", "GL014-POC-007"),
        ("gl014", "loop_key", "GL014"),
        ("2X001", "loop_key", "2X001"),
        # Fewer than eight characters in a Loop key's form are a Loop key, even when they are hex.
        ("1d54542", "loop_key", "1D54542"),
        (CARD.upper(), "uuid", CARD),
        (CARD, "uuid", CARD),
        ("A1B2C3D4", "id_prefix", "a1b2c3d4"),
        ("a1b2c3d4-564c", "id_prefix", "a1b2c3d4-564c"),
        ("a1b2c3d4564c54", "id_prefix", "a1b2c3d4-564c-54"),
        (CARD.replace("-", ""), "uuid", CARD),
        ("20261202", "id_prefix", "20261202"),
        ("a1b2c3d", "words", "a1b2c3d"),
        ("a1b2-c3d4", "words", "a1b2-c3d4"),
        ("a1b2c3d4-", "words", "a1b2c3d4-"),
        (CARD + "0", "words", CARD + "0"),
        ("GL01", "words", "GL01"),
        ("GL014-ET1-001", "words", "GL014-ET1-001"),
        ("GL014-POC-01", "words", "GL014-POC-01"),
        ("search words", "words", "search words"),
        (" fix the bug ", "words", "fix the bug"),
    ],
)
def test_the_text_is_read_as_a_key_an_id_or_its_start_or_words(
    text: str, kind: ReadingKind, value: str
) -> None:
    reading = read_text(text)
    assert (reading.kind, reading.value, reading.text) == (kind, value, text.strip())
    assert reading.answer_kind == ("words" if kind == "words" else "id")


def test_every_key_the_server_formats_is_read_as_its_kind() -> None:
    loop_key = format_loop_key("GL", 14)
    assert read_text(loop_key).kind == "loop_key"
    assert read_text(format_loop_key("GL", 1234)).kind == "loop_key"
    assert read_text(format_ticket_key(loop_key, "ET", 1, 1)).kind == "ticket_key"
    assert read_text(format_ticket_key(loop_key, "QA", 12, 1001)).kind == "ticket_key"
    assert read_text(format_unplanned_key(loop_key, 3)).kind == "ticket_key"
    assert read_text(format_poc_key(loop_key, 3)).kind == "poc_key"


# --- the boards ----------------------------------------------------------------------------------


def registry_of(*boards: tuple[str, str, str]) -> RegistryState:
    """Boards as ``(id, name, updated_at)``, every one active."""
    registry = RegistryState()
    registry.boards = {
        board_id: board_row(board_id, name=name).__replace__(updated_at=updated_at)
        for board_id, name, updated_at in boards
    }
    return registry


def test_the_boards_are_the_newest_active_ones_and_say_when_more_were_left_out() -> None:
    registry = registry_of(
        (FIRST, "First", "2026-11-03T00:00:00Z"), (SECOND, "Second", "2026-11-02T00:00:00Z")
    )
    registry.boards[SHELVED] = board_row(SHELVED, status="archived").__replace__(
        updated_at="2026-11-04T00:00:00Z"
    )
    accounts = FakeRegistryUnitOfWork(registry)
    one = searchable_boards(accounts, limit=1)
    assert ([board.id for board in one.boards], one.truncated) == ([FIRST], True)
    two = searchable_boards(accounts, limit=2)
    assert ([board.id for board in two.boards], two.truncated) == ([FIRST, SECOND], False)


# --- the direct hit of a Ticket ------------------------------------------------------------------


@dataclass(slots=True)
class World:
    databases: FakeBoardDatabases
    registry: RegistryState
    service: FindService


def ticket(card_id: str, loop_id: str, key: str, title: str) -> CardsRow:
    return card_row(card_id, "todo", loop_id).__replace__(ticket_key=key, title=title)


def world(tmp_path: Path) -> World:
    """Two boards with the same Ticket key; on ``FIRST`` the Ticket's Loop is completed."""
    databases = FakeBoardDatabases(tmp_path)
    for board_id in (FIRST, SECOND):
        databases.create_database(board_id, "")
    first = BoardState()
    first.loops["l1"] = loop_row("l1", stage="completed", completed_at=CREATED).__replace__(
        key="GL014", name="Global search"
    )
    first.cards[CARD] = ticket(CARD, "l1", "GL014-ET01-001", "Read the text")
    first.cards[OTHER_CARD] = ticket(OTHER_CARD, "l1", "GL014-ET01-002", "Direct hits")
    second = BoardState()
    second.loops["l2"] = loop_row("l2").__replace__(key="GL014", name="Another")
    second.cards["c2"] = ticket("c2", "l2", "GL014-ET01-001", "Same key elsewhere")
    databases.states[FIRST] = first
    databases.states[SECOND] = second
    registry = registry_of(
        (FIRST, "First", "2026-11-03T00:00:00Z"), (SECOND, "Second", "2026-11-02T00:00:00Z")
    )
    service = FindService(databases, FakeRegistryUnitOfWork(registry))
    return World(databases, registry, service)


def test_a_ticket_key_in_any_case_gives_the_ticket_on_every_board_that_has_it(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    result = w.service.find(actor(), " gl014-et01-001 ")
    assert (result["query"], result["kind"]) == ("gl014-et01-001", "id")
    assert result["direct"] == [
        {
            "type": "ticket",
            "board_id": FIRST,
            "board_name": "First",
            "loop_id": "l1",
            "loop_key": "GL014",
            "loop_name": "Global search",
            "card_id": CARD,
            "ticket_key": "GL014-ET01-001",
            "poc_decision_id": None,
            "poc_key": None,
            "discussion_id": None,
            "title": "Read the text",
        },
        {
            "type": "ticket",
            "board_id": SECOND,
            "board_name": "Second",
            "loop_id": "l2",
            "loop_key": "GL014",
            "loop_name": "Another",
            "card_id": "c2",
            "ticket_key": "GL014-ET01-001",
            "poc_decision_id": None,
            "poc_key": None,
            "discussion_id": None,
            "title": "Same key elsewhere",
        },
    ]
    assert (result["discussions"], result["tickets"]) == ([], [])
    assert (result["board_count"], result["truncated"]) == (2, False)


def test_a_uuid_and_its_first_eight_characters_give_the_same_ticket(tmp_path: Path) -> None:
    w = world(tmp_path)
    whole = w.service.find(actor(), CARD.upper())["direct"]
    start = w.service.find(actor(), CARD[:8])["direct"]
    assert [hit["card_id"] for hit in whole] == [CARD]
    assert start == whole
    shared = w.service.find(actor(), CARD[:7])
    assert (shared["kind"], shared["direct"]) == ("words", [])


def test_every_ticket_whose_id_starts_with_the_text_is_a_hit_and_archived_ones_count(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    w.databases.states[FIRST].cards[OTHER_CARD] = w.databases.states[FIRST].cards[
        OTHER_CARD
    ].__replace__(archived_at=CREATED, id="a1b2c3d4-ffff-4000-8000-000000000000")
    hits = w.service.find(actor(), "a1b2c3d4")["direct"]
    assert [hit["card_id"] for hit in hits] == [CARD, "a1b2c3d4-ffff-4000-8000-000000000000"]


def test_an_unknown_key_and_words_find_nothing_direct(tmp_path: Path) -> None:
    w = world(tmp_path)
    assert w.service.find(actor(), "GL014-ET01-099")["direct"] == []
    words = w.service.find(actor(), "Read the text")
    assert (words["kind"], words["direct"], words["board_count"]) == ("words", [], 2)


def test_only_the_newest_active_boards_are_read_and_a_missing_database_is_skipped(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    w.registry.boards[SHELVED] = board_row(SHELVED, name="Shelved", status="archived")
    w.databases.create_database(SHELVED, "")
    w.databases.states[SHELVED] = w.databases.states[SECOND]
    newest = w.service.find(actor(), "GL014-ET01-001", max_boards=1)
    assert [hit["board_id"] for hit in newest["direct"]] == [FIRST]
    assert (newest["board_count"], newest["truncated"]) == (1, True)
    w.databases.delete_database(FIRST)
    gone = w.service.find(actor(), "GL014-ET01-001")
    assert [hit["board_id"] for hit in gone["direct"]] == [SECOND]
    assert gone["board_count"] == 2


@pytest.mark.parametrize("broken", ["unreadable", "unavailable"])
def test_a_board_that_cannot_be_read_is_skipped_and_the_others_answer(
    tmp_path: Path, broken: str
) -> None:
    """A file SQLite refuses, or a schema being repaired (``ServiceUnavailable``), is stepped past
    as a missing one is, on a search across boards and on a search in that board alone."""
    w = world(tmp_path)
    (w.databases.unreadable if broken == "unreadable" else w.databases.unavailable).add(FIRST)
    found = w.service.find(actor(), "GL014-ET01-001")
    assert [hit["board_id"] for hit in found["direct"]] == [SECOND]
    assert found["board_count"] == 2
    alone = w.service.find(actor(), "GL014-ET01-001", board_id=FIRST)
    assert alone["direct"] == []


def test_blank_text_is_refused_and_reading_tickets_needs_its_scope(tmp_path: Path) -> None:
    w = world(tmp_path)
    for blank in ("", "   ", "\t\n"):
        with pytest.raises(ValidationFailure, match="Search text must not be blank") as raised:
            w.service.find(actor(), blank)
        assert (raised.value.status_code, raised.value.code) == (422, "validation_failed")
    with pytest.raises(Forbidden, match="cards:read"):
        w.service.find(actor(frozenset({"discussions:read"})), "GL014-ET01-001")


# --- the direct hit of a Loop, a POC decision and a discussion -----------------------------------

THREAD = "d1e2f3a4-0000-4000-8000-000000000000"
BOARD_THREAD = "d1e2f3a4-1111-4000-8000-000000000000"


def poc(card_id: str | None) -> PocDecisionsRow:
    return PocDecisionsRow(
        id="poc-1",
        loop_id="l1",
        card_id=card_id,
        sequence=1,
        key="GL014-POC-001",
        kind="decision",
        title="Links copied by hand",
        chosen="This one.",
        reason="Because.",
        alternative="That one.",
        change_path="Change it later.",
        missing="",
        builds_on="",
        details="",
        status="ok",
        feedback="",
        feedback_card_id=None,
        created_by_actor_id="agent-1",
        created_by_type="agent",
        created_by_name="Worker",
        created_at=CREATED,
        answered_by_actor_id="u-1",
        answered_by_name="Ada",
        answered_at=CREATED,
        answered_through_channel=None,
        answered_through_key_name=None,
    )


def test_a_loop_key_in_any_case_gives_the_loop_on_every_board_that_has_it(tmp_path: Path) -> None:
    w = world(tmp_path)
    result = w.service.find(actor(), "gl014")
    assert result["kind"] == "id"
    assert [
        (hit["type"], hit["board_name"], hit["loop_id"], hit["loop_key"], hit["title"])
        for hit in result["direct"]
    ] == [
        ("loop", "First", "l1", "GL014", "Global search"),
        ("loop", "Second", "l2", "GL014", "Another"),
    ]
    assert all(hit["card_id"] is None and hit["poc_key"] is None for hit in result["direct"])
    assert w.service.find(actor(), "GL015")["direct"] == []


def test_a_poc_key_gives_the_decision_with_its_loop_for_the_decisions_tab(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.databases.states[FIRST].poc_decisions.append(poc(CARD))
    assert w.service.find(actor(), "gl014-poc-001")["direct"] == [
        {
            "type": "poc_decision",
            "board_id": FIRST,
            "board_name": "First",
            "loop_id": "l1",
            "loop_key": "GL014",
            "loop_name": "Global search",
            "card_id": CARD,
            "ticket_key": "GL014-ET01-001",
            "poc_decision_id": "poc-1",
            "poc_key": "GL014-POC-001",
            "discussion_id": None,
            "title": "Links copied by hand",
        }
    ]
    w.databases.states[FIRST].poc_decisions[0] = poc(None)
    [hit] = w.service.find(actor(), "GL014-POC-001")["direct"]
    assert (hit["loop_id"], hit["card_id"], hit["ticket_key"]) == ("l1", None, None)


def test_a_discussion_id_or_its_first_eight_characters_gives_the_discussion(tmp_path: Path) -> None:
    w = world(tmp_path)
    state = w.databases.states[FIRST]
    state.discussions[THREAD] = discussion_row(THREAD, card_id=CARD, status="closed")
    state.discussions[BOARD_THREAD] = discussion_row(BOARD_THREAD)
    whole = w.service.find(actor(), THREAD.upper())["direct"]
    assert whole == [
        {
            "type": "discussion",
            "board_id": FIRST,
            "board_name": "First",
            "loop_id": "l1",
            "loop_key": "GL014",
            "loop_name": "Global search",
            "card_id": CARD,
            "ticket_key": "GL014-ET01-001",
            "poc_decision_id": None,
            "poc_key": None,
            "discussion_id": THREAD,
            "title": f"Discussion {THREAD}",
        }
    ]
    start = w.service.find(actor(), THREAD[:8])["direct"]
    assert [(hit["discussion_id"], hit["loop_id"], hit["card_id"]) for hit in start] == [
        (THREAD, "l1", CARD),
        (BOARD_THREAD, None, None),
    ]


def test_without_the_right_to_read_discussions_they_are_left_out_and_nothing_else_changes(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    state = w.databases.states[FIRST]
    state.discussions[THREAD] = discussion_row(THREAD, card_id=CARD)
    # A discussion whose id starts as a Ticket's does: only the discussion depends on the right.
    shared = CARD[:8] + "-9999-4000-8000-000000000000"
    state.discussions[shared] = discussion_row(shared)
    tickets_only = actor(frozenset({"cards:read"}))
    assert w.service.find(tickets_only, THREAD)["direct"] == []
    everything = w.service.find(actor(), CARD[:8])
    narrowed = w.service.find(tickets_only, CARD[:8])
    assert [hit["type"] for hit in everything["direct"]] == ["ticket", "discussion"]
    # The thread on the Ticket is in the discussions group, which also needs the right.
    assert [hit["discussion_id"] for hit in everything["discussions"]] == [THREAD]
    assert narrowed == {**everything, "direct": everything["direct"][:1], "discussions": []}


# --- the discussions that point at the Ticket or mention the text ---------------------------------


def message(
    message_id: str,
    discussion_id: str,
    *,
    content: str = "words",
    ref_card_id: str | None = None,
    deleted: bool = False,
) -> DiscussionMessagesRow:
    return DiscussionMessagesRow(
        id=message_id,
        discussion_id=discussion_id,
        parent_message_id=None,
        author_actor_id="u-1",
        author_type="user",
        author_name="Ada",
        author_role=None,
        content=content,
        status="posted",
        model=None,
        created_at=CREATED,
        deleted_at=CREATED if deleted else None,
        round_number=0,
        content_sha256=None,
        answer_json="{}",
        after_closed=0,
        ref_card_id=ref_card_id,
        human_content=None,
        edited_at=None,
    )


def thread(
    discussion_id: str,
    active: str,
    *,
    card_id: str | None = None,
    status: str = "open",
    title: str = "",
    goal: str = "",
) -> DiscussionThreadsRow:
    return discussion_row(discussion_id, card_id=card_id, status=status).__replace__(
        title=title or f"Thread {discussion_id}", goal=goal, last_activity_at=active
    )


def threads_on(state: BoardState, *threads: DiscussionThreadsRow) -> None:
    for row in threads:
        state.discussions[row.id] = row


def test_a_thread_points_at_the_ticket_is_on_it_or_mentions_its_key_and_closed_ones_count(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    first = w.databases.states[FIRST]
    threads_on(
        first,
        thread("t-ref", "2026-11-09T00:00:00Z"),
        thread("t-on", "2026-11-08T00:00:00Z", card_id=CARD, status="closed"),
        thread("t-text", "2026-11-07T00:00:00Z", card_id=OTHER_CARD),
        thread("t-title", "2026-11-06T00:00:00Z", title="Follow up on gl014-et01-001"),
        thread("t-goal", "2026-11-05T00:00:00Z", goal="Is GL014-ET01-001 done?"),
        # Pointing at the Ticket comes before being on it.
        thread("t-both", "2026-11-04T00:00:00Z", card_id=CARD),
        thread("t-cancelled", "2026-11-10T00:00:00Z", card_id=CARD, status="cancelled"),
        thread("t-deleted", "2026-11-10T00:00:00Z"),
        thread("t-other", "2026-11-10T00:00:00Z", card_id=OTHER_CARD),
    )
    first.discussion_messages += [
        message("m1", "t-ref", ref_card_id=CARD),
        message("m2", "t-text", content="Replaced by GL014-ET01-001."),
        message("m3", "t-both", ref_card_id=CARD),
        message("m4", "t-deleted", content="GL014-ET01-001", ref_card_id=CARD, deleted=True),
        message("m5", "t-other", ref_card_id=OTHER_CARD, content="Not this one."),
    ]
    # The same key on the second board is that board's own Ticket.
    threads_on(w.databases.states[SECOND], thread("t-second", "2026-11-03T00:00:00Z", card_id="c2"))
    result = w.service.find(actor(), "GL014-ET01-001")
    assert [(hit["discussion_id"], hit["reason"]) for hit in result["discussions"]] == [
        ("t-ref", "refers_to_ticket"),
        ("t-on", "on_ticket"),
        ("t-text", "mentions_text"),
        ("t-title", "mentions_text"),
        ("t-goal", "mentions_text"),
        ("t-both", "refers_to_ticket"),
        ("t-second", "on_ticket"),
    ]
    assert result["discussions_truncated"] is False
    assert result["discussions"][1] == {
        "board_id": FIRST,
        "board_name": "First",
        "discussion_id": "t-on",
        "title": "Thread t-on",
        "status": "closed",
        "card_id": CARD,
        "ticket_key": "GL014-ET01-001",
        "loop_id": "l1",
        "last_activity_at": "2026-11-08T00:00:00Z",
        "reason": "on_ticket",
    }
    ref = result["discussions"][0]
    assert (ref["status"], ref["card_id"], ref["ticket_key"], ref["loop_id"]) == (
        "open",
        None,
        None,
        None,
    )
    # The Ticket's id finds the same threads on its board: the pointers, and its key as text.
    by_id = w.service.find(actor(), CARD)["discussions"]
    assert [hit["discussion_id"] for hit in by_id] == [
        "t-ref",
        "t-on",
        "t-text",
        "t-title",
        "t-goal",
        "t-both",
    ]


def test_words_find_the_threads_whose_title_question_or_messages_hold_them_literally(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    first = w.databases.states[FIRST]
    threads_on(
        first,
        thread("t-title", "2026-11-09T00:00:00Z", title="The LOGIN page"),
        thread("t-goal", "2026-11-08T00:00:00Z", goal="Why does login fail?"),
        thread("t-message", "2026-11-07T00:00:00Z", card_id=CARD),
        thread("t-none", "2026-11-06T00:00:00Z"),
        thread("t-percent", "2026-11-05T00:00:00Z", title="Raise it by 50% now"),
        thread("t-digits", "2026-11-04T00:00:00Z", title="Raise it by 500 now"),
    )
    first.discussion_messages.append(message("m1", "t-message", content="See the login form."))
    first.discussion_messages.append(message("m2", "t-none", content="Nothing here."))
    words = w.service.find(actor(), "login")
    assert words["kind"] == "words"
    assert [(hit["discussion_id"], hit["reason"]) for hit in words["discussions"]] == [
        ("t-title", "mentions_text"),
        ("t-goal", "mentions_text"),
        ("t-message", "mentions_text"),
    ]
    # A Ticket's own thread is found by the words, not because it is on a Ticket.
    assert words["discussions"][2]["ticket_key"] == "GL014-ET01-001"
    # % and _ are the text, not wildcards.
    percent = w.service.find(actor(), "by 50%")["discussions"]
    assert [hit["discussion_id"] for hit in percent] == ["t-percent"]
    assert w.service.find(actor(), "by_50")["discussions"] == []


def test_without_the_right_to_read_discussions_the_group_is_empty_and_not_truncated(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    threads_on(
        w.databases.states[FIRST],
        *(thread(f"t-{n}", f"2026-11-0{n}T00:00:00Z", card_id=CARD) for n in range(1, 10)),
    )
    everything = w.service.find(actor(), "GL014-ET01-001")
    assert (len(everything["discussions"]), everything["discussions_truncated"]) == (8, True)
    narrowed = w.service.find(actor(frozenset({"cards:read"})), "GL014-ET01-001")
    assert (narrowed["discussions"], narrowed["discussions_truncated"]) == ([], False)


def test_the_discussions_are_cut_to_eight_newest_first_over_every_board(tmp_path: Path) -> None:
    w = world(tmp_path)
    first, second = w.databases.states[FIRST], w.databases.states[SECOND]
    threads_on(
        first,
        *(thread(f"a-{n}", f"2026-11-0{n}T00:00:00Z", title="cap") for n in range(1, 6)),
    )
    threads_on(
        second,
        *(thread(f"b-{n}", f"2026-11-0{n}T12:00:00Z", title="cap") for n in range(1, 5)),
    )
    nine = w.service.find(actor(), "cap")
    assert [hit["discussion_id"] for hit in nine["discussions"]] == [
        "a-5",
        "b-4",
        "a-4",
        "b-3",
        "a-3",
        "b-2",
        "a-2",
        "b-1",
    ]
    assert nine["discussions_truncated"] is True
    del second.discussions["b-1"]
    eight = w.service.find(actor(), "cap")
    assert (len(eight["discussions"]), eight["discussions_truncated"]) == (8, False)
    # Equal activity is ordered by id.
    threads_on(second, thread("a-0", "2026-11-05T00:00:00Z", title="cap"))
    tied = w.service.find(actor(), "cap")["discussions"]
    assert [hit["discussion_id"] for hit in tied[:2]] == ["a-0", "a-5"]


# --- the other Tickets that mention the text -----------------------------------------------------


def mentioning_ticket(
    card_id: str, loop_id: str, updated: str, *, title: str = "", description: str = ""
) -> CardsRow:
    return card_row(card_id, "todo", loop_id).__replace__(
        ticket_key=f"KEY-{card_id}",
        title=title or f"Ticket {card_id}",
        description=description,
        updated_at=updated,
    )


def tickets_on(state: BoardState, *cards: CardsRow) -> None:
    for row in cards:
        state.cards[row.id] = row


def test_other_tickets_mention_the_key_in_a_title_description_or_comment_and_never_itself(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    first, second = w.databases.states[FIRST], w.databases.states[SECOND]
    tickets_on(
        first,
        mentioning_ticket("k-title", "l1", "2026-11-09T00:00:00Z", title="Redo gl014-et01-001"),
        mentioning_ticket(
            "k-desc", "l1", "2026-11-08T00:00:00Z", description="Builds on GL014-ET01-001."
        ),
        mentioning_ticket("k-comment", "l1", "2026-11-07T00:00:00Z"),
        # The title comes before a comment that also holds the key.
        mentioning_ticket("k-both", "l1", "2026-11-06T00:00:00Z", title="After GL014-ET01-001"),
        mentioning_ticket("k-none", "l1", "2026-11-10T00:00:00Z"),
    )
    for comment_id, card_id, content in (
        ("m1", "k-comment", "Replaces GL014-ET01-001."),
        ("m2", "k-both", "GL014-ET01-001"),
        ("m3", "k-none", "Nothing here."),
        # The Ticket that bears the key mentions itself: it stays out of the group.
        ("m4", CARD, "GL014-ET01-001 done."),
    ):
        first.comments[comment_id] = comment_row(
            comment_id, card_id, actor_id="u-1", content=content
        )
    # On the second board its own Ticket with the key stays out, another one that names it is in.
    second.cards["c2"] = second.cards["c2"].__replace__(description="This is GL014-ET01-001.")
    tickets_on(
        second,
        mentioning_ticket("k-second", "l2", "2026-11-05T00:00:00Z", title="See GL014-ET01-001"),
    )
    result = w.service.find(actor(), "GL014-ET01-001")
    assert [(hit["card_id"], hit["found_in"]) for hit in result["tickets"]] == [
        ("k-title", "title"),
        ("k-desc", "description"),
        ("k-comment", "comment"),
        ("k-both", "title"),
        ("k-second", "title"),
    ]
    assert result["tickets_truncated"] is False
    # The Loop is completed, and its Tickets are found all the same.
    assert result["tickets"][2] == {
        "board_id": FIRST,
        "board_name": "First",
        "loop_id": "l1",
        "loop_key": "GL014",
        "loop_name": "Global search",
        "card_id": "k-comment",
        "ticket_key": "KEY-k-comment",
        "title": "Ticket k-comment",
        "found_in": "comment",
    }
    # The Ticket's id looks for its key on its own board and leaves it out there too.
    by_id = w.service.find(actor(), CARD.upper())["tickets"]
    assert [hit["card_id"] for hit in by_id] == ["k-title", "k-desc", "k-comment", "k-both"]
    # A comment that is deleted is gone, and no longer finds its Ticket.
    del first.comments["m1"]
    after = w.service.find(actor(), "GL014-ET01-001")["tickets"]
    assert "k-comment" not in [hit["card_id"] for hit in after]


def test_words_find_tickets_literally_and_the_group_needs_no_right_to_read_discussions(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    first = w.databases.states[FIRST]
    tickets_on(
        first,
        mentioning_ticket("k-percent", "l1", "2026-11-09T00:00:00Z", title="Raise it by 50% now"),
        mentioning_ticket("k-digits", "l1", "2026-11-08T00:00:00Z", title="Raise it by 500 now"),
    )
    found = w.service.find(actor(frozenset({"cards:read"})), "BY 50%")
    assert [hit["card_id"] for hit in found["tickets"]] == ["k-percent"]
    assert w.service.find(actor(), "by_50")["tickets"] == []


def test_the_tickets_are_cut_to_eight_newest_first_over_every_board(tmp_path: Path) -> None:
    w = world(tmp_path)
    first, second = w.databases.states[FIRST], w.databases.states[SECOND]
    tickets_on(
        first,
        *(
            mentioning_ticket(f"a-{n}", "l1", f"2026-11-0{n}T00:00:00Z", title="cap")
            for n in range(1, 6)
        ),
    )
    tickets_on(
        second,
        *(
            mentioning_ticket(f"b-{n}", "l2", f"2026-11-0{n}T12:00:00Z", title="cap")
            for n in range(1, 5)
        ),
    )
    nine = w.service.find(actor(), "cap")
    assert [hit["card_id"] for hit in nine["tickets"]] == [
        "a-5",
        "b-4",
        "a-4",
        "b-3",
        "a-3",
        "b-2",
        "a-2",
        "b-1",
    ]
    assert nine["tickets_truncated"] is True
    del second.cards["b-1"]
    eight = w.service.find(actor(), "cap")
    assert (len(eight["tickets"]), eight["tickets_truncated"]) == (8, False)
    # Equal update times are ordered by id.
    tickets_on(second, mentioning_ticket("a-0", "l2", "2026-11-05T00:00:00Z", title="cap"))
    tied = w.service.find(actor(), "cap")["tickets"]
    assert [hit["card_id"] for hit in tied[:2]] == ["a-0", "a-5"]


def test_a_named_board_is_the_only_one_read_whatever_its_status_and_an_unknown_one_is_refused(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    second = w.service.find(actor(), "GL014-ET01-001", board_id=SECOND.upper())
    assert [hit["board_id"] for hit in second["direct"]] == [SECOND]
    assert (second["board_count"], second["truncated"]) == (1, False)
    w.registry.boards[SECOND] = w.registry.boards[SECOND].__replace__(status="archived")
    archived = w.service.find(actor(), "GL014-ET01-001", board_id=SECOND)
    assert [hit["board_id"] for hit in archived["direct"]] == [SECOND]
    for unknown in (SHELVED, "not-a-board"):
        with pytest.raises(NotFound, match="Board not found"):
            w.service.find(actor(), "GL014-ET01-001", board_id=unknown)


# --- the boards the text names -------------------------------------------------------------------

PLATFORM = "44444444-4444-4444-8444-444444444444"
GLOBAL = "55555555-5555-4555-8555-555555555555"


def test_a_board_is_found_by_its_name_or_description_letter_case_ignored(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.registry.boards[PLATFORM] = board_row(PLATFORM, name="Platform").__replace__(
        description="Holds the payment work"
    )
    by_name = w.service.find(actor(), "pLATform")
    assert by_name["boards"] == [
        {
            "board_id": PLATFORM,
            "board_name": "Platform",
            "description": "Holds the payment work",
            "status": "active",
        }
    ]
    assert by_name["boards_truncated"] is False
    by_description = w.service.find(actor(), "PAYMENT work")
    assert [hit["board_id"] for hit in by_description["boards"]] == [PLATFORM]
    assert w.service.find(actor(), "nothing like it")["boards"] == []


def test_an_archived_board_is_found_with_its_status_and_the_global_board_never(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    w.registry.boards[SHELVED] = board_row(SHELVED, name="Shelved plans", status="archived")
    w.registry.boards[GLOBAL] = board_row(GLOBAL, name="Global plans", is_global=True)
    result = w.service.find(actor(), "plans")
    assert [(hit["board_id"], hit["status"]) for hit in result["boards"]] == [
        (SHELVED, "archived")
    ]
    # The archived board is named, but its database is still never read.
    assert result["board_count"] == 2


def test_the_boards_are_cut_to_the_group_limit_newest_first(tmp_path: Path) -> None:
    w = world(tmp_path)
    ids = [f"{index:08d}-0000-4000-8000-000000000000" for index in range(GROUP_LIMIT + 1)]
    for index, board_id in enumerate(ids):
        w.registry.boards[board_id] = board_row(board_id, name=f"Cap {index}").__replace__(
            updated_at=f"2026-11-{10 + index:02d}T00:00:00Z"
        )
    nine = w.service.find(actor(), "cap")
    assert [hit["board_id"] for hit in nine["boards"]] == ids[::-1][:GROUP_LIMIT]
    assert nine["boards_truncated"] is True
    del w.registry.boards[ids[0]]
    eight = w.service.find(actor(), "cap")
    assert (len(eight["boards"]), eight["boards_truncated"]) == (GROUP_LIMIT, False)


def test_a_named_board_gives_no_boards(tmp_path: Path) -> None:
    w = world(tmp_path)
    result = w.service.find(actor(), "Second", board_id=SECOND)
    assert (result["boards"], result["boards_truncated"]) == ([], False)
    assert [hit["board_id"] for hit in w.service.find(actor(), "Second")["boards"]] == [SECOND]


def test_a_ticket_key_no_board_holds_gives_no_boards_and_still_its_direct_hits(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    result = w.service.find(actor(), "GL014-ET01-001")
    assert (result["boards"], result["boards_truncated"]) == ([], False)
    assert [hit["board_id"] for hit in result["direct"]] == [FIRST, SECOND]


SLASHED = "66666666-6666-4666-8666-666666666666"


def test_the_wildcards_and_the_escape_character_find_only_a_board_that_holds_them(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    w.registry.boards[PLATFORM] = board_row(PLATFORM, name="Under_score")
    w.registry.boards[SHELVED] = board_row(SHELVED, name="Half 50% done")
    w.registry.boards[SLASHED] = board_row(SLASHED, name="Back\\slash")
    assert [hit["board_id"] for hit in w.service.find(actor(), "_")["boards"]] == [PLATFORM]
    assert [hit["board_id"] for hit in w.service.find(actor(), "%")["boards"]] == [SHELVED]
    assert [hit["board_id"] for hit in w.service.find(actor(), "\\")["boards"]] == [SLASHED]
    # As wildcards these would match "Under_score" and "Half 50% done"; as text they match nothing.
    assert w.service.find(actor(), "U_d")["boards"] == []
    assert w.service.find(actor(), "H%done")["boards"] == []
