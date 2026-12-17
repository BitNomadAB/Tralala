"""Deleted means deleted for every reader, and an edit is marked: the stored events follow."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import TypeIs

from pydantic import JsonValue

from app.core.context import ActorContext
from app.schemas.discussions import (
    DiscussionCreate,
    DiscussionMessageCreate,
    DiscussionMessageOut,
    DiscussionMessageUpdate,
    DiscussionUpdate,
)
from app.services.agent_tools_discussions import thread_view
from app.services.discussion_editing import deleted_payload, edited_payload
from app.services.discussions import DiscussionEntry
from app.services.events import MESSAGE_CREATED, MESSAGE_DELETED, MESSAGE_UPDATED, EventService
from tests.unit.fakes.board import BOARD_ID
from tests.unit.fakes.registry import actor_row
from tests.unit.test_discussion_editing import KEY_A, KEY_B, PERSON
from tests.unit.test_discussion_services import NOW, World, world

OLD = "The old plan names the vendor"
NEW = "The plan without the vendor"


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _messages(entry: Mapping[str, object]) -> list[Mapping[str, object]]:
    raw = entry["messages"]
    assert _is_list(raw)
    found = [item for item in raw if _is_mapping(item)]
    assert len(found) == len(raw)
    return found


def _with_events(actor_opens: bool = False) -> tuple[World, str, EventService]:
    opener: ActorContext = KEY_A if actor_opens else PERSON
    w = world()
    for actor in (KEY_A, KEY_B, PERSON):
        kind = "user" if actor.credential_id is None else "agent"
        w.registry.actors[actor.actor_id] = actor_row(
            actor.actor_id, type_=kind, name=actor.actor_name or actor.actor_id
        )
    created = w.discussions.create(
        opener,
        BOARD_ID,
        DiscussionCreate(
            title="A question",
            goal="The question",
            human_goal="The question" if opener.credential_id is not None else None,
        ),
    )
    thread_id = str(created["id"])
    return w, thread_id, w.discussions.events


def _reply(w: World, thread_id: str, content: str = OLD) -> str:
    after = w.discussions.add_message(
        KEY_B,
        BOARD_ID,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(content=content, human_content=content),
    )
    return str(_messages(after)[-1]["id"])


def _edit(w: World, thread_id: str, message_id: str, text: str) -> DiscussionEntry:
    return w.discussions.edit_message(
        KEY_B,
        BOARD_ID,
        discussion_id=thread_id,
        message_id=message_id,
        payload=DiscussionMessageUpdate(content=text, human_content=text),
    )


def _stored(w: World, thread_id: str) -> list[str]:
    return [row.payload_json for row in w.state.discussion_events if row.discussion_id == thread_id]


def _payload(event: Mapping[str, object]) -> Mapping[str, object]:
    payload = event["payload"]
    assert _is_mapping(payload)
    return payload


def _of_type(events: Sequence[Mapping[str, object]], kind: str) -> list[Mapping[str, object]]:
    return [_payload(event) for event in events if event["type"] == kind]


def test_a_message_has_no_edited_at_before_an_edit() -> None:
    w, thread_id, _ = _with_events()
    reply_id = _reply(w, thread_id)
    detail = w.discussions.get(BOARD_ID, discussion_id=thread_id, reader=PERSON)
    reply = next(m for m in _messages(detail) if m["id"] == reply_id)
    assert reply["edited_at"] is None
    assert DiscussionMessageOut.model_validate(reply).edited_at is None
    assert all(view["edited_at"] is None for view in _views(detail))


def test_an_edit_rewrites_every_stored_event_and_the_replay_gives_the_new_text() -> None:
    w, thread_id, events = _with_events()
    reply_id = _reply(w, thread_id)
    assert any(OLD in payload for payload in _stored(w, thread_id))
    detail = _edit(w, thread_id, reply_id, NEW)
    assert not any(OLD in payload for payload in _stored(w, thread_id))
    reply = next(m for m in _messages(detail) if m["id"] == reply_id)
    assert (reply["content"], reply["edited_at"]) == (NEW, NOW)
    assert DiscussionMessageOut.model_validate(reply).edited_at == NOW
    replayed = events.replay(BOARD_ID, discussion_id=thread_id, reader=PERSON)
    created = _of_type(replayed, MESSAGE_CREATED)
    assert [(p["content"], p["human_content"], p["edited_at"]) for p in created] == [
        (NEW, NEW, NOW)
    ]
    assert _of_type(replayed, MESSAGE_UPDATED) == [
        {"message_id": reply_id, "content": NEW, "human_content": NEW, "edited_at": NOW}
    ]
    edited_view = next(view for view in _views(detail) if view["id"] == reply_id)
    assert edited_view["edited_at"] == NOW


def test_a_second_edit_leaves_no_earlier_text_in_any_event() -> None:
    w, thread_id, _ = _with_events()
    reply_id = _reply(w, thread_id)
    for text in ("Between the two", NEW):
        _edit(w, thread_id, reply_id, text)
    stored = _stored(w, thread_id)
    assert not any(OLD in payload or "Between the two" in payload for payload in stored)
    assert sum(NEW in payload for payload in stored) == 3


def test_a_delete_takes_the_text_out_of_every_stored_event() -> None:
    w, thread_id, events = _with_events()
    reply_id = _reply(w, thread_id)
    _edit(w, thread_id, reply_id, NEW)
    w.discussions.delete_message(PERSON, BOARD_ID, discussion_id=thread_id, message_id=reply_id)
    stored = _stored(w, thread_id)
    assert not any(OLD in payload or NEW in payload for payload in stored)
    replayed = events.replay(BOARD_ID, discussion_id=thread_id, reader=PERSON)
    created = _of_type(replayed, MESSAGE_CREATED)
    assert len(created) == 1
    assert "content" not in created[0] and "human_content" not in created[0]
    assert (created[0]["message_id"], created[0]["deleted"]) == (reply_id, True)
    updated = _of_type(replayed, MESSAGE_UPDATED)
    assert [("content" in p, p["deleted"]) for p in updated] == [(False, True)]
    assert _of_type(replayed, MESSAGE_DELETED) == [{"message_id": reply_id}]


def test_a_delete_leaves_the_other_messages_events_alone() -> None:
    w, thread_id, _ = _with_events()
    kept_id = _reply(w, thread_id, "Kept as it was")
    gone_id = _reply(w, thread_id)
    w.discussions.delete_message(PERSON, BOARD_ID, discussion_id=thread_id, message_id=gone_id)
    kept = [
        json.loads(payload)
        for payload in _stored(w, thread_id)
        if json.loads(payload).get("message_id") == kept_id
    ]
    assert [(p["content"], "deleted" in p) for p in kept] == [("Kept as it was", False)]


def test_editing_the_opening_question_marks_its_message() -> None:
    w, thread_id, events = _with_events(actor_opens=True)
    w.discussions.edit(
        KEY_A,
        BOARD_ID,
        discussion_id=thread_id,
        payload=DiscussionUpdate(goal="A clearer question", human_goal="A clearer question"),
    )
    detail = w.discussions.get(BOARD_ID, discussion_id=thread_id, reader=PERSON)
    first = _messages(detail)[0]
    assert (first["content"], first["edited_at"]) == ("A clearer question", NOW)
    updated = _of_type(
        events.replay(BOARD_ID, discussion_id=thread_id, reader=PERSON), MESSAGE_UPDATED
    )
    assert [(p["message_id"], p["content"]) for p in updated] == [
        (first["id"], "A clearer question")
    ]


def test_a_payload_without_the_messages_text_is_left_as_it_is() -> None:
    ids_only: dict[str, JsonValue] = {"message_id": "m-1", "participant_id": "p-1"}
    assert edited_payload(ids_only, content=NEW, human_content=None, edited_at=NOW) is None
    assert deleted_payload(ids_only, deleted_at=NOW) is None
    holding: dict[str, JsonValue] = {"message_id": "m-1", "content": OLD, "author_name": "Ada"}
    assert deleted_payload(holding, deleted_at=NOW) == {
        "message_id": "m-1",
        "author_name": "Ada",
        "deleted": True,
        "deleted_at": NOW,
    }


def _views(detail: DiscussionEntry) -> list[Mapping[str, object]]:
    view = thread_view(detail, include_prose=True)
    return _messages(view)
