"""A discussion's detail answers the fields its response models declare, never a role text."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeIs

import pytest

from app.core.context import ActorContext
from app.schemas.discussions import DiscussionOut, DiscussionParticipantOut
from tests.unit.fakes.board import BOARD_ID
from tests.unit.test_discussion_services import THREAD, world

SCOPES = frozenset({"discussions:read", "discussions:write", "boards:read"})
MEMBER = ActorContext(actor_id="user-1", actor_type="user", actor_name="Ada", scopes=SCOPES)
KEY = ActorContext(
    actor_id="key-1",
    actor_type="agent",
    actor_name="Key",
    credential_id="cred-1",
    scopes=SCOPES,
)
DECLARED = set(DiscussionParticipantOut.model_fields)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _participants(entry: Mapping[str, object]) -> list[Mapping[str, object]]:
    raw = entry["participants"]
    assert _is_list(raw)
    rows: list[Mapping[str, object]] = []
    for item in raw:
        assert _is_mapping(item)
        rows.append(item)
    return rows


@pytest.mark.parametrize("reader", [MEMBER, KEY], ids=["member", "key"])
def test_a_thread_detail_never_carries_a_participants_role_text(reader: ActorContext) -> None:
    w = world("alpha", "beta")
    detail = w.discussions.get(BOARD_ID, discussion_id=THREAD, reader=reader)
    participants = _participants(detail)
    assert len(participants) == 2
    for participant in participants:
        assert "system_prompt" not in participant
        assert set(participant) == DECLARED
    # The stored snapshot keeps the role text; only the answer leaves it out.
    assert all(row.system_prompt for row in w.state.participants)


def test_a_participant_model_drops_an_undeclared_field() -> None:
    participant = DiscussionParticipantOut.model_validate(
        {
            "id": "p-1",
            "participant_id": "alpha",
            "participant_type": "agent",
            "display_name": "Alpha",
            "role_source": "override",
            "system_prompt": "A private override.",
            "system_prompt_sha256": "0" * 64,
            "snapshot_at": "2026-12-15T10:00:00Z",
        }
    )
    assert "system_prompt" not in participant.model_dump()


def test_a_thread_model_answers_only_what_it_declares() -> None:
    detail = world("alpha").discussions.get(BOARD_ID, discussion_id=THREAD, reader=MEMBER)
    answered = DiscussionOut.model_validate({**detail, "undeclared": "kept out"}).model_dump()
    assert "undeclared" not in answered
    assert set(answered) == set(DiscussionOut.model_fields)
    participants = _participants(answered)
    assert participants
    for participant in participants:
        assert set(participant) == DECLARED
