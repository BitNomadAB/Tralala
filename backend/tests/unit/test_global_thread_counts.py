"""What a global thread's row in the list says after the organisation's roles answered and after a
key replied, on the fakes: the messages, the answers (anything but the opener's, without the entry
a role that could not answer leaves), who wrote the newest answer, and whether it is new for a
person who has not read it. A role's failed entry is a message and news, never an answer."""

from __future__ import annotations

from collections.abc import Mapping

from app.core.config import Settings
from app.core.context import ActorContext
from app.schemas.discussions import DiscussionMessageCreate
from app.services.discussion_reading import DiscussionFilters
from app.services.discussions import DiscussionEntry
from tests.unit.test_discussion_services import answer
from tests.unit.test_global_roles import GLOBAL, OPENER, World, ask, without_a_round, world

ADA = ActorContext(
    actor_id="user-ada",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"discussions:read", "discussions:write"}),
    role="member",
)
CODEX = ActorContext(
    actor_id="key-codex",
    actor_type="agent",
    actor_name="Codex",
    scopes=frozenset({"discussions:read", "discussions:write"}),
    credential_id="cred-codex",
)


def row(w: World, thread_id: str, reader: ActorContext = ADA) -> DiscussionEntry:
    (found,) = [
        entry
        for entry in w.discussions.list(
            GLOBAL, DiscussionFilters(scope="board"), limit=50, reader=reader
        )
        if entry["id"] == thread_id
    ]
    return found


def counts(entry: Mapping[str, object]) -> tuple[object, ...]:
    return (
        entry["message_count"],
        entry["reply_count"],
        entry["last_reply_by"],
        entry["unread"],
        entry["run_state"],
    )


def asked_and_answered(settings: Settings, *, coordinator: bool) -> tuple[World, str]:
    """A global question the roles answered in one round: the Architect always, the Coordinator
    only when ``coordinator`` (else its provider cannot be reached and it leaves an entry)."""
    w = world(settings)
    without_a_round(w)
    thread_id = str(ask(w)["id"])
    scripts = {"agent-arch": [answer("Both call shop-api.", "yes", guidance="Ask the shop team.")]}
    if coordinator:
        scripts["agent-coord"] = [answer("Billing owns it.", "yes", guidance="Ask billing.")]
    w.agents.scripts = scripts
    w.runs.start(OPENER, GLOBAL, discussion_id=thread_id, rounds=1, background=False)
    return w, thread_id


def test_before_any_answer_the_row_has_the_question_only(settings: Settings) -> None:
    w = world(settings)
    without_a_round(w)
    thread_id = str(ask(w)["id"])

    assert counts(row(w, thread_id)) == (1, 0, None, True, "idle")


def test_after_the_roles_answered_the_row_counts_their_answers_and_is_new(
    settings: Settings,
) -> None:
    w, thread_id = asked_and_answered(settings, coordinator=True)

    assert counts(row(w, thread_id)) == (
        3,
        2,
        {"name": "Coordinator", "type": "agent"},
        True,
        "idle",
    )


def test_a_role_that_could_not_answer_is_a_message_and_news_but_no_answer(
    settings: Settings,
) -> None:
    w, thread_id = asked_and_answered(settings, coordinator=False)

    # The question, the Architect's answer and the Coordinator's entry; one answer.
    assert counts(row(w, thread_id)) == (3, 1, {"name": "Architect", "type": "agent"}, True, "idle")
    detail = w.discussions.get(GLOBAL, discussion_id=thread_id, reader=ADA)
    assert (detail["reply_count"], detail["last_reply_by"]) == (
        1,
        {"name": "Architect", "type": "agent"},
    )


def test_a_key_s_reply_counts_as_an_answer_and_is_new_for_a_person(settings: Settings) -> None:
    w, thread_id = asked_and_answered(settings, coordinator=True)
    w.discussions.mark_read(ADA, GLOBAL, discussion_id=thread_id)
    assert row(w, thread_id)["unread"] is False

    w.discussions.add_message(
        CODEX,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(
            content="Shop owns the refund call.",
            human_content="Shop owns the refund call.",
        ),
    )

    assert counts(row(w, thread_id)) == (4, 3, {"name": "Codex", "type": "agent"}, True, "idle")
