"""Sending a Ticket's work back: a person's judgement that the work is not good enough.

A signed-in person sends a Ticket back from its Loop's review column (``lists.is_review``, revision
0032) with a reason (AGENTS.md rule 11a: every key is refused with ``403 human_action_required``,
whatever its scope, and no worker tool reaches this service). Only from there: a Ticket in another
column, in a column named Done, in a Loop with no marked review column, or archived is refused with
``409 ticket_not_in_review``. The path carries the Loop (``409 loop_mismatch``) and the request the
version the person saw (``409 version_conflict``); a completed, cancelled or archived Loop is
read-only (``409 loop_read_only``, rule 11b). The reason is the person's own words, required and at
most ``RETURN_REASON_MAX_CHARS`` characters (``422 return_reason_required``, ``422
return_reason_too_long``).

In one unit of work: a completed Ticket is reopened through the edit path every reopening takes
(``cards_writes.apply_update``, which clears its completion and a person's confirmation, supersedes
the Loop's open QA and clears its delivery approvals, and refreshes the Loop's stage); the Ticket
moves to the end of the Loop's first column; an earlier open return of it is closed; the return is
recorded (``ticket_returns``) and the reason is written as the person's comment on the Ticket.
Completing the Ticket again closes the return (``ticket_completion.resolve_return``, which every
completion path calls).

A return never touches the Ticket's wait: "not good enough" stays apart from "waits for something
outside", and the Ticket's state (ready, needs_input, blocked) is computed as before.

The service reaches the board only through the board unit of work and answers the Ticket as
``CardService.get`` does; the clock and the id source are arguments, so every rule runs in a unit
test on the fakes.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import Conflict, ValidationFailure
from ..db.generated.board import CardsRow, CommentsRow, ListsRow, TicketReturnsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..schemas.cards import CardUpdate
from .cards import CardEntry, CardService
from .cards_writes import (
    apply_update,
    card_position,
    check_version,
    log_card,
    require_writable,
    ticket_in_loop,
)
from .lists import BoardChecks
from .loops import require_loop
from .ticket_completion import is_done_name, require_delivery_card, resolve_return

RETURNING = "Returning a Ticket's work"
NOT_IN_REVIEW = "ticket_not_in_review"
REASON_REQUIRED = "return_reason_required"
REASON_TOO_LONG = "return_reason_too_long"
RETURN_REASON_MAX_CHARS = 2000


def return_comment(from_column: str, to_column: str, reason: str) -> str:
    """The comment a return writes on the Ticket, in the person's name."""
    return f"Sent back from {from_column} to {to_column}. Reason: {reason}"


def checked_reason(reason: str) -> str:
    """The reason without the whitespace around it; blank or too long is ``422``."""
    text = reason.strip()
    if not text:
        raise ValidationFailure(
            "Say why the work is sent back",
            code=REASON_REQUIRED,
            details={"argument": "reason"},
        )
    if len(text) > RETURN_REASON_MAX_CHARS:
        raise ValidationFailure(
            f"The reason holds at most {RETURN_REASON_MAX_CHARS} characters",
            code=REASON_TOO_LONG,
            details={
                "argument": "reason",
                "length": len(text),
                "max_characters": RETURN_REASON_MAX_CHARS,
            },
        )
    return text


def review_column_of(repos: BoardRepositories, card: CardsRow) -> ListsRow:
    """The Loop's review column, while the Ticket stands in it; ``409 ticket_not_in_review``
    otherwise (another column, a column named Done, no marked column, or an archived Ticket)."""
    review = repos.lists.review_column(card.loop_id)
    details: dict[str, object] = {
        "ticket_id": card.id,
        "ticket_key": card.ticket_key,
        "list_id": card.list_id,
        "review_list_id": None if review is None else review.id,
    }
    if review is None:
        raise Conflict(
            "This Loop has no review column, so its work cannot be sent back",
            code=NOT_IN_REVIEW,
            details=details,
        )
    if card.archived_at is not None or card.list_id != review.id or is_done_name(review.name):
        raise Conflict(
            f"Work is sent back only from the review column {review.name}",
            code=NOT_IN_REVIEW,
            details=details,
        )
    return review


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid4())


class TicketReturnService:
    def __init__(
        self,
        boards: BoardChecks,
        store: BoardUnitOfWork,
        tickets: CardService,
        *,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
    ) -> None:
        self.boards = boards
        self.store = store
        self.tickets = tickets
        self._clock = clock
        self._new_id = new_id

    def _now(self) -> str:
        return iso_utc(self._clock())

    def return_ticket(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        card_id: str,
        *,
        version: int,
        reason: str,
    ) -> CardEntry:
        """A person sends the Ticket in the review column back to the Loop's first column with
        ``reason``; a completed Ticket is reopened."""
        actor.require_human(RETURNING)
        actor.require("cards:write")
        text = checked_reason(reason)
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            require_writable(loop)
            card = ticket_in_loop(repos, loop_id, card_id)
            check_version(card, version)
            require_delivery_card(card)
            review = review_column_of(repos, card)
            first = repos.lists.for_loop(loop_id, include_archived=False)[0]
            reopened = card.completed_at is not None
            if reopened:
                # The path every reopening takes: completion and confirmation cleared, the Loop's
                # open QA superseded and its delivery approvals cleared, the stage refreshed.
                apply_update(
                    repos,
                    actor,
                    loop,
                    card,
                    CardUpdate(version=card.version, completed=False),
                    accounts=self.tickets.accounts,
                    new_id=self._new_id,
                    now=self._now,
                )
            now = self._now()
            position = card_position(repos, first.id, None, exclude=card.id)
            repos.cards.move(card.id, first.id, position, now=now)
            # A Ticket sent back again before it was completed closes its earlier return.
            resolve_return(repos, card.id, now)
            return_id = self._new_id()
            repos.returns.add(
                TicketReturnsRow(
                    id=return_id,
                    card_id=card.id,
                    loop_id=loop_id,
                    from_list_id=review.id,
                    reason=text,
                    actor_id=actor.actor_id,
                    actor_name=actor.actor_name or actor.actor_id,
                    created_at=now,
                    resolved_at=None,
                )
            )
            comment_id = self._new_id()
            repos.comments.add(
                CommentsRow(
                    id=comment_id,
                    card_id=card.id,
                    actor_id=actor.actor_id,
                    content=return_comment(review.name, first.name, text),
                    created_at=now,
                    updated_at=now,
                    human_content=None,
                )
            )
            log_card(
                repos,
                actor,
                "card.returned",
                card.id,
                {
                    "return_id": return_id,
                    "comment_id": comment_id,
                    "from_list_id": review.id,
                    "to_list_id": first.id,
                    "reopened": reopened,
                },
                new_id=self._new_id,
                now=self._now,
            )
        return self.tickets.get(board_id, loop_id, card_id)


__all__ = [
    "NOT_IN_REVIEW",
    "REASON_REQUIRED",
    "REASON_TOO_LONG",
    "RETURNING",
    "RETURN_REASON_MAX_CHARS",
    "TicketReturnService",
    "checked_reason",
    "return_comment",
    "review_column_of",
]
