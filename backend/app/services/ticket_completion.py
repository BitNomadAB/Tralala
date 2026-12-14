"""Place a Ticket on explicit completion. Moving a card never decides its state."""

from __future__ import annotations

from collections.abc import Sequence

from ..core.errors import Conflict
from ..db.generated.board import CardsRow
from ..repositories.board import BoardRepositories
from ..repositories.cards import CardChanges
from .ordering import POSITION_GAP


def is_done_name(name: str) -> bool:
    """A column named Done (trimmed, any case): completion places a Ticket in a Loop's only such
    column, and work is never sent back from it."""
    return name.strip().casefold() == "done"


def is_review_name(name: str) -> bool:
    """A column named Review (trimmed, any case): the column a new Loop marks as its review column
    when it has exactly one such column (revision 0032 marked the existing Loops the same way)."""
    return name.strip().casefold() == "review"


def review_index(names: Sequence[str]) -> int | None:
    """Which of a new Loop's column names is its review column: the one named Review, and none
    when no column or several are."""
    found = [index for index, name in enumerate(names) if is_review_name(name)]
    return found[0] if len(found) == 1 else None


def require_delivery_card(card: CardsRow) -> None:
    if card.kind == "qa":
        raise Conflict(
            "Review QA in the Loop to decide this task.",
            code="qa_decision_required",
        )


def placement(repos: BoardRepositories, card: CardsRow, *, done: bool) -> CardChanges:
    """Only a unique active Done column has a conventional meaning. Keep custom layouts."""
    if card.archived_at is not None:
        return {}
    columns = repos.lists.for_loop(card.loop_id, include_archived=False)
    targets = [column for column in columns if is_done_name(column.name)]
    if len(targets) != 1:
        return {}
    target = targets[0]
    if not done:
        if card.list_id != target.id:
            return {}
        others = [column for column in columns if column.id != target.id]
        if not others:
            return {}
        target = next(
            (column for column in others if column.name.strip().casefold() == "in progress"),
            others[0],
        )
    if target.id == card.list_id:
        return {}
    return {
        "list_id": target.id,
        "position": repos.cards.highest_position(target.id) + POSITION_GAP,
    }


def resolve_return(repos: BoardRepositories, card_id: str, now: str) -> None:
    """The Ticket is completed again: its open return, if it has one, is closed at ``now``. Every
    completion path calls it (``cards_writes.apply_update`` and ``confirm_delivery``)."""
    repos.returns.resolve(card_id, now=now)


def confirm_delivery(repos: BoardRepositories, card: CardsRow, actor_id: str, now: str) -> None:
    require_delivery_card(card)
    changes = placement(repos, card, done=True)
    changes.update(
        completed_at=now,
        human_confirmed_at=now,
        human_confirmed_by_actor_id=actor_id,
        updated_at=now,
        version=card.version + 1,
    )
    repos.cards.update(card.id, changes)
    resolve_return(repos, card.id, now)
