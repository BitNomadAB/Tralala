"""A Loop's work instruction: how far an agent's work on the Loop goes in the repository.

The stop list says what stops work (``loop_stops``); the work instruction says how far work goes
in the repository: a branch, a merge, a push, a deploy. Tralala never sees the repository, so it
cannot check that an agent keeps the instruction; it is an instruction to the agent, as the stop
list is. A stop on the stop list still stops what it names, whatever the work instruction says.

A Loop's instruction is in one of three modes. ``default`` is ``DEFAULT_WORK_INSTRUCTION``, which
holds while no person chose another (``loops.work_instruction_json`` is NULL). ``custom`` is one
of the person's own saved instructions (``work_instructions``), ``temporary`` a text written for
this Loop alone. Either is stored in the Loop as a copy of its text, never as a reference to a
saved row, so a later edit of a person's list changes nothing a Loop already holds and anyone who
reads the Loop reads the text.

Anyone who may read the Loop reads the instruction (``loops:read``). Writing it is a signed-in
person's act at every stage of the Loop (``403 human_action_required`` for a key, whatever rights
it holds), with ``loops:write``, on a Loop that still takes writes (``409 loop_read_only``). A name
holds 1 to ``WORK_INSTRUCTION_NAME_MAX_CHARS`` characters on one line once trimmed, a text 1 to
``WORK_INSTRUCTION_TEXT_MAX_CHARS`` once trimmed; the text is for an agent, so the plain-text rules
for people do not apply to it. A breach, or a field the mode does not take, is ``422
work_instruction_invalid`` naming each field and rule. The parsing and the checks are pure; the
service reaches the board only through the board unit of work.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, TypedDict
from uuid import uuid4

from pydantic import JsonValue

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import ValidationFailure
from ..db.generated.board import LoopsRow
from ..repositories.board import BoardUnitOfWork
from ..schemas.work_instructions import WORK_INSTRUCTION_MODES, WorkInstructionMode
from .activity import activity_entry
from .lists import BoardChecks
from .loops_rules import ensure_writable, require_loop

DEFAULT_WORK_INSTRUCTION: Final = (
    "Work on a branch of this Loop's own: build and commit there as far as you can, and do not "
    "merge it, push it or deploy it. Then go on with the other Loops that have Tickets assigned "
    "to you, each on a branch of its own."
)
"""The work instruction of a Loop whose person has not chosen one."""

WORK_INSTRUCTION_RULE: Final = (
    "read_loop gives the Loop's work instruction (work_instruction), which says how far your work "
    "goes in the repository: a branch, a merge, a push, a deploy. Keep within it. When no person "
    "wrote one, the default holds (is_default true); a person writes it, never a key. The stop "
    "list still stops what it names, whatever the work instruction says."
)
"""The work instruction as the MCP instructions give it, word for word, after the obstacle
rule."""

WORK_INSTRUCTION_NAME_MAX_CHARS: Final = 60
WORK_INSTRUCTION_TEXT_MAX_CHARS: Final = 1000
WORK_INSTRUCTION_INVALID: Final = "work_instruction_invalid"
WORK_INSTRUCTION_MAX_ERRORS: Final = 20
"""A refusal lists at most this many messages; the count says how many there were."""


class WorkInstruction(TypedDict):
    """A Loop's work instruction as the API answers it: ``name`` only for ``custom``, and
    ``is_default`` while no person has chosen one."""

    mode: WorkInstructionMode
    name: str | None
    text: str
    is_default: bool


class WorkInstructionView(WorkInstruction):
    """The instruction as the REST answer gives a person: ``default_text`` is always the default's
    text, whatever the Loop holds, so the person who writes a text for the Loop alone sees what it
    replaces. ``read_loop`` gives an agent the instruction alone."""

    default_text: str


class WorkInstructionProblemEntry(TypedDict):
    field: str
    rule: str


@dataclass(frozen=True, slots=True)
class WorkInstructionProblem:
    """One thing a work instruction got wrong: the field (``mode``, ``name``, ``text``), the rule
    (``unknown``, ``missing``, ``not_allowed``, ``chars``, ``lines``) and the sentence a writer
    reads."""

    field: str
    rule: str
    message: str

    def entry(self) -> WorkInstructionProblemEntry:
        return {"field": self.field, "rule": self.rule}


# --- pure: reading and checking ------------------------------------------------------------------


def default_work_instruction() -> WorkInstruction:
    return {"mode": "default", "name": None, "text": DEFAULT_WORK_INSTRUCTION, "is_default": True}


def parse_work_instruction(raw: str | None) -> WorkInstruction:
    """The instruction ``loops.work_instruction_json`` stores: NULL is the default. A value that is
    not one of the two stored shapes, which only a hand-edited database can hold, reads as the
    default too."""
    if raw is None:
        return default_work_instruction()
    try:
        value: JsonValue = json.loads(raw)
    except ValueError:
        return default_work_instruction()
    if not isinstance(value, dict):
        return default_work_instruction()
    mode = value.get("mode")
    text = value.get("text")
    name = value.get("name")
    if not isinstance(text, str):
        return default_work_instruction()
    if mode == "custom" and isinstance(name, str):
        return {"mode": "custom", "name": name, "text": text, "is_default": False}
    if mode == "temporary":
        return {"mode": "temporary", "name": None, "text": text, "is_default": False}
    return default_work_instruction()


def loop_work_instruction(loop: LoopsRow) -> WorkInstruction:
    return parse_work_instruction(loop.work_instruction_json)


def work_instruction_view(instruction: WorkInstruction) -> WorkInstructionView:
    """``instruction`` with the default's text beside it."""
    return {
        "mode": instruction["mode"],
        "name": instruction["name"],
        "text": instruction["text"],
        "is_default": instruction["is_default"],
        "default_text": DEFAULT_WORK_INSTRUCTION,
    }


