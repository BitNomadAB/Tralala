"""The worker tools that write on a Ticket: ``create_ticket``, ``comment_ticket`` and
``complete_ticket``.

``create_ticket`` adds work a worker found while executing a Loop: outside the plan, keyed
``<LoopKey>-UNP-<nnn>``, never blocking readiness or completion (``CardService.create`` holds the
rule). A follow-up names the Ticket it came from, which gets a comment pointing at it. It may say
where the work is done, what it waits for (with a reason) and its area labels, by the names the
board has: an unknown label is refused with the names there are, never created. It may carry a face
for people (``why``, ``if_skipped``, ``pros``, ``cons``, ``steps`` with the summary): when any of
them is given the whole face is held to its template, and a problem is ``422 face_invalid``.

``create_ticket`` also adds a Ticket to a Loop without a plan, keyed the same way. There it is the
Loop's own work: the first one in a Loop with no plan, analysis or RoadMap puts the Loop under way
(``compute_stage``), and a person closes such a Loop in one decision, which names the Tickets still
open.

A comment goes on a Ticket whether it is done or not and whatever its Loop's state, completed,
archived or cancelled included, so a later Loop can point back at the work it replaced; only an
archived board refuses it (the service's rule, AGENTS.md rule 11b).

A Ticket is done when ``completed_at`` is set, never because it sits in a column named Done. The
tool completes it through ``CardService.update`` (the version read for the worker, one retry on a
version conflict) and comments the summary and the evidence. The comment is written whether or not
the Ticket can be completed: on a Ticket that is already done, and beside a refusal, so what the
worker did is on the Ticket either way. A completed, archived or cancelled Loop refuses the call
whole (``loop_read_only``, nothing written): it takes comments through ``comment_ticket``, never a
completion. An archived board refuses it too. The other refusals are the service's: a human-only
Ticket (the answer names who confirms it, and ``details.decision_link`` is the address of the
Ticket's page with its confirmation in focus), an unfinished prerequisite (``ticket_blocked`` with
the blockers), an open wait (``ticket_waiting``, which a person clears) and a Loop that is not
executing.

A Ticket held up only by human-only Tickets a person has not confirmed is no refusal: it is
completed and is then done, awaiting confirmation. The answer says so (``awaiting_confirmation``
true, the ``confirmations`` and a ``message`` naming them), and the mark goes once a person
confirms them.

``complete_ticket`` is typed on ``TicketCompleting``, the attributes of the composition root it
uses, so a unit test runs it with the real services on the typed fakes.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Protocol, TypeIs, get_args

from pydantic import ValidationError

from ..core.context import ActorContext
from ..core.errors import ApiError, Conflict, NotFound, ValidationFailure, VersionConflict
from ..schemas.cards import CardCreate, CardUpdate
from ..schemas.common import Priority
from ..schemas.subresources import CommentCreate
from .agent_tools_args import ToolArguments, ToolResult, required_text, seconds_since, text_or_none
from .agent_tools_decision_links import tool_decision_link
from .agent_tools_write import DEDUPE_WINDOW_SECONDS
from .ticket_face import FACE_FIELDS

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from ..core.config import Settings
    from .cards import CardEntry, CardService
    from .comments import CommentEntry, CommentService
    from .lists import ListEntry, ListService
    from .loops import LoopService

# The refusals a completion meets on a Ticket that still takes comments; any other error (a
# read-only Loop, an archived board, a missing Ticket) passes through and nothing is written.
REFUSALS = frozenset(
    {
        "human_action_required",
        "ticket_blocked",
        "ticket_waiting",
        "plan_change_required",
        "approval_required",
    }
)


class TicketCommenting(Protocol):
    """What ``comment_ticket`` uses of the composition root."""

    @property
    def card(self) -> CardService: ...

    @property
    def comment(self) -> CommentService: ...


class TicketCreating(TicketCommenting, Protocol):
    """What ``create_ticket`` uses of the composition root."""

    @property
    def list(self) -> ListService: ...


class TicketCompleting(TicketCommenting, Protocol):
    """What ``complete_ticket`` uses of the composition root."""

    @property
    def loop(self) -> LoopService: ...

    @property
    def settings(self) -> Settings: ...


def completion_comment(summary: str, evidence: list[str]) -> str:
    """The comment that records a completion: the summary, then the evidence as a list."""
    if not evidence:
        return summary
    return summary + "\n\n**Evidence**\n\n" + "\n".join(f"- {item}" for item in evidence)


def _evidence(args: ToolArguments) -> list[str]:
    value = args.get("evidence")
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValidationFailure(
            "evidence must be a list of strings", details={"argument": "evidence"}
        )
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _answer(
    services: TicketCompleting,
    board_id: str,
    card: CardEntry,
    comment: CommentEntry | None,
) -> ToolResult:
    loop = services.loop.get(board_id, loop_id=card["loop_id"])
    answer: ToolResult = {
        "ticket": {
            "id": card["id"],
            "key": card["ticket_key"],
            "completed_at": card["completed_at"],
            "version": card["version"],
            "awaiting_confirmation": card["awaiting_confirmation"],
            "confirmations": card["confirmations"],
        },
        "comment_id": comment["id"] if comment is not None else None,
        "loop": {"stage": loop["stage"], "progress": loop["progress"]},
    }
    if card["completed_at"] and card["awaiting_confirmation"]:
        answer["message"] = awaiting_message(card)
    return answer


def awaiting_message(card: CardEntry) -> str:
    """What a completion of a Ticket awaiting confirmation says: it is done, and which human-only
    Tickets a person has still to confirm."""
    keys = [entry["key"] for entry in card["confirmations"]]
    whom = "it" if len(keys) == 1 else "them"
    return (
        f"{card['ticket_key'] or 'This Ticket'} is done. A person's confirmation of "
        f"{', '.join(keys)} is still missing, so it shows as done, awaiting confirmation, until a "
        f"person confirms {whom}."
    )


def _recent(
    services: TicketCommenting, actor: ActorContext, board_id: str, *, card_id: str, content: str
) -> CommentEntry | None:
    """The same comment by the same actor within the dedupe window: this call is a retry."""
    for comment in services.comment.list(board_id, card_id=card_id):
        if (
            comment["actor_id"] == actor.actor_id
            and comment["content"] == content
            and seconds_since(comment["created_at"]) < DEDUPE_WINDOW_SECONDS
        ):
            return comment
    return None


def _refused(
    refusal: ApiError, card: CardEntry, comment: CommentEntry, *, public_url: str | None
) -> ApiError:
    """The service's refusal, saying the summary was kept as a comment; a human-only Ticket also
    says who confirms it, what they were asked to do and where: ``decision_link``, the Ticket's
    page with its confirmation in focus, the ids taken from the Ticket's row."""
    details: dict[str, object] = {**(refusal.details or {}), "comment_id": comment["id"]}
    message = f"{refusal.message}. Your summary is saved as a comment on the Ticket."
    if refusal.code == "human_action_required":
        who = card["assignee_name"] or "a person on the board"
        link = tool_decision_link(
            "confirmation",
            board_id=card["board_id"],
            loop_id=card["loop_id"],
            card_id=card["id"],
            public_url=public_url,
        )
        message = (
            f"{card['ticket_key'] or 'This Ticket'} is work for a person, and your summary is "
            f"saved as a comment on the Ticket. {who} confirms it on the Ticket's page: {link}"
        )
        details |= {
            "ticket_key": card["ticket_key"],
            "confirmed_by": card["assignee_name"],
            "human_instructions": card["human_instructions"],
            "decision_link": link,
        }
    return type(refusal)(message, code=refusal.code, details=details)


