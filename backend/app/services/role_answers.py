"""The answer form of the organisation's roles on a global thread: guidance and a route beside the
standard answer.

A global thread's question belongs to no project, so a role (Coordinator, Architect) is asked for
more than its position: where the question belongs. It answers the standard object
(``discussion_answers``) with two more fields:

- ``guidance``: what the asker should do and where to turn, for a person to read, in plain words:
  at most ``GUIDANCE_SENTENCES`` sentences and ``GUIDANCE_WORDS`` words, held to the plain-text
  rules (``plain_text.plain_rules``: no file path or file name, code span or fence, code symbol,
  UUID or other id). It is required: it is what the role is asked for.
- ``route``: the names of the project boards, code repositories and registered agents the question
  belongs to, at most ``ROUTE_ITEMS`` of each, each a string of at most ``NAME_CHARS``
  characters. Only the shape is checked here; whether a name exists is Tralala's to check against
  the overview (``discussion_routes.check_route``), where a name that is not there is struck. An
  unknown name never costs a repair.

Every finding names its field (``guidance``, ``route.boards[1]``) and rule as the standard's do,
and the round repairs a role's answer once as it repairs any other (``discussion_ask``).
"""

from __future__ import annotations

from typing import Final, TypeIs

from pydantic import JsonValue

from .discussion_answers import (
    STRICT,
    AnswerFinding,
    AnswerRules,
    AnswerShapeError,
    DiscussionAnswer,
    answer_instructions,
    answer_schema,
    finding,
    parse_object,
    read_object,
)
from .discussion_ask import ANSWER_REPAIR, AnswerForm, Parsed
from .discussion_routes import NAME_CHARS, ROUTE_ITEMS, ROUTE_KINDS, RoleClaim, RouteNames
from .plain_text import plain_rules, sentence_count, word_count
from .runtime import ResponseSchema

GUIDANCE_WORDS: Final = 60
GUIDANCE_SENTENCES: Final = 3
# The schema's character cap on the guidance: room for sixty words, not a rule of its own.
GUIDANCE_CHARS: Final = 600

ROLE_REPAIR: Final = (
    ANSWER_REPAIR
    + f" The guidance is at most {GUIDANCE_SENTENCES} sentences and {GUIDANCE_WORDS} words in "
    f"plain words, and route holds at most {ROUTE_ITEMS} names of each kind, as the overview "
    "writes them."
)


def _is_object(value: JsonValue) -> TypeIs[dict[str, JsonValue]]:
    return isinstance(value, dict)


def role_answer_instructions() -> str:
    """The standard's instructions, then what a role adds: the guidance and the route."""
    return (
        answer_instructions()
        + "\n\nAs one of the organisation's roles you also say where this question belongs. Add "
        "two fields to the same object:\n"
        '  "guidance": "where the question belongs and what the asker should do next, in at most '
        f'{GUIDANCE_SENTENCES} sentences and {GUIDANCE_WORDS} words",\n'
        '  "route": {"boards": ["a project board\'s name"], "repositories": ["a code '
        'repository\'s name"], "agents": ["a registered agent\'s name"]}\n'
        "The guidance is what the person reads: plain words, with no file name, code or id in it. "
        f"Name at most {ROUTE_ITEMS} of each kind, and only boards, repositories and agents from "
        "the overview above, written as it writes them: Tralala checks every name against the "
        "overview and strikes one that is not there. Leave a list empty when nothing of that kind "
        "fits, and every list empty when the question belongs to no single project; the thread "
        "then stays global. A routed agent that can be asked is asked in this round. You point "
        "out where the question belongs; the one who asked, or a person, decides."
    )


def role_answer_schema() -> ResponseSchema:
    """The standard's schema with the guidance and the route, for a provider that takes one."""
    standard = answer_schema()
    schema = standard["schema"]
    properties = schema.get("properties")
    required = schema.get("required")
    names: dict[str, JsonValue] = {
        "type": "array",
        "items": {"type": "string", "maxLength": NAME_CHARS},
        "maxItems": ROUTE_ITEMS,
    }
    added: dict[str, JsonValue] = {
        "guidance": {"type": "string", "maxLength": GUIDANCE_CHARS},
        "route": {"type": "object", "properties": dict.fromkeys(ROUTE_KINDS, names)},
    }
    return {
        "name": "organisation_role_answer",
        "schema": {
            **schema,
            "properties": {**properties, **added} if _is_object(properties) else added,
            "required": [*required, "guidance"] if isinstance(required, list) else ["guidance"],
        },
    }


