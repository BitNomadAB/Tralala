"""Private threads beside the roles' answers, on the fakes: a key or a person that takes part in a
private thread is no role agent, so its messages never count as a role's answer and its words are
known names for a role's sign; a round in a private thread asks only the local agents, keeps the
entry of one that could not answer as it does elsewhere, and a failed run never reaches a key that
may not read the thread."""

from __future__ import annotations

from app.core.config import Settings
from app.db.generated.board import DiscussionRunsRow
from app.schemas.discussions import DiscussionMessageCreate, PrivateDiscussionCreate
from app.services.discussion_names import role_message
from app.services.discussion_notices import Notices
from app.services.discussions import DiscussionEntry
from tests.unit.test_discussion_services import answer
from tests.unit.test_global_roles import GLOBAL, NOW, OPENER
from tests.unit.test_private_thread_access import ADA, CODEX, SHOP_KEY
from tests.unit.test_private_threads import LEAD, Private, items, private_world

COORDINATOR = "agent-coord"


def private_with_agents(w: Private) -> str:
    """A private thread with Lead and the Coordinator (local agents), Codex (a key) and Ada."""
    payload = PrivateDiscussionCreate.model_validate(
        {
            "title": "Refund call",
            "question": "Who changes the refund call?",
            "human_goal": "Who changes the refund call?",
            "participants": [
                {"kind": "agent", "id": LEAD},
                {"kind": "agent", "id": COORDINATOR},
                {"kind": "key", "id": CODEX.actor_id},
                {"kind": "person", "id": ADA.actor_id},
            ],
        }
    )
    created: DiscussionEntry = w.discussions.create_private(OPENER, GLOBAL, w.question, payload)
    return str(created["id"])


def test_a_key_that_takes_part_writes_no_role_answer_and_its_words_are_known_names(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = private_with_agents(w)
    w.discussions.add_message(
        CODEX,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(
            content="Shop owns loopQuestions.",
            human_content="Shop owns the question list.",
        ),
    )
    with w.boards.reader(GLOBAL) as repos:
        roles = {row.participant_id for row in repos.participants.for_thread(thread_id)}
        written = repos.messages.for_thread(thread_id)
        # The key's message is an agent-typed message by a participant, but not by a local agent.
        assert repos.messages.agent_answers(thread_id) == 0
    assert roles == {LEAD, COORDINATOR}
    by_codex = next(m for m in written if m.author_actor_id == CODEX.actor_id)
    assert by_codex.author_type == "agent"
    assert not role_message(by_codex, roles)


def test_a_round_in_a_private_thread_asks_its_agents_and_keeps_an_entry_for_one_that_failed(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = private_with_agents(w)
    w.discussions.add_message(
        CODEX,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(
            content="Shop owns loopQuestions.",
            human_content="Shop owns the question list.",
        ),
    )
    # Lead answers with a symbol only the key named; the Coordinator cannot be reached.
    w.scripted.scripts = {
        LEAD: [answer("Shop renames it.", recommendation="Shop renames loopQuestions.")]
    }

    w.runs.start(OPENER, GLOBAL, discussion_id=thread_id, rounds=1, background=False)

    assert w.scripted.calls == [LEAD, COORDINATOR]
    detail = w.discussions.get(GLOBAL, discussion_id=thread_id, reader=ADA)
    rows = [(m["author_name"], m["status"], m["content"]) for m in items(detail.get("messages"))]
    assert rows[-2:] == [
        ("Lead", "posted", "Shop renames it."),
        (
            "Coordinator",
            "failed",
            "Coordinator could not answer: its provider could not be reached.",
        ),
    ]
    lead = items(detail.get("messages"))[-2]["answer"]
    assert isinstance(lead, dict)
    assert lead["recommendation"] == "Shop renames loopQuestions."  # the key's words are known
    with w.boards.reader(GLOBAL) as repos:
        assert repos.messages.agent_answers(thread_id) == 1
    assert [p["participant"] for p in items(detail.get("positions"))] == ["Lead"]
    # The entry is activity like any message: the thread stays open and readable.
    assert (detail["state"], detail["closed_by_silence"]) == ("open", False)
    kinds = [m["kind"] for m in items(detail["members"])]
    assert kinds == ["key", "agent", "agent", "key", "person"]


def test_a_failed_run_in_a_private_thread_is_no_notice_for_a_key_that_may_not_read_it(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = private_with_agents(w)
    state = w.global_state()
    for key, starter in (("run-shop", SHOP_KEY), ("run-codex", CODEX)):
        state.runs[key] = DiscussionRunsRow(
            id=key,
            discussion_id=thread_id,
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
            started_by_actor_id=starter.actor_id,
            started_by_type="agent",
            started_by_name=starter.actor_name,
            created_at=NOW,
            started_at=NOW,
            finished_at=NOW,
        )

    def named(found: Notices | None) -> list[tuple[str, str]]:
        threads = [] if found is None else found["threads"]
        return [(t["discussion_id"], t["reason"]) for t in threads]

    assert all(thread != thread_id for thread, _ in named(w.discussions.global_notices(SHOP_KEY)))
    # Its own failed run comes first for a key that takes part.
    assert (thread_id, "run_failed") in named(w.discussions.global_notices(CODEX))
