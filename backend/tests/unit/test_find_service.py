"""FindService on in-memory boards: how the text is read (a Ticket, Loop or POC decision key, a UUID
or its start, else words), which boards are read, and the direct hit an id gives on each board.

The service runs its real code; the board databases and the registry are the typed fakes in
``tests/unit/fakes``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from app.core.context import ActorContext
from app.core.errors import Forbidden, ValidationFailure
from app.db.generated.board import CardsRow
from app.services.find import FindService, ReadingKind, read_text, searchable_boards
from app.services.loop_identifiers import (
    format_loop_key,
    format_poc_key,
    format_ticket_key,
    format_unplanned_key,
)
from tests.unit.fakes.board import CREATED, BoardState, card_row, loop_row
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


def test_blank_text_is_refused_and_reading_tickets_needs_its_scope(tmp_path: Path) -> None:
    w = world(tmp_path)
    for blank in ("", "   ", "\t\n"):
        with pytest.raises(ValidationFailure, match="Search text must not be blank") as raised:
            w.service.find(actor(), blank)
        assert (raised.value.status_code, raised.value.code) == (422, "validation_failed")
    with pytest.raises(Forbidden, match="cards:read"):
        w.service.find(actor(frozenset({"discussions:read"})), "GL014-ET01-001")
