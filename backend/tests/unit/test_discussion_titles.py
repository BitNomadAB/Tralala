"""A thread's title is text for people: the pure rule (at most 80 characters, one line, no code
fence, code span, file path, file name or id, while a product name that looks like code passes),
its refusal ``422 title_invalid``, the title the server names a thread on a Ticket by, and every
writer the service holds to it on the in-memory fakes: a thread on the board, on a Ticket, a
private thread and an edit. The opener's kind on a thread is read as person or key."""

from __future__ import annotations

import pytest

from app.core.context import ActorContext
from app.schemas.discussions import DiscussionCreate, DiscussionUpdate, PrivateDiscussionCreate
from app.services.discussion_privacy import opener_kind
from app.services.discussion_titles import (
    TITLE_INVALID,
    TITLE_MAX_CHARS,
    TITLE_RULE,
    TitleRefusal,
    checked_title,
    ticket_title,
    title_problems,
)
from tests.unit.fakes.board import BOARD_ID, discussion_row
from tests.unit.test_discussion_services import ADA, CARD, THREAD, participant, world

KEY = ActorContext(
    actor_id="key-codex",
    actor_type="agent",
    actor_name="Codex",
    scopes=frozenset({"discussions:read", "discussions:write"}),
    credential_id="cred-codex",
)
UUID = "31854fda-0c9e-4c4f-9a57-0d1f2b3c4d5e"


def rules(title: str, *, on_ticket: bool = False) -> list[str]:
    return [problem.rule for problem in title_problems(title, on_ticket=on_ticket)]


# --- the rule -------------------------------------------------------------------------------------


def test_a_few_plain_words_keep_the_rule_and_product_names_are_no_code() -> None:
    assert rules("Which licence do we ship?") == []
    # The code-symbol check is not a title's: product names look like code symbols.
    assert rules("Move the JavaScript builds to GitHub") == []
    assert rules("Retire the old_site page") == []
    assert rules("x" * TITLE_MAX_CHARS) == []


@pytest.mark.parametrize(
    ("title", "rule"),
    [
        ("x" * (TITLE_MAX_CHARS + 1), "chars"),
        ("Two\nlines", "line_break"),
        ("Two\r\nlines", "line_break"),
        ("Fix ```the fence", "code_fence"),
        ("Rename `loop_id` here", "code_span"),
        ("Change app/services/runs.py", "file_path"),
        ("Change Banner.tsx", "file_path"),
        (f"About {UUID}", "id"),
    ],
)
def test_each_breach_is_named_by_its_rule(title: str, rule: str) -> None:
    assert rules(title) == [rule]


def test_a_finding_id_is_no_breach_in_a_title() -> None:
    assert rules("Answer F-1 before Friday") == []


def test_on_a_ticket_only_the_length_counts() -> None:
    assert rules("See app/main.py and `x`", on_ticket=True) == []
    assert rules("Two\nlines", on_ticket=True) == []
    assert rules("x" * (TITLE_MAX_CHARS + 1), on_ticket=True) == ["chars"]


def test_the_refusal_names_the_field_every_rule_and_their_count() -> None:
    title = "Change app/services/runs.py\n" + "x" * TITLE_MAX_CHARS
    with pytest.raises(TitleRefusal) as refused:
        checked_title(title, on_ticket=False)
    error = refused.value
    assert (error.status_code, error.code) == (422, TITLE_INVALID)
    assert error.details == {
        "field": "title",
        "errors": [
            f"title: {len(title)} characters, at most {TITLE_MAX_CHARS}.",
            "title: holds a line break; a title is one line.",
            "title: looks like a file path (app/services/runs.py).",
        ],
        "error_count": 3,
        "fields": [
            {"field": "title", "rule": "chars"},
            {"field": "title", "rule": "line_break"},
            {"field": "title", "rule": "file_path"},
        ],
    }
    assert error.message.startswith("The title must be a few plain words for people: ")


def test_a_checked_title_loses_its_outer_whitespace() -> None:
    assert checked_title("  Pick a licence  ", on_ticket=False) == "Pick a licence"


def test_the_title_named_after_a_ticket_stays_within_the_limit() -> None:
    assert ticket_title("Session expiry") == "Session expiry — discussion"
    long = ticket_title("A very long Ticket title " * 8)
    assert len(long) == TITLE_MAX_CHARS
    assert long.endswith("… — discussion")


def test_the_worker_texts_say_the_rule_and_the_refusal() -> None:
    assert f"at most {TITLE_MAX_CHARS} characters" in TITLE_RULE
    assert "one line" in TITLE_RULE
    assert TITLE_INVALID in TITLE_RULE


# --- every writer ---------------------------------------------------------------------------------


