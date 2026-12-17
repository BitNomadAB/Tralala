"""Where a person takes a decision, as a worker tool answers it (``decision_link``), and a refusal
of a person's decision carrying that address; ``DECISION_LINK_RULE`` is the rule in one sentence."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Literal

from ..core.errors import ApiError
from ..core.identifiers import canonical_board_id
from .decision_links import Decision, decision_link

if TYPE_CHECKING:
    from .cards import CardEntry


# The address of a person's decision in one sentence: the MCP instructions, /llms/workflow.md and
# whoami's note on what only a person decides give it in these words.
DECISION_LINK_RULE: Final = (
    "An answer or a refusal that waits for a person carries decision_link, the address in "
    "Tralala where that person decides."
)


def tool_decision_link(
    decision: Decision,
    *,
    board_id: str,
    loop_id: str,
    card_id: str | None = None,
    public_url: str | None,
) -> str:
    """``decision_links.decision_link`` as a worker tool answers it.

    ``board_id`` is the board the call named, which the services have already resolved: they read
    the board's registry row by its canonical text (``BoardService.require_row``), so that text is
    the board's id, whichever way a UUID was written. ``loop_id`` and ``card_id`` are the ids of
    the rows the services read, never a key, so the path is built from ids alone. ``public_url``
    is ``Services.settings.public_url``: a handler never reads the environment or a request.
    """
    return decision_link(
        decision,
        board_id=canonical_board_id(board_id),
        loop_id=loop_id,
        card_id=card_id,
        public_url=public_url,
    )


def ticket_decision_link(
    card: CardEntry,
    decision: Literal["wait", "confirmation"],
    *,
    loop_read_only: bool,
    public_url: str | None,
) -> str | None:
    """Where a person takes ``decision`` on the Ticket while it waits for them: clearing its wait
    (``wait``) while it waits for something, confirming it (``confirmation``) while it is a
    person's task. None otherwise, and for a completed or archived Ticket or one in a Loop that is
    read-only, where nobody clears or confirms anything any more (its page offers neither)."""
    if card["completed_at"] or card["archived_at"] or loop_read_only:
        return None
    pending = (
        card["waiting_for"] != "nothing" if decision == "wait" else card["human_action_required"]
    )
    if not pending:
        return None
    return tool_decision_link(
        decision,
        board_id=card["board_id"],
        loop_id=card["loop_id"],
        card_id=card["id"],
        public_url=public_url,
    )


def refused_at(refusal: ApiError, link: str, where: str) -> ApiError:
    """``refusal`` as a worker tool answers a decision that is a person's: the same class, code
    and status, ``details.decision_link`` the address of that decision, and the message ending in
    ``where`` the person takes it, followed by the address."""
    return type(refusal)(
        f"{refusal.message.rstrip('. ')}. {where}: {link}",
        code=refusal.code,
        status_code=refusal.status_code,
        details={**(refusal.details or {}), "decision_link": link},
        retryable=refusal.retryable,
    )


__all__ = [
    "DECISION_LINK_RULE",
    "refused_at",
    "ticket_decision_link",
    "tool_decision_link",
]
