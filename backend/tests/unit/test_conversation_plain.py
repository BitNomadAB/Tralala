"""Unit tests for ``conversation_plain`` and dual-text enforcement across services."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import ValidationFailure
from app.schemas.discussions import (
    DiscussionCreate,
    DiscussionMessageCreate,
    DiscussionUpdate,
    PrivateDiscussionCreate,
    PrivateParticipantIn,
)
from app.schemas.subresources import CommentCreate
from app.services.conversation_plain import (
    FOR_YOU_INVALID,
    FOR_YOU_MAX_CHARS,
    FOR_YOU_REQUIRED,
    check_for_you,
    require_for_you,
)
from tests.unit.fakes.board import BOARD_ID
from tests.unit.fakes.registry import actor_row
from tests.unit.test_discussion_services import world as discussion_world
from tests.unit.test_loop_notes import LOOP, note_world
from tests.unit.test_subresource_services import world as subresource_world

KEY_SCOPES = frozenset(
    {
        "boards:read",
        "cards:read",
        "cards:write",
        "comments:write",
        "discussions:read",
        "discussions:write",
        "loops:read",
        "loops:write",
    }
)
AI_KEY = ActorContext(
    actor_id="key-1",
    actor_type="agent",
    actor_name="Key One",
    credential_id="cred-1",
    scopes=KEY_SCOPES,
)
HUMAN = ActorContext(
    actor_id="person",
    actor_type="user",
    actor_name="Grace",
    scopes=KEY_SCOPES,
)


def test_accepts_clean_human_prose_and_known_names() -> None:
    text = "The login form now shows clear dates for AcmePortal and stays easy to scan."
    assert check_for_you(text, known=["AcmePortal"]) == []
    assert require_for_you(f"  {text}  ", known=["AcmePortal"]) == text


def test_refuses_missing_or_blank_for_you() -> None:
    for value in (None, "", "   "):
        with pytest.raises(ValidationFailure) as refused:
            require_for_you(value)
        assert refused.value.code == FOR_YOU_REQUIRED
        assert refused.value.details == {"field": "for_you", "rule": "required"}


def test_refuses_code_paths_uuids_and_raw_symbols_with_exact_rules() -> None:
    cases = [
        ("See ```python\nprint(1)\n``` for details.", "code_fence"),
        ("Updated `handle_request` to retry once.", "code_span"),
        ("Changed backend/app/main.py to register the route.", "file_path"),
        ("Check DiscussionView.tsx for the toggle.", "file_path"),
        ("Linked 11111111-1111-4111-8111-111111111111 directly.", "id"),
        ("Call snake_case_helper before saving.", "code_symbol"),
        ("The camelCaseHelper updates the cache.", "code_symbol"),
    ]
    for text, expected_rule in cases:
        problems = check_for_you(text)
        assert any(problem["rule"] == expected_rule for problem in problems), (
            f"Expected rule {expected_rule} for {text!r}, got {problems!r}"
        )
        with pytest.raises(ValidationFailure) as refused:
            require_for_you(text)
        assert refused.value.code == FOR_YOU_INVALID
        assert refused.value.details is not None
        assert refused.value.details["field"] == "for_you"


def test_refuses_text_exceeding_max_length() -> None:
    long_text = "a " * (FOR_YOU_MAX_CHARS // 2 + 10)
    with pytest.raises(ValidationFailure) as refused:
        require_for_you(long_text)
    assert refused.value.code == FOR_YOU_INVALID
    assert "max_length" in str(refused.value.details)


def test_discussion_service_enforces_for_you_for_keys_and_allows_single_text_for_humans() -> None:
    w = discussion_world()
    w.registry.actors["key-1"] = actor_row("key-1", type_="agent", name="Key One")
    w.registry.actors["person"] = actor_row("person", type_="user", name="Grace")

    with pytest.raises(ValidationFailure) as missing:
        w.discussions.create(
            AI_KEY, BOARD_ID, DiscussionCreate(title="API split", goal="Split api/v1/routes.py")
        )
    assert missing.value.code == FOR_YOU_REQUIRED

    with pytest.raises(ValidationFailure) as invalid:
        w.discussions.create(
            AI_KEY,
            BOARD_ID,
            DiscussionCreate(
                title="API split",
                goal="Split backend/app/api/v1/routes.py",
                human_goal="Split backend/app/api/v1/routes.py into modules.",
            ),
        )
    assert invalid.value.code == FOR_YOU_INVALID

    created = w.discussions.create(
        AI_KEY,
        BOARD_ID,
        DiscussionCreate(
            title="API split",
            goal="Split backend/app/api/v1/routes.py into smaller handlers.",
            human_goal="We want to break a large endpoint file into smaller, clearer pieces.",
        ),
    )
    assert created["human_goal"] == (
        "We want to break a large endpoint file into smaller, clearer pieces."
    )
    thread_id = str(created["id"])

    # Human reply needs only plain content; human editing goal clears stale AI human_goal.
    replied = w.discussions.add_message(
        HUMAN,
        BOARD_ID,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(content="Sounds good to me."),
    )
    assert replied["human_goal"] is not None
    edited = w.discussions.edit(
        HUMAN,
        BOARD_ID,
        discussion_id=thread_id,
        payload=DiscussionUpdate(goal="Let us keep it simple."),
    )
    assert edited["goal"] == "Let us keep it simple."
    assert edited["human_goal"] is None

    # Standalone private thread by AI key requires valid human_goal.
    with pytest.raises(ValidationFailure) as missing_private:
        w.discussions.create_private(
            AI_KEY,
            BOARD_ID,
            None,
            PrivateDiscussionCreate(
                title="Sync",
                question="Check schema.py",
                participants=[PrivateParticipantIn(kind="person", id="person")],
            ),
        )
    assert missing_private.value.code == FOR_YOU_REQUIRED
    private = w.discussions.create_private(
        AI_KEY,
        BOARD_ID,
        None,
        PrivateDiscussionCreate(
            title="Sync",
            question="Check backend/app/schemas/discussions.py",
            human_goal="Quick check on the shared discussion fields.",
            participants=[PrivateParticipantIn(kind="person", id="person")],
        ),
    )
    assert private["human_goal"] == "Quick check on the shared discussion fields."


def test_comment_and_loop_note_services_enforce_for_you_for_keys_only() -> None:
    sw = subresource_world()
    sw.registry.actors["key-1"] = actor_row("key-1", type_="agent", name="Key One")
    with pytest.raises(ValidationFailure) as missing_comment:
        sw.comments.create(
            AI_KEY, BOARD_ID, card_id="c1", payload=CommentCreate(content="Updated app/main.py")
        )
    assert missing_comment.value.code == FOR_YOU_REQUIRED
    with pytest.raises(ValidationFailure) as bad_comment:
        sw.comments.create(
            AI_KEY,
            BOARD_ID,
            card_id="c1",
            payload=CommentCreate(
                content="Updated app/main.py", human_content="Fixed `app/main.py`."
            ),
        )
    assert bad_comment.value.code == FOR_YOU_INVALID
    saved = sw.comments.create(
        AI_KEY,
        BOARD_ID,
        card_id="c1",
        payload=CommentCreate(
            content="Updated app/main.py and tests.",
            human_content="Updated the startup setup and added tests.",
        ),
    )
    assert saved["human_content"] == "Updated the startup setup and added tests."
    # Human editing the AI comment clears stale human_content so the human edit shows.
    human_edit = sw.comments.update(
        HUMAN,
        BOARD_ID,
        comment_id=saved["id"],
        payload=CommentCreate(content="Human clarification."),
    )
    assert human_edit["content"] == "Human clarification."
    assert human_edit["human_content"] is None

    nw = note_world()
    with pytest.raises(ValidationFailure) as missing_note:
        nw.loop_notes.add(AI_KEY, BOARD_ID, loop_id=LOOP, content="Baseline: commit abc123")
    assert missing_note.value.code == FOR_YOU_REQUIRED
    note, _ = nw.loop_notes.add(
        AI_KEY,
        BOARD_ID,
        loop_id=LOOP,
        content="Baseline: commit abc123 on feat/example",
        human_content="Recorded the starting point before changes begin.",
    )
    assert note["human_content"] == "Recorded the starting point before changes begin."
    # Human note requires only content and keeps human_content as None.
    human_note, _ = nw.loop_notes.add(HUMAN, BOARD_ID, loop_id=LOOP, content="Release looks ready.")
    assert human_note["human_content"] is None


def test_all_eight_ai_writing_tools_require_for_ai_before_for_you(settings: Settings) -> None:
    from app.api.llms_documents import tools_md, workflow_md
    from app.api.mcp import INSTRUCTIONS
    from app.services.agent_tools import CONVERSATION_PLAIN_RULE, tool_catalog

    catalogue = tool_catalog()
    write_tools = (
        "open_discussion",
        "ask_globally",
        "ask_agents",
        "open_private_thread",
        "reply_discussion",
        "comment_ticket",
        "complete_ticket",
        "write_note",
    )
    for name in write_tools:
        tool = catalogue[name]
        props = list(tool.input_schema["properties"].keys())
        required = list(tool.input_schema["required"])
        assert "for_ai" in props and "for_you" in props, name
        assert props.index("for_ai") < props.index("for_you"), name
        assert "for_ai" in required and "for_you" in required, name
        assert required.index("for_ai") < required.index("for_you"), name

    edit_props = list(catalogue["edit_discussion"].input_schema["properties"].keys())
    assert edit_props.index("for_ai") < edit_props.index("for_you")
    assert CONVERSATION_PLAIN_RULE in INSTRUCTIONS
    assert CONVERSATION_PLAIN_RULE in tools_md(settings)
    assert "`for_ai` -> `for_you`" in workflow_md(settings)
