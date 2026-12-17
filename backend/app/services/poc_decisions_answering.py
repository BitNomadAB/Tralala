"""What answering POC decisions takes, in the service and in a Loop's close: the open records
a decision names, and how a key carried a person's answer."""

from __future__ import annotations

from collections.abc import Sequence

from ..core.context import ActorContext
from ..core.errors import Conflict
from ..db.generated.board import PocDecisionsRow

POC_DECISIONS_CHANGED = "poc_decisions_changed"


def named_open(
    open_rows: Sequence[PocDecisionsRow], named: Sequence[str], *, exactly: bool = False
) -> tuple[list[PocDecisionsRow], list[str]]:
    """The open records a decision names (``named``, record ids), in their order, and the keys of
    the open ones it leaves. A named id that is not among the open ones, or with ``exactly`` an
    open one that is not named, is ``409 poc_decisions_changed`` with the open records: the
    person decided on a list that is no longer the list."""
    wanted = set(named)
    open_ids = {row.id for row in open_rows}
    if wanted - open_ids or (exactly and open_ids - wanted):
        raise Conflict(
            "The open POC decisions have changed since you saw them",
            code=POC_DECISIONS_CHANGED,
            details={
                "not_open": sorted(wanted - open_ids),
                "open": [{"id": row.id, "key": row.key, "title": row.title} for row in open_rows],
            },
        )
    return (
        [row for row in open_rows if row.id in wanted],
        [row.key for row in open_rows if row.id not in wanted],
    )


def through_channel(actor: ActorContext) -> str | None:
    """How a key carried ``actor``'s answer (``editor_form`` or ``fasttrack_key``), or ``None``
    for a signed-in person in Tralala."""
    granted = actor.editor_decision
    return None if granted is None else granted.channel


def through_key_name(actor: ActorContext) -> str | None:
    """The name of the key ``actor``'s answer came through, or ``None`` for a signed-in person in
    Tralala."""
    granted = actor.editor_decision
    return None if granted is None else granted.key_name or "(unnamed)"
