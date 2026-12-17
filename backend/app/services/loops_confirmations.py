"""Confirming a person's Tickets: the Ticket a single confirmation is for and, in bulk, what a
decision names, the open Tickets it covers, why one is left blocked and what the bulk records."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.context import ActorContext
from ..core.errors import Conflict, NotFound, ValidationFailure, VersionConflict
from ..db.generated.board import CardsRow
from ..repositories.board import BoardRepositories
from ..schemas.loop_plans import BulkHumanConfirmation
from .loops_rules import readiness_item
from .plan_views import Readiness, plan_blocks

TICKETS_CHANGED = "tickets_changed"


@dataclass(frozen=True, slots=True)
class Named:
    """The Tickets a decision names and the version of each as it was shown; None names every open
    one, or leaves the versions unchecked."""

    card_ids: set[str] | None
    versions: dict[str, int] | None


def named_ticket(card: CardsRow) -> dict[str, object]:
    """A Ticket as a bulk confirmation names it: enough for a person to recognise it."""
    return {"id": card.id, "ticket_key": card.ticket_key, "title": card.title}


def confirmable_ticket(
    repos: BoardRepositories, *, loop_id: str, card_id: str, version: int
) -> CardsRow:
    """The Loop's Ticket ``card_id`` as the person saw it (``version``), one only a person does."""
    card = repos.cards.get(card_id)
    if card is None or card.loop_id != loop_id:
        raise NotFound("Ticket not found")
    if card.version != version:
        raise VersionConflict(
            "Ticket was modified by another actor",
            details={
                "expected_version": version,
                "current_version": card.version,
            },
        )
    if card.required_actor != "human":
        raise ValidationFailure(
            "This Ticket does not require a human action",
            details={"ticket_id": card_id},
        )
    return card


def check_available(readiness: Readiness, card_id: str) -> None:
    """``409 ticket_blocked`` while the plan holds the Ticket up."""
    item = readiness_item(readiness, card_id)
    # Held up only by other unconfirmed human-only Tickets, it may be confirmed as any
    # Ticket awaiting confirmation may be completed (``plan_blocks``).
    if item is not None and plan_blocks(item):
        raise Conflict(
            "This human action is not available yet",
            code="ticket_blocked",
            details={"blockers": item["blockers"]},
        )


def what_is_named(actor: ActorContext, body: BulkHumanConfirmation) -> Named:
    """What the decision names. A decision through a Fasttrack key names both the Tickets and
    their versions, because the server cannot see what the person was shown."""
    named = None if body.card_ids is None else set(body.card_ids)
    if named is None and actor.through_fasttrack_key:
        raise ValidationFailure(
            "A decision through a Fasttrack key names the Tickets the person saw",
            details={"field": "card_ids"},
        )
    # The version of each named Ticket as it was shown. An id without one compares unequal
    # below, so a key cannot leave a Ticket's version out.
    shown = body.versions
    if shown is None and actor.through_fasttrack_key:
        raise ValidationFailure(
            "A decision through a Fasttrack key names the version of each Ticket the person "
            "saw",
            details={"field": "versions"},
        )
    if shown is not None and named is None:
        raise ValidationFailure(
            "versions belongs to the Tickets named in card_ids",
            details={"field": "card_ids"},
        )
    return Named(named, shown)


def open_human_tickets(repos: BoardRepositories, loop_id: str) -> list[CardsRow]:
    """The Loop's open, unarchived Tickets only a person can do; a QA task is never one."""
    return [
        card
        for card in repos.archive.tickets(loop_id)
        if card.required_actor == "human"
        and card.kind != "qa"
        and card.completed_at is None
        and card.archived_at is None
    ]


def only_named(
    candidates: list[CardsRow], named: set[str], shown: dict[str, int] | None
) -> tuple[list[CardsRow], list[dict[str, object]]]:
    """The candidates the decision names, and the open ones it leaves (``not_named``). An id that
    is no longer an open one, or a named Ticket whose version is another one now, refuses the
    whole call (``409 tickets_changed`` with the current list)."""
    gone = sorted(named - {card.id for card in candidates})
    if gone:
        raise Conflict(
            "The Tickets that wait for a person's confirmation have changed since "
            "you saw them",
            code=TICKETS_CHANGED,
            details={
                "not_open": gone,
                "open": [named_ticket(card) for card in candidates],
            },
        )
    # Every open one, named or not: what the person is shown when the call is refused.
    open_now = [named_ticket(card) for card in candidates]
    not_named = [named_ticket(card) for card in candidates if card.id not in named]
    candidates = [card for card in candidates if card.id in named]
    if shown is not None:
        changed = [card for card in candidates if shown.get(card.id) != card.version]
        if changed:
            raise Conflict(
                "A Ticket that waits for a person's confirmation has changed since "
                "you saw it",
                code=TICKETS_CHANGED,
                details={
                    "changed": [
                        {**named_ticket(card), "version": card.version} for card in changed
                    ],
                    "open": open_now,
                },
            )
    return candidates, not_named


def blocked_entry(card: CardsRow, readiness: Readiness) -> dict[str, object] | None:
    """Why the Ticket is left unconfirmed: it waits for input, or the plan blocks it; None when it
    may be confirmed."""
    if card.waiting_for != "nothing":
        return {
            "id": card.id,
            "ticket_key": card.ticket_key,
            "title": card.title,
            "reason": "waiting_for_input",
            "blockers": [
                {
                    "type": "wait",
                    "id": card.id,
                    "reason": card.waiting_reason or card.waiting_for,
                }
            ],
        }
    item = readiness_item(readiness, card.id)
    if item is not None and plan_blocks(item):
        return {
            "id": card.id,
            "ticket_key": card.ticket_key,
            "title": card.title,
            "reason": "ticket_blocked",
            "blockers": [dict(blocker) for blocker in item["blockers"]],
        }
    return None


def bulk_changes(confirmed: list[dict[str, object]]) -> dict[str, object]:
    """What the Loop's activity entry of a bulk confirmation records."""
    return {
        "count": len(confirmed),
        "ticket_keys": [str(entry["ticket_key"] or entry["id"]) for entry in confirmed],
    }