def _guidance(
    payload: dict[str, JsonValue], findings: list[AnswerFinding], rules: AnswerRules
) -> str:
    value = payload.get("guidance")
    if not isinstance(value, str) or not value.strip():
        rule, text = (
            ("type", "must be a string")
            if value is not None and not isinstance(value, str)
            else (
                "missing",
                f"missing; say in at most {GUIDANCE_WORDS} words where the question belongs",
            )
        )
        findings.append(finding(field="guidance", rule=rule, text=text))
        return ""
    text = value.strip()
    words = word_count(text)
    if words > GUIDANCE_WORDS:
        findings.append(
            finding(field="guidance", rule="words", text=f"{words} words; at most {GUIDANCE_WORDS}")
        )
    elif len(text) > GUIDANCE_CHARS:
        findings.append(
            finding(
                field="guidance",
                rule="chars",
                text=f"{len(text)} characters; at most {GUIDANCE_CHARS}",
            )
        )
    sentences = sentence_count(text)
    if sentences > GUIDANCE_SENTENCES:
        findings.append(
            finding(
                field="guidance",
                rule="sentences",
                text=f"{sentences} sentences; at most {GUIDANCE_SENTENCES}",
            )
        )
    findings.extend(
        finding(field="guidance", rule=rule, text=phrase)
        for rule, phrase in plain_rules(text, rules.known)
    )
    return text


def _names(kind: str, value: JsonValue, findings: list[AnswerFinding]) -> list[str]:
    field = f"route.{kind}"
    if value is None:
        return []
    if not isinstance(value, list):
        findings.append(finding(field=field, rule="type", text="must be a list of names"))
        return []
    names: list[str] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, str):
            findings.append(finding(field=field, rule="type", text="must be a list of names"))
            return []
        name = entry.strip()
        if not name:
            continue
        if len(name) > NAME_CHARS:
            at_most = f"{len(name)} characters; at most {NAME_CHARS}"
            findings.append(finding(field=f"{field}[{index}]", rule="chars", text=at_most))
        names.append(name)
    if len(names) > ROUTE_ITEMS:
        findings.append(
            finding(field=field, rule="too_many", text=f"{len(names)} names; at most {ROUTE_ITEMS}")
        )
    return names


def _route(payload: dict[str, JsonValue], findings: list[AnswerFinding]) -> RouteNames:
    value = payload.get("route")
    if value is None:
        return {"boards": [], "repositories": [], "agents": []}
    if not _is_object(value):
        findings.append(
            finding(field="route", rule="type", text="must be an object of names by kind")
        )
        return {"boards": [], "repositories": [], "agents": []}
    return {
        "boards": _names("boards", value.get("boards"), findings),
        "repositories": _names("repositories", value.get("repositories"), findings),
        "agents": _names("agents", value.get("agents"), findings),
    }


def read_role_object(
    payload: dict[str, JsonValue], rules: AnswerRules = STRICT
) -> tuple[tuple[DiscussionAnswer, RoleClaim], str]:
    """The standard answer and the role's claim an object states, and its reasoning;
    ``AnswerShapeError`` with every finding of both, field by field, as ``rules`` judge them."""
    findings: list[AnswerFinding] = []
    answer: DiscussionAnswer | None = None
    reasoning = ""
    try:
        answer, reasoning = read_object(payload, rules)
    except AnswerShapeError as problem:
        findings.extend(problem.findings)
    guidance = _guidance(payload, findings, rules)
    names = _route(payload, findings)
    if findings or answer is None:
        raise AnswerShapeError(findings)
    return (answer, RoleClaim(guidance=guidance, names=names)), reasoning


def _fallback(read: tuple[DiscussionAnswer, RoleClaim]) -> str:
    return read[1].guidance or read[0]["recommendation"]


def parse_role_answer(text: str, rules: AnswerRules = STRICT) -> Parsed:
    """A role's answer in a provider's text, as ``rules`` judge it: the standard answer, the prose
    and the claim."""

    def read(payload: dict[str, JsonValue]) -> tuple[tuple[DiscussionAnswer, RoleClaim], str]:
        return read_role_object(payload, rules)

    (answer, claim), content = parse_object(text, read, _fallback)
    return Parsed(answer, content, claim)


ROLE_FORM: Final = AnswerForm(
    "organisation_role", role_answer_schema, parse_role_answer, ROLE_REPAIR
)


__all__ = [
    "GUIDANCE_CHARS",
    "GUIDANCE_SENTENCES",
    "GUIDANCE_WORDS",
    "ROLE_FORM",
    "ROLE_REPAIR",
    "parse_role_answer",
    "read_role_object",
    "role_answer_instructions",
    "role_answer_schema",
]
