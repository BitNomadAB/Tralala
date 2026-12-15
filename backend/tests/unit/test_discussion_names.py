"""Names a discussion answer's sign may use although they look like a code symbol: the plain-text
rule with known names, the names one answer knows (the thread's words and the installation's
boards, repositories and agents), and an answer judged with them. Pure functions."""

from __future__ import annotations

import json

import pytest

from app.db.generated.board import DiscussionMessagesRow
from app.services.discussion_answers import AnswerShapeError, answer_rules, parse_answer
from app.services.discussion_names import (
    InstallationNames,
    installation_names,
    known_names,
    role_message,
)
from app.services.plain_text import code_symbol, known_words, plain_rules
from tests.unit.fakes.board import discussion_row
from tests.unit.fakes.registry import agent_row, board_row, repository_row

NOW = "2026-12-04T10:00:00Z"
NOBODY = InstallationNames()


# The thread's role agents: its participants.
ROLES = frozenset({"alpha", "beta"})


def message(author: str, content: str, author_type: str = "agent") -> DiscussionMessagesRow:
    return DiscussionMessagesRow(
        id=f"m-{author}",
        discussion_id="t",
        parent_message_id=None,
        author_actor_id=author,
        author_type=author_type,
        author_name=author.title(),
        author_role=None,
        content=content,
        status="posted",
        model=None,
        created_at=NOW,
        deleted_at=None,
        round_number=1,
        content_sha256=None,
        answer_json="{}",
        after_closed=0,
        ref_card_id=None,
        human_content=None,
        edited_at=None,
    )


def asked(
    question: str, *messages: DiscussionMessagesRow, names: InstallationNames = NOBODY
) -> frozenset[str]:
    """The names a sign knows in a thread that asks ``question``, whose role agents are
    ``ROLES``."""
    thread = discussion_row("t").__replace__(title="Projects", goal=question)
    return known_names(thread, list(messages), ROLES, names)


def answered(recommendation: str, known: frozenset[str]) -> str:
    payload = {"position": "yes", "recommendation": recommendation, "confidence": "high"}
    answer, _ = parse_answer(json.dumps(payload), answer_rules(known))
    return answer["recommendation"]


# --- the plain-text rule with known names --------------------------------------------------------


def test_a_known_name_is_not_a_code_symbol_whatever_its_letter_case() -> None:
    assert code_symbol("Ask BitNomad first.") == "BitNomad"
    assert code_symbol("Ask BitNomad first.", ["bitnomad"]) is None
    assert code_symbol("Ask BITNOMAD first.", ["BitNomad"]) is None
    assert plain_rules("Ask BitNomad first.", ["BITNOMAD"]) == []


def test_the_possessive_and_the_edges_are_stripped_before_the_name_is_compared() -> None:
    assert code_symbol("BitNomad's boards, GitHub.", ["BitNomad", "GitHub"]) is None
    assert code_symbol("(BitNomad)", ["BitNomad"]) is None


def test_a_name_of_several_words_contributes_each_word() -> None:
    assert known_words(["MatchMap and Counterfeiter"]) == {"matchmap", "and", "counterfeiter"}
    assert code_symbol("Use MatchMap here.", ["MatchMap and Counterfeiter"]) is None


def test_a_symbol_nobody_named_still_fails() -> None:
    known = ["BitNomad", "GitHub"]
    assert code_symbol("Read loopQuestions first.", known) == "loopQuestions"
    assert code_symbol("Set snake_case names.", known) == "snake_case"
    assert plain_rules("Read loopQuestions first.", known) == [
        ("code_symbol", "looks like a code symbol (loopQuestions)")
    ]


def test_a_named_symbol_passes_but_an_operator_never_does() -> None:
    assert code_symbol("Keep snake_case.", ["snake_case"]) is None
    assert code_symbol("Ask BitNomad then call run() once.", ["BitNomad"]) == "run()"
    assert code_symbol("Call BitNomad() now.", ["BitNomad"]) == "BitNomad()"
    assert code_symbol("Go BitNomad->GitHub.", ["BitNomad", "GitHub"]) == "BitNomad->GitHub"


def test_every_other_plain_text_rule_holds_for_a_known_name() -> None:
    rules = plain_rules("Open `BitNomad` in BitNomad.tsx.", ["BitNomad"])
    assert [rule for rule, _ in rules] == ["code_span", "file_path"]


# --- the names one answer knows ------------------------------------------------------------------


def test_the_thread_s_title_question_and_what_people_and_keys_wrote_are_known() -> None:
    known = asked(
        "Which BitNomad projects are active?",
        message("person", "And the GitHub ones?", author_type="user"),
        # A key writes as an agent too, under its own actor id.
        message("key-codex", "MatchMap is one.", author_type="agent"),
    )
    assert {"bitnomad", "github", "matchmap", "projects"} <= known


def test_a_role_agent_s_message_contributes_nothing() -> None:
    known = asked(
        "Which projects are active?",
        message("beta", "Its reasoning names loopQuestions and BitNomad."),
        message("alpha", "I named myOwnSymbol before."),
    )
    assert {"loopquestions", "bitnomad", "myownsymbol"}.isdisjoint(known)
    assert role_message(message("beta", "x"), ROLES)
    assert not role_message(message("key-codex", "x"), ROLES)
    assert not role_message(message("beta", "x", author_type="user"), ROLES)


def test_a_symbol_in_another_role_s_reasoning_fails_a_later_role_s_sign() -> None:
    known = asked("Which projects?", message("beta", "Rename loopQuestions."))
    with pytest.raises(AnswerShapeError):
        answered("Rename loopQuestions.", known)
    known = asked("Which projects?", message("key-codex", "Rename loopQuestions."))
    assert answered("Rename loopQuestions.", known) == "Rename loopQuestions."


def test_the_installation_s_boards_repositories_and_agents_are_known() -> None:
    names = installation_names(
        [board_row("b1", name="DoItLive"), board_row("g", name="GlobalHome", is_global=True)],
        [repository_row("r1", name="careNomad")],
        [agent_row("a1", name="Coordinator"), agent_row("a2", name="QaBot", enabled=False)],
    )
    assert names == InstallationNames(
        boards=("DoItLive",), repositories=("careNomad",), agents=("Coordinator", "QaBot")
    )
    known = asked("What runs where?", names=names)
    assert {"doitlive", "carenomad", "qabot"} <= known
    assert "globalhome" not in known


# --- an answer judged with them ------------------------------------------------------------------


def test_a_name_the_question_holds_passes_in_the_recommendation_in_any_letter_case() -> None:
    known = asked("Which bitnomad projects are active?")
    assert answered("Ask BitNomad's owner first.", known) == "Ask BitNomad's owner first."


def test_a_name_nothing_names_fails_the_recommendation() -> None:
    with pytest.raises(AnswerShapeError) as broken:
        answered("Ask BitNomad first.", asked("Which projects are active?"))
    assert [item.message for item in broken.value.findings] == [
        "recommendation: looks like a code symbol (BitNomad)"
    ]


def test_a_board_s_name_passes_and_an_unnamed_symbol_still_fails() -> None:
    names = InstallationNames(boards=("DoItLive",))
    known = asked("Where does this go?", names=names)
    assert answered("Put it on DoItLive.", known) == "Put it on DoItLive."
    unnamed = (("Read loopQuestions.", "loopQuestions"), ("Use snake_case.", "snake_case"))
    for text, symbol in unnamed:
        with pytest.raises(AnswerShapeError) as broken:
            answered(text, known)
        assert broken.value.findings[0].message == (
            f"recommendation: looks like a code symbol ({symbol})"
        )