def comment_ticket(
    services: TicketCommenting, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("comments:write")
    board_id = required_text(args, "board_id")
    card_id = required_text(args, "card_id")
    for_ai = required_text(args, "for_ai")
    for_you = required_text(args, "for_you")
    # Resolving the Ticket proves it belongs to this board before anything is written.
    services.card.locate(board_id, card_id=card_id)
    existing = _recent(services, actor, board_id, card_id=card_id, content=for_ai)
    if existing is not None:
        return {
            "id": existing["id"],
            "actor": existing["actor_name"],
            "content": existing["content"],
            "for_ai": existing["content"],
            "for_you": existing["human_content"],
            "created_at": existing["created_at"],
            "deduplicated": True,
        }
    created = services.comment.create(
        actor,
        board_id,
        card_id=card_id,
        payload=CommentCreate(content=for_ai, human_content=for_you),
    )
    return {
        "id": created["id"],
        "actor": created["actor_name"],
        "content": created["content"],
        "for_ai": created["content"],
        "for_you": created["human_content"],
        "created_at": created["created_at"],
    }


def _is_priority(value: object) -> TypeIs[Priority]:
    return value in get_args(Priority)


def _priority(args: ToolArguments) -> Priority:
    value = args.get("priority") or "none"
    if _is_priority(value):
        return value
    raise ValidationFailure(
        "Unknown priority", details={"argument": "priority", "allowed": list(get_args(Priority))}
    )


def _retry_key(loop_id: str, title: str, description: str, *rest: object) -> str:
    """The idempotency key of a ``create_ticket`` call: the same Ticket asked for again by the
    same actor answers the first one instead of a second Ticket."""
    material = json.dumps([loop_id, title, description, *rest])
    return "create_ticket:" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:40]


