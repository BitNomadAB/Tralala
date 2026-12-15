"""A board's reference material on the fake repository: what ``current`` and ``pending`` answer,
and the keys and checks of revision 0031 the fake holds as the database does."""

from __future__ import annotations

import pytest

from app.db.generated.board import BoardReferenceRevisionsRow
from app.repositories.board_reference import ReferenceStatus
from tests.unit.fakes.board import BoardState, FakeBoardRepositories, discussion_row
from tests.unit.fakes.registry import ConstraintError

NOW = "2026-12-14T10:00:00Z"


def revision(number: int, status: str, *, content: str = "") -> BoardReferenceRevisionsRow:
    return BoardReferenceRevisionsRow(
        id=f"rev-{number}",
        revision_number=number,
        content=content or f"Text {number}",
        content_hash=f"hash-{number}",
        status=status,
        author_actor_id="actor-1",
        author_type="user",
        author_name="Ada",
        decided_by_actor_id=None,
        decided_by_name=None,
        decided_at=NOW if status == "rejected" else None,
        created_at=NOW,
        base_revision_id=None,
    )


def repos(*rows: BoardReferenceRevisionsRow) -> FakeBoardRepositories:
    state = BoardState()
    state.reference = list(rows)
    return FakeBoardRepositories(state)


def test_a_board_without_material_has_no_current_or_pending_revision() -> None:
    reference = repos().reference
    assert reference.current() is None
    assert reference.pending() is None
    assert reference.latest_number() == 0


def test_current_is_the_current_revision_and_pending_the_open_proposal() -> None:
    reference = repos(
        revision(1, "superseded"),
        revision(2, "current"),
        revision(3, "rejected"),
        revision(4, "superseded"),
        revision(5, "proposed"),
    ).reference
    current = reference.current()
    pending = reference.pending()
    assert current is not None and current.id == "rev-2"
    assert pending is not None and pending.id == "rev-5"
    assert reference.latest_number() == 5


def test_after_a_supersede_and_an_approval_current_is_the_newest_current() -> None:
    reference = repos(revision(1, "current"), revision(2, "proposed")).reference
    reference.set_status("rev-1", ReferenceStatus(status="superseded"))
    reference.set_status(
        "rev-2",
        ReferenceStatus(
            status="current", decided_by_actor_id="actor-1", decided_by_name="Ada", decided_at=NOW
        ),
    )
    current = reference.current()
    assert current is not None and current.id == "rev-2" and current.decided_by_name == "Ada"
    assert reference.pending() is None


def test_a_second_current_or_proposed_revision_is_refused_as_the_partial_index_does() -> None:
    reference = repos(revision(1, "current"), revision(2, "proposed")).reference
    with pytest.raises(ConstraintError):
        reference.add(revision(3, "current"))
    with pytest.raises(ConstraintError):
        reference.add(revision(3, "proposed"))
    with pytest.raises(ConstraintError):
        reference.add(revision(2, "superseded").__replace__(id="rev-x"))


def test_the_checks_refuse_a_long_text_a_decided_proposal_and_an_undecided_rejection() -> None:
    reference = repos().reference
    with pytest.raises(ConstraintError):
        reference.add(revision(1, "current", content="x" * 20_001))
    with pytest.raises(ConstraintError):
        reference.add(revision(1, "proposed").__replace__(decided_at=NOW))
    with pytest.raises(ConstraintError):
        reference.add(revision(1, "rejected").__replace__(decided_at=None))


def test_a_thread_keeps_the_revision_it_was_opened_with() -> None:
    state = BoardState()
    state.reference = [revision(1, "current")]
    state.discussions = {"thread-1": discussion_row("thread-1", card_id=None)}
    reference = FakeBoardRepositories(state).reference
    assert reference.for_discussion("thread-1") is None
    reference.capture("thread-1", "rev-1", NOW)
    found = reference.for_discussion("thread-1")
    assert found is not None and found.id == "rev-1"
    with pytest.raises(ConstraintError):
        reference.capture("thread-1", "rev-1", NOW)
    with pytest.raises(ConstraintError):
        reference.capture("thread-2", "rev-1", NOW)
