"""Why an agent's call failed, as a class a reader may be told (``app/services/failure_kinds.py``),
and the places that read a stored error again on the way out: the activity feed's entry of a
failed mention (``activity.entry_changes``) and a replayed ``agent_failed`` event
(``events.failed_payload``)."""

from __future__ import annotations

import json

import pytest

from app.core.context import ActorContext
from app.services.activity import entry_changes, feed_entry
from app.services.events import AGENT_FAILED, MESSAGE_CREATED, EventService, failed_payload
from app.services.failure_kinds import FAILURE_REASONS, OWN_ERRORS, reader_kind, reason_words
from app.services.runtime import timeout_error
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    activity_row,
    card_row,
    discussion_row,
    list_row,
    loop_row,
)

NOW = "2026-11-03T10:00:00Z"
THREAD = "thread-1"
CARD = "card-1"
WORDS = "HTTP 503: down at 10.0.0.9 for account acme"


@pytest.mark.parametrize(
    ("stored", "kind"),
    [
        (WORDS, "error_status"),
        ("tools_refused: HTTP 400: no tools", "error_status"),
        ("a2a:-32000", "error_status"),
        (timeout_error(60), "timed_out"),
        ("ConnectError", "could_not_connect"),
        ("malformed_response", "unreadable"),
        ("something else entirely", "failed"),
        *((kind, kind) for kind in FAILURE_REASONS),
        *((own, own) for own in OWN_ERRORS),
    ],
)
def test_a_stored_error_reads_as_its_class_and_a_class_reads_as_itself(
    stored: str, kind: str
) -> None:
    assert reader_kind(stored) == kind
    assert reader_kind(reader_kind(stored)) == kind
    assert reason_words(stored) in {*FAILURE_REASONS.values(), *OWN_ERRORS.values()}


def test_a_failed_mentions_activity_entry_is_answered_with_its_class() -> None:
    raw = json.dumps({"job_id": "j-1", "agent_id": "alpha", "error": WORDS})
    assert entry_changes("comment.agent_failed", raw) == {
        "job_id": "j-1",
        "agent_id": "alpha",
        "error": "error_status",
    }
    # Every other entry is answered as stored, an error field included.
    assert entry_changes("card.updated", raw) == json.loads(raw)
    assert entry_changes("comment.agent_failed", "not json") == {}
    row = activity_row("e-1", "comment.agent_failed", CARD, actor_id="alpha", changes_json=raw)
    changes = feed_entry(row)["changes"]
    assert isinstance(changes, dict)
    assert changes["error"] == "error_status"


def test_a_replayed_agent_failed_event_is_answered_with_its_class() -> None:
    def stored(type_: str, payload: dict[str, object]) -> dict[str, object]:
        return {"seq": 3, "id": "e-3", "type": type_, "payload_json": json.dumps(payload)}

    failed = failed_payload(stored(AGENT_FAILED, {"agent": "Beta", "error": WORDS}))
    assert failed["payload"] == {"agent": "Beta", "error": "error_status"}
    kept = failed_payload(stored(AGENT_FAILED, {"agent": "Beta", "error": "timed_out"}))
    assert kept["payload"] == {"agent": "Beta", "error": "timed_out"}
    other = failed_payload(stored(MESSAGE_CREATED, {"error": WORDS}))
    assert other["payload"] == {"error": WORDS}


def test_both_replays_answer_an_old_agent_failed_with_its_class() -> None:
    """Events stored before the rule, on a thread and on a Ticket, replayed as a reconnecting
    stream and the history route read them."""
    state = BoardState()
    state.loops["loop-a"] = loop_row("loop-a")
    state.lists["list-a"] = list_row("list-a", "loop-a", 1)
    state.cards[CARD] = card_row(CARD, "list-a", "loop-a")
    state.discussions[THREAD] = discussion_row(THREAD)
    store = FakeBoardUnitOfWork(state)
    service = EventService(FakeBoardChecks(), store, clock=clock_at(NOW))
    with store.writer(BOARD_ID) as repos:
        service.record(repos, discussion_id=THREAD, type=AGENT_FAILED, payload={"error": WORDS})
        service.record_card(repos, card_id=CARD, type=AGENT_FAILED, payload={"error": WORDS})
    ada = ActorContext(actor_id="actor-1", actor_type="user", actor_name="Ada")
    [thread_event] = service.replay(BOARD_ID, discussion_id=THREAD, reader=ada)
    [card_event] = service.replay_card(BOARD_ID, card_id=CARD)
    assert thread_event["payload"] == card_event["payload"] == {"error": "error_status"}