def _labels(args: ToolArguments) -> list[str]:
    value = args.get("labels")
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValidationFailure("labels must be a list of names", details={"argument": "labels"})
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _face_arguments(args: ToolArguments) -> dict[str, object]:
    """The face fields the call gives, as they were given; the schema checks their types."""
    return {name: args[name] for name in FACE_FIELDS if args.get(name) is not None}


def _follow_up_origin(
    services: TicketCreating, board_id: str, origin_id: str | None
) -> CardEntry | None:
    """The Ticket a follow-up names, found on the board before anything is written; None when the
    call names none."""
    if origin_id is None:
        return None
    origin_loop, _ = services.card.locate(board_id, card_id=origin_id)
    return services.card.get(board_id, loop_id=origin_loop, card_id=origin_id)


def _loop_columns(services: TicketCreating, board_id: str, *, loop_id: str) -> list[ListEntry]:
    """The Loop's columns; a new Ticket goes into the first one, and a Loop without any is
    refused."""
    columns = services.list.list(board_id, loop_id=loop_id)
    if not columns:
        raise ValidationFailure("The Loop has no column to add a Ticket to")
    return columns


def _work_arguments(args: ToolArguments) -> dict[str, str]:
    """Where the work is done and what it waits for, with the defaults of a Ticket that says
    neither."""
    return {
        "workplace": text_or_none(args.get("workplace")) or "unknown",
        "waiting_for": text_or_none(args.get("waiting_for")) or "nothing",
        "waiting_reason": text_or_none(args.get("waiting_reason")) or "",
    }


