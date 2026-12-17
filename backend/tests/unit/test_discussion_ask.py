"""Asking a participant for its answer: one call, one repair that quotes every finding, and the
prose kept as ``unclear`` when the repair fails too. A scripted provider; the log read back as the
lines the backend writes."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

import pytest

from app.core.config import Settings
from app.db.generated.registry import AgentsRow
from app.services import runtime
from app.services.discussion_answers import (
    PROSE_CHARS,
    STRICT,
    AnswerShapeError,
    finding,
    only_position_items,
)
from app.services.discussion_ask import (
    ANSWER_REPAIR,
    MAX_REPAIRS,
    STANDARD,
    AnswerFor,
    Asking,
    ask_participant,
    could_not_answer,
    kept_answer,
    repair_message,
    usage_tokens,
)
from app.services.failure_kinds import FAILURE_REASONS, failure_kind
from app.services.role_answers import ROLE_FORM
from app.services.runtime import Completion, ResponseSchema, timeout_error
from app.services.runtime_tools import Message
from tests.unit.fakes.registry import agent_row
from tests.unit.log_lines import events
from tests.unit.unit_settings import UNIT_SETTINGS

ABOUT = AnswerFor(discussion_id="d-1", participant_id="a-1", round_number=2)
WHERE = {"discussion_id": "d-1", "participant_id": "a-1", "round_number": 2}


def standard(**fields: object) -> str:
    payload: dict[str, object] = {
        "position": "yes",
        "recommendation": "Ship it behind a flag.",
        "pros": ["Users asked for it."],
        "cons": ["One more flag to remove."],
        "confidence": "high",
        "reasoning": "The **change** is small.",
    }
    payload.update(fields)
    return json.dumps(payload)


# Two findings in one answer: a recommendation of 25 words and a condition naming a file.
LONG = " ".join(["word"] * 25)
BROKEN = standard(recommendation=LONG, conditions=["Keep Banner.tsx as it is."])


def said(text: str, tokens: int = 10) -> Completion:
    return {
        "ok": True,
        "error": None,
        "text": text,
        "tool_calls": [],
        "model": "m",
        "usage": {"total_tokens": tokens},
    }


def failed(error: str) -> Completion:
    return {"ok": False, "error": error, "text": "", "tool_calls": []}


@dataclass
class Provider:
    answers: list[Completion]
    asked: list[Sequence[Message]] = field(default_factory=list[Sequence[Message]])

    def __call__(
        self,
        settings: Settings,
        agent_row: AgentsRow,
        *,
        system_prompt: str,
        messages: Sequence[Message],
        response_schema: ResponseSchema | None,
    ) -> Completion:
        del settings, agent_row, system_prompt
        assert response_schema is not None and response_schema["name"] == "discussion_answer"
        self.asked.append(messages)
        return self.answers.pop(0)


QUESTION: list[Message] = [{"role": "user", "content": "Ship it?"}]


def ask(provider: Provider) -> dict[str, object]:
    asked = ask_participant(
        provider, UNIT_SETTINGS, agent_row("a"), Asking("s", QUESTION, ABOUT)
    )
    return dict(asked)


def logged(caplog: pytest.LogCaptureFixture) -> list[dict[str, object]]:
    return [
        event
        for event in events(caplog.records)
        if str(event["event"]).startswith("discussion_answer_")
    ]


def test_one_repair_is_the_bound() -> None:
    assert MAX_REPAIRS == 1


def test_a_valid_answer_costs_one_call_and_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    provider = Provider([said(standard(), tokens=7)])
    with caplog.at_level(logging.INFO, logger="tralala.discussions"):
        asked = ask(provider)
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert (answer["format"], asked["tokens"], asked["repairs"]) == ("structured", 7, 0)
    assert len(provider.asked) == 1
    assert logged(caplog) == []


def test_the_repair_quotes_every_finding_and_the_repaired_answer_is_kept(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = Provider([said(BROKEN, tokens=5), said(standard(), tokens=6)])
    with caplog.at_level(logging.INFO, logger="tralala.discussions"):
        asked = ask(provider)
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert (answer["format"], answer["position"]) == ("repaired", "yes")
    assert (asked["tokens"], asked["repairs"]) == (11, 1)
    assert asked["content"] == "The **change** is small."
    repair = provider.asked[1]
    assert [message["role"] for message in repair] == ["user", "assistant", "user"]
    assert repair[1]["content"] == BROKEN
    assert repair[2]["content"] == (
        "recommendation: 25 words; at most 20\n"
        "conditions[0]: looks like a file path (Banner.tsx)\n" + ANSWER_REPAIR
    )
    assert logged(caplog) == [
        {
            "event": "discussion_answer_repair",
            **WHERE,
            "findings": [
                {"field": "recommendation", "rule": "words"},
                {"field": "conditions[0]", "rule": "file_path"},
            ],
        }
    ]


def test_the_repair_says_the_limits_and_where_technical_detail_goes() -> None:
    assert "one sentence of at most 20 words" in ANSWER_REPAIR
    assert "at most 3 items of at most 140 characters" in ANSWER_REPAIR
    assert "no file name, code or id" in ANSWER_REPAIR
    assert "reasoning" in ANSWER_REPAIR


def test_an_answer_without_an_object_is_repaired_with_that_finding() -> None:
    provider = Provider([said("Verdict: AGREE", tokens=5), said(standard(), tokens=6)])
    ask(provider)
    assert provider.asked[1][2]["content"] == f"answer: holds no JSON object\n{ANSWER_REPAIR}"


def test_a_second_failure_keeps_the_first_prose_as_unclear_and_logs_the_give_up(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = Provider([said("I think yes.", tokens=5), said(BROKEN, tokens=6)])
    with caplog.at_level(logging.INFO, logger="tralala.discussions"):
        asked = ask(provider)
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert asked["ok"] is True
    assert asked["content"] == "I think yes."
    assert (answer["format"], answer["position"]) == ("prose", "unclear")
    assert answer["problem"] == (
        "recommendation: 25 words; at most 20\nconditions[0]: looks like a file path (Banner.tsx)"
    )
    assert (asked["tokens"], asked["repairs"]) == (11, 1)
    assert logged(caplog) == [
        {
            "event": "discussion_answer_repair",
            **WHERE,
            "findings": [{"field": "answer", "rule": "no_object"}],
        },
        {
            "event": "discussion_answer_prose",
            **WHERE,
            "findings": [
                {"field": "recommendation", "rule": "words"},
                {"field": "conditions[0]", "rule": "file_path"},
            ],
        },
    ]


def test_a_failed_repair_call_keeps_the_first_answer_as_prose(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = Provider([said("I think yes."), failed("timeout")])
    with caplog.at_level(logging.INFO, logger="tralala.discussions"):
        asked = ask(provider)
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert (asked["ok"], asked["content"]) == (True, "I think yes.")
    assert answer["problem"] == "the repair call failed: timeout"
    assert [event["event"] for event in logged(caplog)] == [
        "discussion_answer_repair",
        "discussion_answer_prose",
    ]


def test_an_over_long_answer_kept_as_prose_is_cut_at_its_limit_and_says_so() -> None:
    """A runaway answer fails the parse and the repair and is kept as prose: cut at
    ``PROSE_CHARS`` with a note at its end, so neither the thread nor a later prompt carries an
    answer of any size."""
    runaway = "z" * 300_000
    asked = ask(Provider([said(runaway), said(runaway)]))
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert (answer["format"], answer["position"]) == ("prose", "unclear")
    content = str(asked["content"])
    assert len(content) == PROSE_CHARS
    assert content.startswith("z" * 1000)
    assert content.endswith(
        "[Cut: the answer had 300000 characters; an answer kept as prose holds at most 20000.]"
    )


def test_an_answer_kept_as_prose_within_its_limit_is_kept_whole() -> None:
    fits = "w" * PROSE_CHARS
    asked = ask(Provider([said(fits), failed("timeout")]))
    assert asked["content"] == fits


def test_a_failed_first_call_is_a_failure_not_an_answer() -> None:
    asked = ask(Provider([failed("unreachable")]))
    assert (asked["ok"], asked["error"], asked["tokens"]) == (False, "unreachable", 0)


def test_usage_reads_the_total_or_adds_the_parts() -> None:
    assert usage_tokens({"usage": {"input_tokens": 2, "output_tokens": 3}}) == 5
    assert usage_tokens({"usage": []}) == 0


# --- a position that names no item of its list ---------------------------------------------------

UNCLEAR = standard(position="unclear", recommendation="Ask the owner first.")
UNCLEAR_LINE = "open_questions: missing; unclear needs at least one"
UNCLEAR_ADVICE = (
    "Your position is unclear, so open_questions must name at least one question you could not "
    "settle; if you have none, choose the position you can stand behind."
)


def test_only_a_position_without_its_item_is_the_rule_that_never_costs_the_sign() -> None:
    unclear = finding(
        field="open_questions", rule="missing", text="missing; unclear needs at least one"
    )
    conditional = finding(
        field="conditions", rule="missing", text="missing; yes_with_conditions needs at least one"
    )
    other = finding(field="recommendation", rule="words", text="25 words; at most 20")
    assert only_position_items(AnswerShapeError([unclear, conditional])) is True
    assert only_position_items(AnswerShapeError([unclear, other])) is False
    assert only_position_items(AnswerShapeError([])) is False


def test_the_repair_says_in_plain_words_what_the_position_needs() -> None:
    problem = AnswerShapeError(
        [
            finding(
                field="conditions",
                rule="missing",
                text="missing; yes_with_conditions needs at least one",
            ),
            finding(
                field="open_questions", rule="missing", text="missing; unclear needs at least one"
            ),
        ]
    )
    assert repair_message(problem) == (
        "conditions: missing; yes_with_conditions needs at least one\n"
        "open_questions: missing; unclear needs at least one\n"
        "Your position is yes_with_conditions, so conditions must name at least one thing that "
        "must hold; if nothing must hold, answer yes.\n"
        f"{UNCLEAR_ADVICE}\n{ANSWER_REPAIR}"
    )


def test_unclear_without_an_open_question_first_asks_for_the_repair() -> None:
    provider = Provider([said(UNCLEAR), said(standard(open_questions=["Who owns it?"]))])
    asked = ask(provider)
    assert provider.asked[1][2]["content"] == f"{UNCLEAR_LINE}\n{UNCLEAR_ADVICE}\n{ANSWER_REPAIR}"
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert (answer["format"], answer["open_questions"]) == ("repaired", ["Who owns it?"])


def test_a_repair_that_still_names_no_open_question_keeps_the_structured_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = Provider([said(UNCLEAR, tokens=5), said(UNCLEAR, tokens=6)])
    with caplog.at_level(logging.INFO, logger="tralala.discussions"):
        asked = ask(provider)
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert answer == {
        "version": 1,
        "format": "repaired",
        "position": "unclear",
        "recommendation": "Ask the owner first.",
        "pros": ["Users asked for it."],
        "cons": ["One more flag to remove."],
        "conditions": [],
        "open_questions": [],
        "confidence": "high",
        "problem": UNCLEAR_LINE,
    }
    assert (asked["ok"], asked["content"], asked["repairs"], asked["tokens"]) == (
        True,
        "The **change** is small.",
        1,
        11,
    )
    assert [event["event"] for event in logged(caplog)] == [
        "discussion_answer_repair",
        "discussion_answer_kept",
    ]


def test_a_yes_with_conditions_without_a_condition_is_kept_as_well() -> None:
    bare = standard(position="yes_with_conditions")
    asked = ask(Provider([said(bare), said(bare)]))
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert (answer["format"], answer["position"], answer["conditions"]) == (
        "repaired",
        "yes_with_conditions",
        [],
    )


def test_a_failed_repair_call_keeps_a_first_answer_whose_only_fault_is_the_open_question() -> None:
    asked = ask(Provider([said(UNCLEAR), failed("timeout")]))
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert (answer["format"], answer["position"], answer["problem"]) == (
        "structured",
        "unclear",
        UNCLEAR_LINE,
    )


def test_a_repair_that_breaks_this_and_another_rule_stays_prose() -> None:
    worse = standard(position="unclear", recommendation=LONG)
    asked = ask(Provider([said(UNCLEAR), said(worse)]))
    answer = asked["answer"]
    assert isinstance(answer, dict)
    assert (answer["format"], answer["position"], asked["content"]) == ("prose", "unclear", UNCLEAR)
    assert answer["problem"] == f"recommendation: 25 words; at most 20\n{UNCLEAR_LINE}"


def test_an_organisation_role_keeps_its_guidance_and_route_when_kept() -> None:
    text = json.dumps(
        {
            **json.loads(UNCLEAR),
            "guidance": "Ask on the project board first.",
            "route": {"boards": ["Shop"]},
        }
    )
    with pytest.raises(AnswerShapeError) as broken:
        ROLE_FORM.parse(text, STRICT)
    kept = kept_answer(ROLE_FORM, text, broken.value, STRICT)
    assert kept is not None
    assert (kept.answer["position"], kept.answer["problem"]) == ("unclear", UNCLEAR_LINE)
    assert kept.claim is not None
    assert (kept.claim.guidance, kept.claim.names["boards"]) == (
        "Ask on the project board first.",
        ["Shop"],
    )
    other = AnswerShapeError(
        [finding(field="recommendation", rule="words", text="25 words; at most 20")]
    )
    assert kept_answer(STANDARD, BROKEN, other, STRICT) is None


# --- a participant that could not answer ---------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (timeout_error(60), "timed_out"),
        ("HTTP 503: upstream down at 10.0.0.5", "error_status"),
        ("HTTP 401", "error_status"),
        ("tools_refused: HTTP 400: tools unsupported", "error_status"),
        ("a2a:-32000", "error_status"),
        ("malformed_response", "unreadable"),
        ("a2a_empty_response", "unreadable"),
        ("ConnectError", "could_not_connect"),
        ("ValidationFailure", "could_not_connect"),
        ("agent_missing", "agent_missing"),
        ("credential_unusable", "credential_unusable"),
        ("the line went quiet", "failed"),
    ],
)
def test_a_failed_call_is_named_by_its_class(error: str, kind: str) -> None:
    assert failure_kind(error) == kind


def test_the_entry_says_who_could_not_answer_and_why_never_the_error_itself() -> None:
    assert could_not_answer("Architect", "ConnectError") == (
        "Architect could not answer: its provider could not be reached."
    )
    assert could_not_answer("Architect", timeout_error(30)) == (
        "Architect could not answer: its provider did not answer in time."
    )
    told = could_not_answer("Coordinator", "HTTP 500: key sk-123 at https://10.0.0.5/v1 failed")
    assert told == "Coordinator could not answer: its provider answered with an error status."
    assert set(FAILURE_REASONS) == {
        "could_not_connect",
        "timed_out",
        "error_status",
        "unreadable",
        "agent_missing",
        "credential_unusable",
        "failed",
    }
    assert could_not_answer("Architect", "credential_unusable") == (
        "Architect could not answer: its stored key could not be used."
    )


def test_a_stored_key_that_cannot_be_used_is_the_participant_s_failed_call(
    settings: Settings,
) -> None:
    """The real call refuses the key before anything goes out, so no network is touched."""
    row = agent_row("a", base_url="http://127.0.0.1:9/v1", api_key_ciphertext="not-a-token")
    asked = ask_participant(
        runtime.call_completion, settings, row, Asking("s", QUESTION, ABOUT)
    )
    assert (asked["ok"], asked["error"], asked["tokens"]) == (False, "credential_unusable", 0)