def stored_work_instruction(instruction: WorkInstruction) -> str | None:
    """What ``loops.work_instruction_json`` stores for ``instruction``: NULL for the default."""
    if instruction["mode"] == "custom":
        return json.dumps(
            {"mode": "custom", "name": instruction["name"], "text": instruction["text"]}
        )
    if instruction["mode"] == "temporary":
        return json.dumps({"mode": "temporary", "text": instruction["text"]})
    return None


def name_problems(name: str) -> list[WorkInstructionProblem]:
    """Why ``name`` is not a saved instruction's name, judged as it reads once trimmed."""
    trimmed = name.strip()
    if not trimmed:
        return [WorkInstructionProblem("name", "missing", "name: empty. Give it a short name.")]
    problems: list[WorkInstructionProblem] = []
    if "\n" in trimmed or "\r" in trimmed:
        problems.append(WorkInstructionProblem("name", "lines", "name: more than one line."))
    if len(trimmed) > WORK_INSTRUCTION_NAME_MAX_CHARS:
        problems.append(
            WorkInstructionProblem(
                "name",
                "chars",
                f"name: {len(trimmed)} characters, at most {WORK_INSTRUCTION_NAME_MAX_CHARS}.",
            )
        )
    return problems


def text_problems(text: str) -> list[WorkInstructionProblem]:
    """Why ``text`` is not a work instruction's text, judged as it reads once trimmed."""
    trimmed = text.strip()
    if not trimmed:
        return [
            WorkInstructionProblem(
                "text", "missing", "text: empty. Say how far the work goes in the repository."
            )
        ]
    if len(trimmed) > WORK_INSTRUCTION_TEXT_MAX_CHARS:
        return [
            WorkInstructionProblem(
                "text",
                "chars",
                f"text: {len(trimmed)} characters, at most {WORK_INSTRUCTION_TEXT_MAX_CHARS}.",
            )
        ]
    return []


def work_instruction_problems(
    mode: str, name: str | None, text: str | None
) -> list[WorkInstructionProblem]:
    """Every problem of a Loop's instruction in ``mode``: ``default`` takes neither a name nor a
    text, ``custom`` takes both and ``temporary`` only a text."""
    if mode not in WORK_INSTRUCTION_MODES:
        allowed = ", ".join(WORK_INSTRUCTION_MODES)
        return [WorkInstructionProblem("mode", "unknown", f"mode: {mode!r}, one of {allowed}.")]
    problems: list[WorkInstructionProblem] = []
    takes_name = mode == "custom"
    takes_text = mode != "default"
    if name is not None and not takes_name:
        problems.append(
            WorkInstructionProblem("name", "not_allowed", f"name: the mode {mode} takes no name.")
        )
    if text is not None and not takes_text:
        problems.append(
            WorkInstructionProblem("text", "not_allowed", f"text: the mode {mode} takes no text.")
        )
    if takes_name:
        if name is None:
            message = "name: missing. The mode custom needs it."
            problems.append(WorkInstructionProblem("name", "missing", message))
        else:
            problems.extend(name_problems(name))
    if takes_text:
        if text is None:
            message = f"text: missing. The mode {mode} needs it."
            problems.append(WorkInstructionProblem("text", "missing", message))
        else:
            problems.extend(text_problems(text))
    return problems