def _card_payload(fields: dict[str, object]) -> CardCreate:
    """The new Ticket as the schema reads it; a schema error answers one ``loc: message`` part per
    error."""
    try:
        return CardCreate.model_validate(fields)
    except ValidationError as error:
        raise ValidationFailure(
            "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        ) from None


def _created_answer(card: CardEntry, column: str) -> ToolResult:
    """The Ticket ``create_ticket`` added, and whether it is outside the plan."""
    return {
        "ticket": {
            "id": card["id"],
            "key": card["ticket_key"],
            "title": card["title"],
            "column": column,
            "version": card["version"],
            "state": card["state"],
            "workplace": card["workplace"],
            "labels": [label["name"] for label in card["labels"]],
        },
        "unplanned": card["ticket_key"] is not None,
    }


def _note_follow_up(
    services: TicketCreating, actor: ActorContext, board_id: str, *, origin_id: str, note: str
) -> CommentEntry:
    """The comment on the Ticket a follow-up came from that points at the new one."""
    return services.comment.create(
        actor,
        board_id,
        card_id=origin_id,
        payload=CommentCreate(
            content=note,
            human_content="A follow-up Ticket was created for this work.",
        ),
    )


def create_ticket(
    services: TicketCreating, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("cards:write")
    actor.require("comments:write")
    board_id = required_text(args, "board_id")
    loop_id = required_text(args, "loop_id")
    title = required_text(args, "title")
    description = text_or_none(args.get("description")) or ""
    summary = text_or_none(args.get("summary")) or ""
    priority = _priority(args)
    origin_id = text_or_none(args.get("follow_up_of"))
    origin = _follow_up_origin(services, board_id, origin_id)
    if origin is not None:
        description = f"Follow-up of {origin['ticket_key'] or origin['title']}: {description}"
    columns = _loop_columns(services, board_id, loop_id=loop_id)
    work = _work_arguments(args)
    labels = _labels(args)
    face = _face_arguments(args)
    payload = _card_payload(
        {
            "list_id": columns[0]["id"],
            "title": title,
            "description": description,
            "summary": summary,
            "priority": priority,
            "labels": labels,
            **work,
            **face,
        }
    )
    created, replayed = services.card.create(
        actor,
        board_id,
        loop_id=loop_id,
        payload=payload,
        idempotency_key=_retry_key(
            loop_id, title, description, priority, origin_id or "", work, labels, face
        ),
        known_labels_only=True,
    )
    card = services.card.get(board_id, loop_id=loop_id, card_id=str(created["id"]))
    answer = _created_answer(card, columns[0]["name"])
    if origin is not None:
        note = f"Follow-up: {card['ticket_key'] or card['title']} - {card['title']}"
        kept = _recent(services, actor, board_id, card_id=origin["id"], content=note)
        if kept is None and not replayed:
            kept = _note_follow_up(services, actor, board_id, origin_id=origin["id"], note=note)
        answer["follow_up_of"] = {
            "id": origin["id"],
            "key": origin["ticket_key"],
            "comment_id": kept["id"] if kept is not None else None,
        }
    if replayed:
        answer["deduplicated"] = True
    return answer


def complete_ticket(
    services: TicketCompleting, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("cards:write")
    actor.require("comments:write")
    board_id = required_text(args, "board_id")
    card_id = required_text(args, "card_id")
    for_ai = required_text(args, "for_ai")
    for_you = required_text(args, "for_you")
    content = completion_comment(for_ai, _evidence(args))
    loop_id, _ = services.card.locate(board_id, card_id=card_id)
    if services.loop.read_only(board_id, loop_id=loop_id):
        # Such a Loop takes a comment but no completion, so the summary is not kept either.
        raise Conflict(
            "This Loop is read-only", code="loop_read_only", details={"card_id": card_id}
        )
    earlier = _recent(services, actor, board_id, card_id=card_id, content=content)

    def comment() -> CommentEntry:
        if earlier is not None:
            return earlier
        return services.comment.create(
            actor,
            board_id,
            card_id=card_id,
            payload=CommentCreate(content=content, human_content=for_you),
        )

    for attempt in range(2):
        card = services.card.get(board_id, loop_id=loop_id, card_id=card_id)
        if card["completed_at"]:
            # Done already: the summary is still worth keeping, once.
            mark = {"deduplicated": True} if earlier else {"already_completed": True}
            return _answer(services, board_id, card, comment()) | mark
        complete = CardUpdate(version=card["version"], completed=True)
        try:
            done = services.card.update(
                actor, board_id, loop_id=loop_id, card_id=card_id, payload=complete
            )
        except VersionConflict:
            if attempt:
                raise
            continue
        except ApiError as refusal:
            if refusal.code not in REFUSALS:
                raise
            raise _refused(
                refusal, card, comment(), public_url=services.settings.public_url
            ) from None
        return _answer(services, board_id, done, comment())
    raise NotFound("Ticket not found")  # pragma: no cover - the loop returns or raises


__all__ = [
    "REFUSALS",
    "TicketCommenting",
    "TicketCompleting",
    "TicketCreating",
    "awaiting_message",
    "comment_ticket",
    "complete_ticket",
    "completion_comment",
    "create_ticket",
]
