"""Which discussion threads a reader reads: the condition each thread listing ends with and the
parameters it binds."""

from __future__ import annotations

from typing import Final

from ..discussions import ThreadReader

# Whether the reader reads the thread ``t`` (``ThreadReader.admits``): it is not private, the reader
# reads every private thread (``:everyone``), or the reader (``:reader``) takes part in it. Every
# statement that lists threads ends its condition on ``t`` with it.
READABLE: Final = (
    "t.deleted_at IS NULL AND (t.visibility != 'private' OR :everyone OR EXISTS (SELECT 1 FROM"
    " discussion_participants rp WHERE rp.discussion_id = t.id AND rp.participant_id = :reader))"
)


def reading(reader: ThreadReader) -> dict[str, object]:
    """The parameters ``READABLE`` binds for the reader."""
    return {"reader": reader.actor_id, "everyone": reader.everyone}
