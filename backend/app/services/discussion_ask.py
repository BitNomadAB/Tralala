"""Asking one participant for its answer to a round: one call, then at most one repair.

The call sends the standard's schema where the agent's provider takes one. An answer that does not
follow the standard goes back once with every finding, one line each naming the field, the rule
and the text, as the face's repair does (``repair_message``). An answer that still does not follow
it, or whose repair call failed, is kept as prose with the position ``unclear``: what the
participant said is never dropped. One rule alone never costs the sign: when the only findings
left are a position that named no item of its list (``unclear`` without an open question,
``yes_with_conditions`` without a condition), the structured answer is kept as it is, with those
findings as its ``problem`` (``kept_answer``). Both calls' tokens count. A repair logs
``discussion_answer_repair``, a kept answer ``discussion_answer_kept`` and a give-up
``discussion_answer_prose`` on ``tralala.discussions``, each with the thread, the participant, the
round and the findings (field and rule, never the text).

A first call that fails is no answer: the round keeps an entry for the participant whose text is
``could_not_answer``, its name and the class of the failure (``failure_kind``: could not connect,
timed out, an error status, an unreadable answer, a stored key that could not be used), never the
error's own words.

The form decides what is asked and read (``AnswerForm``): the standard (``STANDARD``) for every
participant but the organisation's roles on a global thread, which answer in their own form beside
it (``role_answers.ROLE_FORM``: guidance and a route, ``claim`` in what comes back).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import NamedTuple, Protocol, TypedDict, TypeGuard

from .discussion_answers import (
    ITEM_CHARS,
    ITEMS,
    PROBLEM_CHARS,
    RECOMMENDATION_WORDS,
    AnswerRules,
    AnswerShapeError,
    DiscussionAnswer,
    answer_rules,
    answer_schema,
    only_position_items,
    parse_answer,
    position_item_advice,
    prose_answer,
)
from .discussion_routes import RoleClaim
from .runtime import (
    CREDENTIAL_UNUSABLE,
    MALFORMED_ERRORS,
    TIMEOUT_ERROR,
    Completion,
    CredentialUnusable,
    ResponseSchema,
)
from .runtime_tools import TOOLS_REFUSED, Message

logger = logging.getLogger("tralala.discussions")

# The status of the entry a participant that could not answer leaves in the thread, under its own
# name; every answer and every person's message is ``posted``.
COULD_NOT_ANSWER = "failed"
# Why a participant could not answer, as a class: never the error's own text, which may carry the
# provider's words or an address.
AGENT_MISSING = "agent_missing"
FAILURE_REASONS: dict[str, str] = {
    "could_not_connect": "its provider could not be reached",
    "timed_out": "its provider did not answer in time",
    "error_status": "its provider answered with an error status",
    "unreadable": "its provider's answer could not be read",
    CREDENTIAL_UNUSABLE: "its stored key could not be used",
    AGENT_MISSING: "the agent no longer exists",
    "failed": "the call to its provider failed",
}
_HTTP_STATUS = re.compile(rf"^(?:{TOOLS_REFUSED}: )?HTTP \d{{3}}\b")
_EXCEPTION_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def failure_kind(error: str) -> str:
    """The class of a failed call's error, a key of ``FAILURE_REASONS``: a timeout
    (``runtime.timeout_error``), a status the provider answered with (``HTTP 503``, an A2A error
    code), an answer that could not be read, a participant whose agent is gone or whose stored key
    could not be used, or the name of the exception a connection raised; anything else is
    ``failed``."""
    if error.startswith(TIMEOUT_ERROR):
        return "timed_out"
    if _HTTP_STATUS.match(error) or error.startswith("a2a:"):
        return "error_status"
    if error in MALFORMED_ERRORS:
        return "unreadable"
    if error in (AGENT_MISSING, CREDENTIAL_UNUSABLE):
        return error
    if _EXCEPTION_NAME.match(error):
        return "could_not_connect"
    return "failed"


def could_not_answer(name: str, error: str) -> str:
    """The plain sentence the thread keeps for a participant whose call failed: its name and the
    class of the reason (``failure_kind``), never the error itself."""
    return f"{name} could not answer: {FAILURE_REASONS[failure_kind(error)]}."

# A round asks every participant, so each repair multiplies the spend; one is the bound.
MAX_REPAIRS = 1
ANSWER_REPAIR = (
    "That answer did not validate: each line above names a field of the answer and the rule it "
    "breaks. Fix every line and return the corrected JSON object only. The recommendation is one "
    f"sentence of at most {RECOMMENDATION_WORDS} words and each list holds at most {ITEMS} items "
    f"of at most {ITEM_CHARS} characters, in plain words with no file name, code or id; put the "
    "technical detail in reasoning."
)


class Parsed(NamedTuple):
    """What a form reads from an answer: the standard answer, the prose to keep and, for a role's
    form, what it said about the route."""

    answer: DiscussionAnswer
    content: str
    claim: RoleClaim | None


@dataclass(frozen=True, slots=True)
class AnswerForm:
    """What a participant is asked to answer in: the schema a provider may enforce, the parser
    (``AnswerShapeError`` with every finding, as the rules judge the answer) and the sentence a
    repair ends with."""

    name: str
    schema: Callable[[], ResponseSchema]
    parse: Callable[[str, AnswerRules], Parsed]
    repair: str


def _standard(text: str, rules: AnswerRules) -> Parsed:
    answer, content = parse_answer(text, rules)
    return Parsed(answer, content, None)


STANDARD = AnswerForm("standard", answer_schema, _standard, ANSWER_REPAIR)


class AnswerCall(Protocol):
    """``runtime.call_completion`` as a discussion round calls it."""

    def __call__(
        self,
        settings: object,
        agent_row: dict[str, object],
        *,
        system_prompt: str,
        messages: Sequence[Message],
        response_schema: ResponseSchema | None,
    ) -> Completion: ...


@dataclass(frozen=True, slots=True)
class AnswerFor:
    """Whose answer to which round is asked: what the repair and give-up lines name."""

    discussion_id: str
    participant_id: str
    round_number: int


class Asked(TypedDict):
    """What a participant answered: the prose, its structure, the model and the tokens; or the
    error of a first call that failed."""

    ok: bool
    error: str | None
    content: str
    answer: DiscussionAnswer
    model: str | None
    tokens: int
    repairs: int
    claim: RoleClaim | None


def _is_counts(value: object) -> TypeGuard[Mapping[str, object]]:
    return isinstance(value, Mapping)


def usage_tokens(result: Mapping[str, object]) -> int:
    """The tokens a provider reported for one call: the total, or prompt plus completion."""
    counts = result.get("usage")
    if not _is_counts(counts):
        return 0
    total = counts.get("total_tokens")
    if isinstance(total, (int, float)):
        return int(total)
    prompt = counts.get("prompt_tokens") or counts.get("input_tokens") or 0
    completion = counts.get("completion_tokens") or counts.get("output_tokens") or 0
    if isinstance(prompt, (int, float)) and isinstance(completion, (int, float)):
        return int(prompt) + int(completion)
    return 0


def _model(result: Completion) -> str | None:
    model = result.get("model")
    return model if isinstance(model, str) else None


def repair_message(problem: AnswerShapeError, form: AnswerForm | None = None) -> str:
    """What the participant is told about an answer that broke its form: every finding, one per
    line, then, for a position that named no item of its list, a plain sentence on what that
    position needs (``position_item_advice``), then what to do."""
    advice = "".join(f"{line}\n" for line in position_item_advice(problem))
    return f"{problem.lines()}\n{advice}{(form or STANDARD).repair}"


def kept_answer(
    form: AnswerForm, text: str, problem: AnswerShapeError, rules: AnswerRules
) -> Parsed | None:
    """The answer in ``text`` kept structured although ``problem`` still stands: when its only
    findings are a position that named no item of its list (``only_position_items``), its sign is
    whole and is not lost over that, so it is read without that rule and ``problem`` is kept on it.
    ``None`` when any other finding stands: the answer then stays prose."""
    if not only_position_items(problem):
        return None
    try:
        parsed = form.parse(text, replace(rules, needs_items=False))
    except AnswerShapeError:
        return None
    parsed.answer["problem"] = str(problem)[:PROBLEM_CHARS]
    return parsed


def _log(event: str, about: AnswerFor, problem: AnswerShapeError) -> None:
    logger.info(
        event,
        extra={
            "discussion_id": about.discussion_id,
            "participant_id": about.participant_id,
            "round_number": about.round_number,
            "findings": problem.entries(),
        },
    )


def _calling(
    call: AnswerCall,
    settings: object,
    row: dict[str, object],
    *,
    system_prompt: str,
    messages: Sequence[Message],
    schema: ResponseSchema,
) -> Completion:
    """One call; a stored key that cannot be used is that participant's failed call
    (``CREDENTIAL_UNUSABLE``), not a refusal that ends the round for everyone."""
    try:
        return call(
            settings, row, system_prompt=system_prompt, messages=messages, response_schema=schema
        )
    except CredentialUnusable:
        return {"ok": False, "error": CREDENTIAL_UNUSABLE, "text": "", "tool_calls": []}


def ask_participant(
    call: AnswerCall,
    settings: object,
    agent_row: Mapping[str, object],
    *,
    system_prompt: str,
    messages: Sequence[Message],
    about: AnswerFor,
    form: AnswerForm = STANDARD,
    known: Iterable[str] = (),
) -> Asked:
    """One participant's answer in its form, repaired once, else kept as prose. ``known`` are the
    names its sign may use although they look like a code symbol
    (``discussion_names.known_names``); the first answer and the repair are judged alike."""
    schema = form.schema()
    rules = answer_rules(known)
    row = dict(agent_row)
    first = _calling(
        call, settings, row, system_prompt=system_prompt, messages=messages, schema=schema
    )
    if not first["ok"]:
        return {
            "ok": False,
            "error": str(first["error"]),
            "content": "",
            "answer": prose_answer("the provider call failed"),
            "model": None,
            "tokens": 0,
            "repairs": 0,
            "claim": None,
        }
    tokens = usage_tokens(first)
    model = _model(first)
    text = first["text"]
    try:
        answer, content, claim = form.parse(text, rules)
    except AnswerShapeError as problem:
        shape = problem
        last = str(problem)
    else:
        return {
            "ok": True,
            "error": None,
            "content": content,
            "answer": answer,
            "model": model,
            "tokens": tokens,
            "repairs": 0,
            "claim": claim,
        }
    repairs = 0
    attempt = text
    answered_again = False
    while repairs < MAX_REPAIRS:
        repairs += 1
        _log("discussion_answer_repair", about, shape)
        repair: Message = {"role": "user", "content": repair_message(shape, form)}
        again = _calling(
            call,
            settings,
            row,
            system_prompt=system_prompt,
            messages=[*messages, {"role": "assistant", "content": attempt}, repair],
            schema=schema,
        )
        if not again["ok"]:
            last = f"the repair call failed: {again['error']}"
            break
        tokens += usage_tokens(again)
        model = _model(again) or model
        attempt = again["text"]
        answered_again = True
        try:
            answer, content, claim = form.parse(attempt, rules)
        except AnswerShapeError as problem:
            shape = problem
            last = str(problem)
            continue
        answer["format"] = "repaired"
        return {
            "ok": True,
            "error": None,
            "content": content,
            "answer": answer,
            "model": model,
            "tokens": tokens,
            "repairs": repairs,
            "claim": claim,
        }
    kept = kept_answer(form, attempt, shape, rules)
    if kept is not None:
        _log("discussion_answer_kept", about, shape)
        # The repair's answer when the repair call answered, else the first one.
        kept.answer["format"] = "repaired" if answered_again else "structured"
        return {
            "ok": True,
            "error": None,
            "content": kept.content,
            "answer": kept.answer,
            "model": model,
            "tokens": tokens,
            "repairs": repairs,
            "claim": kept.claim,
        }
    _log("discussion_answer_prose", about, shape)
    # The first answer is what the participant meant to say; a failed repair is not kept over it.
    return {
        "ok": True,
        "error": None,
        "content": text,
        "answer": prose_answer(last),
        "model": model,
        "tokens": tokens,
        "repairs": repairs,
        "claim": None,
    }
