"""Where a Ticket may move: a live column of its own Loop, and not while the key moving it owes a
report on another Ticket it took (``409 report_required``)."""

from __future__ import annotations

from ..core.context import ActorContext
from ..core.errors import Conflict, ValidationFailure
from ..db.generated.board import ListsRow
from ..repositories.board import BoardRepositories
from .cards_views import unreported_entry

REPORT_REQUIRED_CODE = "report_required"
# What counts as a report, in the words the refusal gives a key.
REPORT_MEANS = "A comment, a wait or a completion on the Ticket since you took it"


def owes_reports(actor: ActorContext) -> bool:
    """An issued key: not a person, and authenticated by a credential. An internal role agent is
    an agent too, but has none."""
    return not actor.is_user and actor.credential_id is not None


def move_target(repos: BoardRepositories, *, list_id: str, loop_id: str) -> ListsRow:
    """The column a Ticket of ``loop_id`` moves to: a live column of the same Loop."""
    target = repos.lists.get(list_id)
    if target is None or target.archived_at is not None:
        raise ValidationFailure(
            "Target list does not exist or is archived",
            details={"list_id": list_id},
        )
    if target.loop_id != loop_id:
        raise Conflict(
            "A Ticket cannot move to another Loop",
            code="loop_mismatch",
            details={"target_loop_id": target.loop_id},
        )
    return target


def require_reports(
    repos: BoardRepositories, actor: ActorContext, card_id: str, target: ListsRow
) -> None:
    """A key that took another Ticket and has not reported on it since is refused the move,
    ``409 report_required`` naming those Tickets.

    It runs in the move's own transaction, after its other checks and before anything is
    written, so the check and the move see the same board. The Ticket being moved is left out,
    so a key moves its own Ticket onward; a move to the Loop's first column puts work back and
    is never refused.
    """
    if not owes_reports(actor):
        return
    columns = repos.lists.for_loop(target.loop_id, include_archived=False)
    if columns and columns[0].id == target.id:
        return
    taken = repos.cards.unreported_by(actor.actor_id)
    owed = [ticket for ticket in taken if ticket.card.id != card_id]
    if owed:
        raise Conflict(
            "Report on the Tickets you took before you take another one",
            code=REPORT_REQUIRED_CODE,
            details={
                "tickets": [unreported_entry(ticket) for ticket in owed],
                "report": REPORT_MEANS,
            },
        )