def on_the_board(title: str) -> DiscussionCreate:
    return DiscussionCreate.model_validate({"title": title, "goal": "Which?"})


def test_a_thread_on_the_board_with_a_title_that_is_no_title_is_refused() -> None:
    w = world()
    before = dict(w.state.discussions)
    with pytest.raises(TitleRefusal):
        w.discussions.create(ADA, BOARD_ID, on_the_board("Change app/services/runs.py"))
    with pytest.raises(TitleRefusal):
        w.discussions.create(ADA, BOARD_ID, on_the_board("x" * (TITLE_MAX_CHARS + 1)))
    assert w.state.discussions == before


def test_a_thread_on_a_ticket_keeps_its_question_as_title_within_the_limit() -> None:
    w = world()
    given = DiscussionCreate(card_id=CARD, title="Should `x` read app/main.py?", goal="x")
    assert w.discussions.create(ADA, BOARD_ID, given)["title"] == "Should `x` read app/main.py?"
    with pytest.raises(TitleRefusal):
        w.discussions.create(
            ADA, BOARD_ID, DiscussionCreate(card_id=CARD, title="x" * 81, goal="x")
        )
    w.state.cards[CARD] = w.state.cards[CARD].__replace__(title="Long Ticket title " * 12)
    named = w.discussions.create(ADA, BOARD_ID, DiscussionCreate(card_id=CARD, goal="x"))
    assert len(str(named["title"])) <= TITLE_MAX_CHARS
    assert str(named["title"]).endswith("… — discussion")


def test_a_private_thread_is_held_to_the_rule_before_anything_is_written() -> None:
    w = world()
    before = dict(w.state.discussions)
    payload = PrivateDiscussionCreate.model_validate(
        {
            "title": f"About {UUID}",
            "question": "Which?",
            "participants": [{"kind": "person", "id": "user-bo"}],
        }
    )
    with pytest.raises(TitleRefusal) as refused:
        w.discussions.create_private(ADA, BOARD_ID, None, payload)
    assert [problem.rule for problem in refused.value.problems] == ["id"]
    assert w.state.discussions == before


def test_an_edit_holds_a_new_title_to_the_rule_on_the_board_and_its_length_on_a_ticket() -> None:
    w = world()
    created = w.discussions.create(ADA, BOARD_ID, on_the_board("Pick a licence"))
    board_thread = str(created["id"])
    with pytest.raises(TitleRefusal):
        w.discussions.edit(
            ADA, BOARD_ID, discussion_id=board_thread, payload=DiscussionUpdate(title="Two `x`")
        )
    assert w.state.discussions[board_thread].title == "Pick a licence"
    edited = w.discussions.edit(
        ADA, BOARD_ID, discussion_id=board_thread, payload=DiscussionUpdate(title="New name")
    )
    assert edited["title"] == "New name"
    on_ticket = w.discussions.edit(
        ADA, BOARD_ID, discussion_id=THREAD, payload=DiscussionUpdate(title="Read `x`")
    )
    assert on_ticket["title"] == "Read `x`"
    with pytest.raises(TitleRefusal):
        w.discussions.edit(
            ADA, BOARD_ID, discussion_id=THREAD, payload=DiscussionUpdate(title="x" * 81)
        )


# --- who opened it --------------------------------------------------------------------------------


def test_a_thread_says_whether_a_person_or_a_key_opened_it() -> None:
    w = world()
    by_person = w.discussions.create(ADA, BOARD_ID, on_the_board("Pick a licence"))
    assert by_person["created_by_type"] == "person"
    by_key = w.discussions.create(
        KEY,
        BOARD_ID,
        DiscussionCreate.model_validate(
            {"title": "Pick a host", "goal": "Which?", "human_goal": "Which host do we use?"}
        ),
    )
    assert by_key["created_by_type"] == "key"
    # The column keeps the actor type; the kind is read from it.
    assert w.state.discussions[str(by_key["id"])].created_by_type == "agent"


@pytest.mark.parametrize(("stored", "kind"), [("user", "person"), ("agent", "key")])
def test_the_openers_kind_is_read_from_the_actor_type(stored: str, kind: str) -> None:
    row = discussion_row("t").__replace__(created_by_type=stored)
    assert opener_kind(row) == kind


@pytest.mark.parametrize("member_kind", ["agent", "key", "person"])
def test_a_private_threads_opener_is_named_by_its_own_member_row(member_kind: str) -> None:
    row = discussion_row("t").__replace__(
        created_by_actor_id="opener", created_by_type="agent", visibility="private"
    )
    others = participant("someone-else").__replace__(participant_type="person")
    own = participant("opener").__replace__(participant_type=member_kind)
    assert opener_kind(row, [others, own]) == member_kind
    # Without its own row the actor type decides.
    assert opener_kind(row, [others]) == "key"
