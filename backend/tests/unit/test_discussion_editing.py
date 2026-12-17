"""Editing and soft-deleting discussion threads and messages on the fakes."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeIs

import pytest

from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden, NotFound
from app.schemas.discussions import (
    DiscussionCreate,
    DiscussionMessageCreate,
    DiscussionMessageUpdate,
    DiscussionUpdate,
    PrivateDiscussionCreate,
    PrivateParticipantIn,
)
from app.services.discussion_editing import DISCUSSION_HAS_ACTIVITY
from app.services.discussion_reading import DiscussionFilters
from app.services.discussion_titles import TitleRefusal
from tests.unit.fakes.board import BOARD_ID
from tests.unit.fakes.registry import actor_row
from tests.unit.test_discussion_services import World, world

SCOPES = frozenset({"discussions:read", "discussions:write", "boards:read"})
PERSON = ActorContext(
    actor_id="user-1", actor_type="user", actor_name="Ada", scopes=SCOPES
)
KEY_A = ActorContext(
    actor_id="key-a",
    actor_type="agent",
    actor_name="Key A",
    credential_id="cred-a",
    scopes=SCOPES,
)
KEY_B = ActorContext(
    actor_id="key-b",
    actor_type="agent",
    actor_name="Key B",
    credential_id="cred-b",
    scopes=SCOPES,
)


def _open_by(actor: ActorContext):
    w = world()
    w.registry.actors["key-a"] = actor_row("key-a", type_="agent", name="Key A")
    w.registry.actors["key-b"] = actor_row("key-b", type_="agent", name="Key B")
    w.registry.actors["user-1"] = actor_row("user-1", type_="user", name="Ada")
    created = w.discussions.create(
        actor,
        BOARD_ID,
        DiscussionCreate(
            title="Initial title",
            goal="Initial question",
            human_goal="Initial plain summary" if actor.credential_id is not None else None,
        ),
    )
    return w, str(created["id"])


def test_opener_key_can_edit_and_soft_delete_before_any_reply() -> None:
    w, thread_id = _open_by(KEY_A)
    edited = w.discussions.edit(
        KEY_A,
        BOARD_ID,
        discussion_id=thread_id,
        payload=DiscussionUpdate(
            title="Fixed title", goal="Fixed question", human_goal="Updated plain summary"
        ),
    )
    assert edited["title"] == "Fixed title"
    assert edited["goal"] == "Fixed question"

    deleted = w.discussions.delete(KEY_A, BOARD_ID, discussion_id=thread_id)
    assert deleted == {"deleted": True, "discussion_id": thread_id}
    with pytest.raises(NotFound):
        w.discussions.get(BOARD_ID, discussion_id=thread_id, reader=PERSON)
    listed = w.discussions.list(BOARD_ID, DiscussionFilters(), limit=50, reader=PERSON)
    assert all(entry["id"] != thread_id for entry in listed)


# A title written before the title rule: over 80 characters and naming a file.
OLD_TITLE = "Where the session settings in app/settings.py should live " + "x" * 40


def _old_title(w: World, discussion_id: str) -> None:
    thread = w.state.discussions[discussion_id]
    w.state.discussions[discussion_id] = thread.__replace__(title=OLD_TITLE)


def test_an_old_title_sent_unchanged_with_a_new_question_is_kept() -> None:
    w, discussion_id = _open_by(PERSON)
    _old_title(w, discussion_id)
    update = DiscussionUpdate(title=f"  {OLD_TITLE} ", goal="A new question")
    edited = w.discussions.edit(PERSON, BOARD_ID, discussion_id=discussion_id, payload=update)
    assert (edited["title"], edited["goal"]) == (OLD_TITLE, "A new question")
    assert w.state.discussions[discussion_id].title == OLD_TITLE


def test_an_old_title_changed_by_one_character_is_held_to_the_rule() -> None:
    w, discussion_id = _open_by(PERSON)
    _old_title(w, discussion_id)
    update = DiscussionUpdate(title=OLD_TITLE + "y", goal="A new question")
    with pytest.raises(TitleRefusal):
        w.discussions.edit(PERSON, BOARD_ID, discussion_id=discussion_id, payload=update)
    assert w.state.discussions[discussion_id].goal == "Initial question"


def test_a_new_short_title_replaces_an_old_one() -> None:
    w, discussion_id = _open_by(PERSON)
    _old_title(w, discussion_id)
    update = DiscussionUpdate(title="Session settings", goal="Initial question")
    edited = w.discussions.edit(PERSON, BOARD_ID, discussion_id=discussion_id, payload=update)
    assert edited["title"] == "Session settings"


def test_key_cannot_edit_or_delete_after_another_actor_replies() -> None:
    w, thread_id = _open_by(KEY_A)
    w.discussions.add_message(
        KEY_B,
        BOARD_ID,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(content="Replying now", human_content="Replying now"),
    )
    with pytest.raises(Forbidden) as edit_refused:
        w.discussions.edit(
            KEY_A, BOARD_ID, discussion_id=thread_id, payload=DiscussionUpdate(title="Sneaky edit")
        )
    assert edit_refused.value.code == DISCUSSION_HAS_ACTIVITY
    with pytest.raises(Forbidden) as delete_refused:
        w.discussions.delete(KEY_A, BOARD_ID, discussion_id=thread_id)
    assert delete_refused.value.code == DISCUSSION_HAS_ACTIVITY
    # A signed-in person may still edit and delete it.
    edited = w.discussions.edit(
        PERSON, BOARD_ID, discussion_id=thread_id, payload=DiscussionUpdate(title="Cleaned up")
    )
    assert edited["title"] == "Cleaned up"
    assert w.discussions.delete(PERSON, BOARD_ID, discussion_id=thread_id)["deleted"] is True


def test_non_opener_key_cannot_edit_or_delete_thread() -> None:
    w, thread_id = _open_by(KEY_A)
    with pytest.raises(Forbidden) as refused:
        w.discussions.delete(KEY_B, BOARD_ID, discussion_id=thread_id)
    assert refused.value.code == "not_opener"


def test_decided_thread_cannot_be_edited_or_deleted_even_by_person() -> None:
    w, thread_id = _open_by(PERSON)
    w.state.discussions[thread_id] = w.state.discussions[thread_id].__replace__(status="approved")
    with pytest.raises(Conflict):
        w.discussions.edit(
            PERSON,
            BOARD_ID,
            discussion_id=thread_id,
            payload=DiscussionUpdate(title="After approval"),
        )
    with pytest.raises(Conflict):
        w.discussions.delete(PERSON, BOARD_ID, discussion_id=thread_id)


def test_deleting_parent_thread_atomically_soft_deletes_live_private_children() -> None:
    w, parent_id = _open_by(PERSON)
    child = w.discussions.create_private(
        PERSON,
        BOARD_ID,
        parent_id,
        PrivateDiscussionCreate(
            title="Private follow-up",
            question="Details?",
            participants=[PrivateParticipantIn(kind="key", id="key-a")],
        ),
    )
    child_id = str(child["id"])
    w.discussions.delete(PERSON, BOARD_ID, discussion_id=parent_id)
    with pytest.raises(NotFound):
        w.discussions.get(BOARD_ID, discussion_id=parent_id, reader=PERSON)
    with pytest.raises(NotFound):
        w.discussions.get(BOARD_ID, discussion_id=child_id, reader=PERSON)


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


def test_edit_and_delete_individual_discussion_messages_enforce_author_or_person() -> None:
    w, thread_id = _open_by(KEY_A)
    after_reply = w.discussions.add_message(
        KEY_B,
        BOARD_ID,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(content="Draft reply", human_content="Draft reply"),
    )
    reply_id = str(_messages(after_reply)[-1]["id"])
    with pytest.raises(Forbidden):
        w.discussions.edit_message(
            KEY_A,
            BOARD_ID,
            discussion_id=thread_id,
            message_id=reply_id,
            payload=DiscussionMessageUpdate(content="Hijack", human_content="Hijack"),
        )
    updated = w.discussions.edit_message(
        KEY_B,
        BOARD_ID,
        discussion_id=thread_id,
        message_id=reply_id,
        payload=DiscussionMessageUpdate(content="Corrected reply", human_content="Corrected reply"),
    )
    assert _messages(updated)[-1]["content"] == "Corrected reply"
    after_delete = w.discussions.delete_message(
        PERSON, BOARD_ID, discussion_id=thread_id, message_id=reply_id
    )
    assert all(m["id"] != reply_id for m in _messages(after_delete))
