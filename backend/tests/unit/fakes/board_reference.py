"""``BoardReferenceRepository`` over a ``BoardState``: the revisions in insertion order and the
revision each thread was opened with, with the keys and checks of ``board_reference_revisions`` and
``discussion_reference`` (revisions 0031 and 0033) enforced as the database would."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.db.generated.board import BoardReferenceRevisionsRow, DiscussionReferenceRow
from app.repositories.board_reference import ReferenceStatus
from tests.unit.fakes.registry import ConstraintError

if TYPE_CHECKING:
    from tests.unit.fakes.board import BoardState

_STATUSES = ("current", "proposed", "rejected", "superseded")
_SINGLE = ("current", "proposed")


def _check(row: BoardReferenceRevisionsRow, others: list[BoardReferenceRevisionsRow]) -> None:
    """The CHECK constraints, the unique number and the two partial unique indexes."""
    if row.status not in _STATUSES:
        raise ConstraintError(f"board_reference_revisions.status {row.status!r}")
    if row.revision_number < 1:
        raise ConstraintError("board_reference_revisions.revision_number is at least 1")
    if len(row.content) > 20_000:
        raise ConstraintError("board_reference_revisions.content is too long")
    if row.status == "proposed" and row.decided_at is not None:
        raise ConstraintError("board_reference_revisions: an open proposal carries no decision")
    if row.status == "rejected" and row.decided_at is None:
        raise ConstraintError("board_reference_revisions: a rejection says when it was decided")
    for other in others:
        if other.id == row.id:
            continue
        if other.revision_number == row.revision_number:
            raise ConstraintError("board_reference_revisions.revision_number is unique")
        if row.status in _SINGLE and other.status == row.status:
            raise ConstraintError(f"board_reference_revisions: a second {row.status!r} revision")


class FakeBoardReferenceRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def _newest(self, status: str) -> BoardReferenceRevisionsRow | None:
        rows = [row for row in self._state.reference if row.status == status]
        return max(rows, key=lambda row: row.revision_number, default=None)

    def current(self) -> BoardReferenceRevisionsRow | None:
        return self._newest("current")

    def pending(self) -> BoardReferenceRevisionsRow | None:
        return self._newest("proposed")

    def get(self, revision_id: str) -> BoardReferenceRevisionsRow | None:
        return next((row for row in self._state.reference if row.id == revision_id), None)

    def latest_number(self) -> int:
        return max((row.revision_number for row in self._state.reference), default=0)

    def add(self, row: BoardReferenceRevisionsRow) -> None:
        if any(other.id == row.id for other in self._state.reference):
            raise ConstraintError(f"board_reference_revisions {row.id} exists")
        _check(row, self._state.reference)
        if row.base_revision_id is not None and self.get(row.base_revision_id) is None:
            # fk_board_reference_revisions_base (revision 0033).
            raise ConstraintError(f"board_reference_revisions: no base {row.base_revision_id}")
        self._state.reference.append(row)

    def set_status(self, revision_id: str, change: ReferenceStatus) -> None:
        rows = self._state.reference
        index = next((i for i, row in enumerate(rows) if row.id == revision_id), None)
        if index is None:
            return
        changed = rows[index].__replace__(
            status=change.status,
            decided_by_actor_id=change.decided_by_actor_id,
            decided_by_name=change.decided_by_name,
            decided_at=change.decided_at,
        )
        _check(changed, rows)
        rows[index] = changed

    def for_discussion(self, discussion_id: str) -> BoardReferenceRevisionsRow | None:
        link = self._state.discussion_reference.get(discussion_id)
        return None if link is None else self.get(link.reference_revision_id)

    def capture(self, discussion_id: str, revision_id: str, captured_at: str) -> None:
        if discussion_id in self._state.discussion_reference:
            raise ConstraintError(f"discussion_reference {discussion_id} exists")
        if discussion_id not in self._state.discussions:
            raise ConstraintError(f"discussion_reference: no thread {discussion_id}")
        if self.get(revision_id) is None:
            raise ConstraintError(f"discussion_reference: no revision {revision_id}")
        self._state.discussion_reference[discussion_id] = DiscussionReferenceRow(
            discussion_id=discussion_id,
            reference_revision_id=revision_id,
            captured_at=captured_at,
        )
