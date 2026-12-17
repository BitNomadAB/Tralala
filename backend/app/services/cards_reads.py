"""Reading Tickets for an answer: a Loop's Tickets with their labels, counts, readiness, open return
and unreported take, and the board-wide list in which every row names its Loop."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..db.generated.board import CardsRow, LoopsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from .boards_status import BoardChecks
from .cards_views import BoardTicketEntry, CardEntry, card_entry, card_record
from .labels import label_entries
from .loops import is_read_only
from .plan_views import PlanViews, ReadinessItem
from .ticket_state import loop_closed


@dataclass(frozen=True, slots=True)
class AnsweredOn:
    """The board Tickets are answered for, and whether it is in use: a write has passed
    ``ensure_active`` before it answers, a read says it."""

    board_id: str
    board_active: bool = True


def ticket_entries(
    repos: BoardRepositories,
    plans: PlanViews,
    loop: LoopsRow,
    rows: Sequence[CardsRow],
    board: AnsweredOn,
) -> list[CardEntry]:
    """The Tickets as the API returns them."""
    ids = [row.id for row in rows]
    labels = repos.cards.labels(ids)
    counts = repos.cards.counts(ids)
    # One read for every listed card: when a key took each one and has not reported since.
    unreported = repos.cards.unreported_since(ids)
    # One read for every listed card: the open return of each that was sent back.
    returns = repos.returns.open_for_cards(ids)
    readiness: dict[str, ReadinessItem] = {}
    if loop.current_plan_id:
        for item in plans.readiness(repos, loop)["items"]:
            if item["card_id"]:
                readiness[item["card_id"]] = item
    closed = loop_closed(loop)
    # AGENTS.md rule 11b: a finished Loop's Tickets take no change, yet take a comment while
    # the board is in use (``ensure_ticket_writable``, ``ensure_ticket_commentable``).
    read_only = not board.board_active or is_read_only(loop)
    return [
        card_entry(
            board.board_id,
            row,
            labels[row.id],
            counts[row.id],
            readiness.get(row.id),
            loop_closed=closed,
            unreported_since=unreported[row.id],
            returned=returns.get(row.id),
            read_only=read_only,
            can_comment=board.board_active,
        )
        for row in rows
    ]


def board_tickets(
    boards: BoardChecks, store: BoardUnitOfWork, board_id: str, *, q: str | None, limit: int
) -> list[BoardTicketEntry]:
    """Explicit Board-level aggregate read; every row identifies its owning Loop."""
    boards.require_row(board_id)
    with store.reader(board_id) as repos:
        tickets = repos.cards.board_tickets(contains=q or None, limit=limit)
        ids = [ticket.card.id for ticket in tickets]
        labels = repos.cards.labels(ids)
        counts = repos.cards.counts(ids)
    return [
        {
            **card_record(ticket.card),
            "loop_key": ticket.loop_key,
            "loop_name": ticket.loop_name,
            "loop_stage": ticket.loop_stage,
            "board_id": board_id,
            "labels": label_entries(labels[ticket.card.id]),
            "checklist_total": counts[ticket.card.id].checklist_total,
            "checklist_completed": counts[ticket.card.id].checklist_completed,
            "comment_count": counts[ticket.card.id].comment_count,
        }
        for ticket in tickets
    ]