class WorkInstructionRefusal(ValidationFailure):
    """``422 work_instruction_invalid``: every message (at most ``WORK_INSTRUCTION_MAX_ERRORS``) in
    the details' ``errors``, the structured problems in ``fields`` and their count."""

    def __init__(self, problems: Sequence[WorkInstructionProblem]) -> None:
        self.problems = tuple(problems)
        messages = [problem.message for problem in self.problems]
        shown = messages[:WORK_INSTRUCTION_MAX_ERRORS]
        super().__init__(
            "The work instruction does not keep its rules: " + " ".join(shown[:5]),
            code=WORK_INSTRUCTION_INVALID,
            details={
                "errors": shown,
                "error_count": len(messages),
                "fields": [
                    dict(problem.entry())
                    for problem in self.problems[:WORK_INSTRUCTION_MAX_ERRORS]
                ],
            },
        )


def checked_work_instruction(mode: str, name: str | None, text: str | None) -> WorkInstruction:
    """The instruction with its name and text trimmed, or ``WorkInstructionRefusal``."""
    problems = work_instruction_problems(mode, name, text)
    if problems:
        raise WorkInstructionRefusal(problems)
    if mode == "custom" and name is not None and text is not None:
        return {"mode": "custom", "name": name.strip(), "text": text.strip(), "is_default": False}
    if mode == "temporary" and text is not None:
        return {"mode": "temporary", "name": None, "text": text.strip(), "is_default": False}
    return default_work_instruction()


# --- the service ---------------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid4())


class LoopWorkInstructionService:
    def __init__(
        self,
        boards: BoardChecks,
        store: BoardUnitOfWork,
        *,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
    ) -> None:
        self.boards = boards
        self.store = store
        self._clock = clock
        self._new_id = new_id

    def read(self, actor: ActorContext, board_id: str, loop_id: str) -> WorkInstructionView:
        actor.require("loops:read")
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return work_instruction_view(loop_work_instruction(require_loop(repos, loop_id)))

    def write(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        mode: str,
        *,
        name: str | None = None,
        text: str | None = None,
    ) -> WorkInstructionView:
        """The person's choice replaces the Loop's; choosing what it already holds changes
        nothing. ``default`` stores NULL. The activity entry names the mode, never the text."""
        actor.require_human("Writing the work instruction")
        actor.require("loops:write")
        chosen = checked_work_instruction(mode, name, text)
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            before = loop_work_instruction(loop)
            if before == chosen:
                return work_instruction_view(before)
            now = iso_utc(self._clock())
            repos.loops.set_work_instruction(loop_id, stored_work_instruction(chosen), now=now)
            repos.activity.add(
                activity_entry(
                    actor,
                    action="loop.work_instruction_changed",
                    entity_type="loop",
                    entity_id=loop_id,
                    changes={"mode": chosen["mode"], "before_mode": before["mode"]},
                    entry_id=self._new_id(),
                    timestamp=now,
                )
            )
        return work_instruction_view(chosen)


__all__ = [
    "DEFAULT_WORK_INSTRUCTION",
    "WORK_INSTRUCTION_INVALID",
    "WORK_INSTRUCTION_MAX_ERRORS",
    "WORK_INSTRUCTION_NAME_MAX_CHARS",
    "WORK_INSTRUCTION_RULE",
    "WORK_INSTRUCTION_TEXT_MAX_CHARS",
    "LoopWorkInstructionService",
    "WorkInstruction",
    "WorkInstructionProblem",
    "WorkInstructionRefusal",
    "WorkInstructionView",
    "checked_work_instruction",
    "default_work_instruction",
    "loop_work_instruction",
    "name_problems",
    "parse_work_instruction",
    "stored_work_instruction",
    "text_problems",
    "work_instruction_problems",
    "work_instruction_view",
]
