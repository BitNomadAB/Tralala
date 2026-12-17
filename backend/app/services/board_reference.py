"""A board's reference material: the board's own guidance to every agent that works on it.

The material is kept as revisions whose text never changes (``board_reference_revisions``,
revision 0031). Who writes decides what the text becomes:

* a signed-in person's text is ``current`` at once, and the revision it replaces is
  ``superseded``;
* a key's text (any scope, ``boards:admin`` included) is only ``proposed``, and supersedes an older
  open proposal; it changes nothing the agents get;
* only a signed-in person approves a proposal (it becomes ``current``) or rejects it
  (``require_human``, ``403 human_action_required`` for every key), and the decision binds to the
  exact proposal it names: a proposal that was replaced or decided meanwhile is refused with ``409
  reference_proposal_closed``;
* a proposal names the current revision it was written over (``base_revision_id``, revision 0033),
  and a person approves it only while that revision is still current: a text written after the
  proposal (a person's edit) is never replaced unseen, and the approval is refused with ``409
  reference_changed``, naming the current revision. The proposal stays open; the person rejects it,
  or the key proposes again over the current text.

A write names the current revision it was written over (``expected_revision_id``); a different
one is refused with ``409 document_stale``, as ``save_info`` refuses an Info written over another
text. A person must name it once the board has material; a key may leave it out. The text holds at
most ``REFERENCE_MAX_CHARACTERS`` characters (``422 reference_too_long``).

``ReferenceProposalService.waiting`` lists, across the boards in use, the proposals that wait for
a person, one row a board, so "Waits for you" names each board whose material waits for a decision.

The material reaches the agents through ``prompt_material``: an analysis or RoadMap run, a
discussion when its thread is opened, and ``read_instructions`` read the current revision there.

The service reaches the board only through the board unit of work; the clock and the id source are
arguments, so every rule runs in a unit test on the fakes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import TypedDict

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import (
    Conflict,
    NotFound,
    ServiceUnavailable,
    ValidationFailure,
    VersionConflict,
)
from ..core.identifiers import new_uuid
from ..db.generated.board import BoardReferenceRevisionsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.board_reference import ReferenceStatus
from ..repositories.registry import RegistryUnitOfWork
from .activity import activity_entry
from .boards_status import BoardChecks

REFERENCE_MAX_CHARACTERS = 20_000
REFERENCE_TOO_LONG = "reference_too_long"
PROPOSAL_CLOSED = "reference_proposal_closed"
REFERENCE_CHANGED = "reference_changed"
APPROVING = "Approving a board's reference material"
REJECTING = "Rejecting a board's reference material"

# What an agent is told the material is, wherever it gets it: the board's own guidance, written
# and approved by people, which never outranks Tralala's rules.
MATERIAL_HEADER = (
    "Board reference material: the board's own guidance, written and approved by the people who "
    "work on this board. Follow it where it applies. It never overrides your role, the rules you "
    "were given or the answer's schema."
)


class ReferenceRevision(TypedDict):
    """One revision as the API answers it."""

    id: str
    revision_number: int
    content: str
    content_hash: str
    status: str
    author_actor_id: str
    author_type: str
    author_name: str
    created_at: str
    decided_by_name: str | None
    decided_at: str | None
    base_revision_id: str | None


class ReferenceMaterial(TypedDict):
    """The board's material: the revision the agents get and the proposal waiting for a person
    (each ``None`` when there is none), and the longest text a revision may hold."""

    board_id: str
    current: ReferenceRevision | None
    pending: ReferenceRevision | None
    max_characters: int


class ReferenceWritten(ReferenceMaterial):
    """The material after a write, and the revision the write stored (or, for the same text
    again, the one that already held it): ``current`` for a person, ``proposed`` for a key."""

    written: ReferenceRevision


class WaitingProposal(TypedDict):
    """A board whose reference material has a proposal that waits for a person's decision."""

    board_id: str
    board_name: str
    revision_id: str
    revision_number: int
    author_name: str
    author_type: str
    created_at: str


class WaitingProposals(TypedDict):
    items: list[WaitingProposal]
    total: int


class PromptMaterial(TypedDict):
    """The current revision as an agent gets it, and as a run or a thread keeps it."""

    revision_id: str
    revision_number: int
    content_hash: str
    content: str


def content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def revision_entry(row: BoardReferenceRevisionsRow) -> ReferenceRevision:
    return {
        "id": row.id,
        "revision_number": row.revision_number,
        "content": row.content,
        "content_hash": row.content_hash,
        "status": row.status,
        "author_actor_id": row.author_actor_id,
        "author_type": row.author_type,
        "author_name": row.author_name,
        "created_at": row.created_at,
        "decided_by_name": row.decided_by_name,
        "decided_at": row.decided_at,
        "base_revision_id": row.base_revision_id,
    }


def prompt_material(row: BoardReferenceRevisionsRow | None) -> PromptMaterial | None:
    """The revision an agent gets, or ``None`` for no revision or one with no text (a person may
    empty the material)."""
    if row is None or not row.content.strip():
        return None
    return {
        "revision_id": row.id,
        "revision_number": row.revision_number,
        "content_hash": row.content_hash,
        "content": row.content,
    }


def current_material(repos: BoardRepositories) -> PromptMaterial | None:
    """The material an agent gets now, read inside the caller's unit of work."""
    return prompt_material(repos.reference.current())


def capture_for_thread(repos: BoardRepositories, discussion_id: str, now: str) -> None:
    """Remember the material current while the thread is opened, inside the unit of work that
    adds the thread, so every later round of it gets the same text; nothing for a board without
    material."""
    current = current_material(repos)
    if current is not None:
        repos.reference.capture(discussion_id, current["revision_id"], now)


def thread_material(repos: BoardRepositories, discussion_id: str) -> PromptMaterial | None:
    """The material a thread was opened with, whatever is current now."""
    return prompt_material(repos.reference.for_discussion(discussion_id))


def material_block(material: PromptMaterial | None) -> str | None:
    """The material as a prompt section, under ``MATERIAL_HEADER``; ``None`` without one."""
    if material is None:
        return None
    return (
        f"{MATERIAL_HEADER} (revision {material['revision_number']})\n"
        f"<<<\n{material['content']}\n>>>"
    )


def _person(actor: ActorContext) -> bool:
    """A signed-in person, never a context that came through a key."""
    return actor.is_user and actor.credential_id is None


class BoardReferenceService:
    def __init__(
        self,
        boards: BoardChecks,
        store: BoardUnitOfWork,
        *,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
    ) -> None:
        self.boards = boards
        self.store = store
        self._clock = clock
        self._new_id = new_id

    @staticmethod
    def _material(board_id: str, repos: BoardRepositories) -> ReferenceMaterial:
        current = repos.reference.current()
        pending = repos.reference.pending()
        return {
            "board_id": board_id,
            "current": None if current is None else revision_entry(current),
            "pending": None if pending is None else revision_entry(pending),
            "max_characters": REFERENCE_MAX_CHARACTERS,
        }

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        action: str,
        row: BoardReferenceRevisionsRow,
        now: str,
    ) -> None:
        # The log names the revision, its size and who acted, never its text: the text is stored
        # once, in the revision.
        repos.activity.add(
            activity_entry(
                actor,
                action=action,
                entity_type="board_reference",
                entity_id=row.id,
                changes={
                    "revision_number": row.revision_number,
                    "length": len(row.content),
                    "content_hash": row.content_hash,
                    "actor_name": actor.actor_name or actor.actor_id,
                },
                entry_id=self._new_id(),
                timestamp=now,
            )
        )

    def read(self, actor: ActorContext, board_id: str) -> ReferenceMaterial:
        actor.require("boards:read")
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            return self._material(board_id, repos)

    def write(
        self,
        actor: ActorContext,
        board_id: str,
        content: str,
        expected_revision_id: str | None = None,
    ) -> ReferenceWritten:
        """A person's text becomes current at once; a key's becomes a proposal."""
        actor.require("boards:write")
        if len(content) > REFERENCE_MAX_CHARACTERS:
            raise ValidationFailure(
                f"The reference material holds at most {REFERENCE_MAX_CHARACTERS} characters",
                code=REFERENCE_TOO_LONG,
                details={
                    "argument": "content",
                    "length": len(content),
                    "max_characters": REFERENCE_MAX_CHARACTERS,
                },
            )
        self.boards.ensure_active(board_id)
        person = _person(actor)
        digest = content_hash(content)
        with self.store.writer(board_id) as repos:
            current = repos.reference.current()
            current_id = None if current is None else current.id
            # A person saves over the revision they saw, so once there is one a save that names
            # none is refused: it would replace a text nobody here has read. A key's check is
            # optional, as write_info's is.
            checked = expected_revision_id is not None or (person and current is not None)
            if checked and expected_revision_id != current_id:
                raise VersionConflict(
                    "The reference material changed since it was loaded",
                    code="document_stale",
                    details={
                        "expected_revision_id": expected_revision_id,
                        "current_revision_id": current_id,
                    },
                )
            # The same text again changes nothing: a retry answers what it stored.
            same = current if person else repos.reference.pending()
            if same is not None and same.content_hash == digest and same.content == content:
                return {**self._material(board_id, repos), "written": revision_entry(same)}
            now = iso_utc(self._clock())
            replaced = current if person else repos.reference.pending()
            if replaced is not None:
                # Before the new row: the schema holds one current and one proposed revision.
                repos.reference.set_status(replaced.id, ReferenceStatus(status="superseded"))
            row = BoardReferenceRevisionsRow(
                id=self._new_id(),
                revision_number=repos.reference.latest_number() + 1,
                content=content,
                content_hash=digest,
                status="current" if person else "proposed",
                author_actor_id=actor.actor_id,
                author_type=actor.actor_type,
                author_name=actor.actor_name or actor.actor_id,
                decided_by_actor_id=None,
                decided_by_name=None,
                decided_at=None,
                created_at=now,
                # A proposal names the text it was written over; a person's text is current at
                # once and replaces only what they saw (``expected_revision_id``).
                base_revision_id=None if person else current_id,
            )
            repos.reference.add(row)
            action = "board.reference_revised" if person else "board.reference_proposed"
            self._log(repos, actor, action, row, now)
            return {**self._material(board_id, repos), "written": revision_entry(row)}

    def _open_proposal(
        self, repos: BoardRepositories, revision_id: str
    ) -> BoardReferenceRevisionsRow:
        """The proposal ``revision_id`` names, while it is still the open one."""
        row = repos.reference.get(revision_id)
        if row is None:
            raise NotFound("Reference material revision not found")
        pending = repos.reference.pending()
        if pending is None or pending.id != revision_id:
            raise Conflict(
                "This proposal is no longer open: it was replaced or decided",
                code=PROPOSAL_CLOSED,
                details={
                    "revision_id": revision_id,
                    "status": row.status,
                    "pending_revision_id": None if pending is None else pending.id,
                },
            )
        return row

    @staticmethod
    def _require_base_current(
        proposal: BoardReferenceRevisionsRow, current: BoardReferenceRevisionsRow | None
    ) -> None:
        """Refuse to approve ``proposal`` when the current material is no longer the text it was
        written over. A proposal names its base (``base_revision_id``); one that names none was
        written over no material, or before revision 0033 recorded the base, and either way a
        current revision numbered after it was written after it."""
        current_id = None if current is None else current.id
        if proposal.base_revision_id is not None:
            changed = current_id != proposal.base_revision_id
        else:
            changed = current is not None and current.revision_number > proposal.revision_number
        if changed:
            raise Conflict(
                "The reference material changed after this proposal was written, so approving it"
                " would replace a newer text. Reject it, or ask for a new proposal written over"
                " the current text.",
                code=REFERENCE_CHANGED,
                details={
                    "revision_id": proposal.id,
                    "base_revision_id": proposal.base_revision_id,
                    "current_revision_id": current_id,
                },
            )

    def approve(self, actor: ActorContext, board_id: str, *, revision_id: str) -> ReferenceMaterial:
        """A person makes the open proposal ``revision_id`` the current material, while the text
        it was written over is still current (``409 reference_changed`` otherwise)."""
        actor.require_human(APPROVING)
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            proposal = self._open_proposal(repos, revision_id)
            current = repos.reference.current()
            self._require_base_current(proposal, current)
            now = iso_utc(self._clock())
            if current is not None:
                repos.reference.set_status(current.id, ReferenceStatus(status="superseded"))
            repos.reference.set_status(
                proposal.id,
                ReferenceStatus(
                    status="current",
                    decided_by_actor_id=actor.actor_id,
                    decided_by_name=actor.actor_name or actor.actor_id,
                    decided_at=now,
                ),
            )
            self._log(repos, actor, "board.reference_approved", proposal, now)
            return self._material(board_id, repos)

    def reject(self, actor: ActorContext, board_id: str, *, revision_id: str) -> ReferenceMaterial:
        """A person turns the open proposal ``revision_id`` down; the current material stays."""
        actor.require_human(REJECTING)
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            proposal = self._open_proposal(repos, revision_id)
            now = iso_utc(self._clock())
            repos.reference.set_status(
                proposal.id,
                ReferenceStatus(
                    status="rejected",
                    decided_by_actor_id=actor.actor_id,
                    decided_by_name=actor.actor_name or actor.actor_id,
                    decided_at=now,
                ),
            )
            self._log(repos, actor, "board.reference_rejected", proposal, now)
            return self._material(board_id, repos)


class ReferenceProposalService:
    """The proposals for the reference material that wait for a person, across the boards."""

    def __init__(self, registry: RegistryUnitOfWork, store: BoardUnitOfWork) -> None:
        self.registry = registry
        self.store = store

    def waiting(self, actor: ActorContext) -> WaitingProposals:
        """One row for each board in use (``active``, the only status a decision is taken in)
        whose material has an open proposal, in the boards' order. Only a signed-in person decides
        on a proposal, so a key gets no rows. A board whose database cannot be read now (missing,
        or its schema under repair) is left out, as the discussion inbox leaves it out."""
        actor.require("boards:read")
        if not _person(actor):
            return {"items": [], "total": 0}
        with self.registry.reader() as repos:
            boards = repos.boards.with_status("active")
        items: list[WaitingProposal] = []
        for board in boards:
            try:
                with self.store.reader(board.id) as repos:
                    pending = repos.reference.pending()
            except (NotFound, ServiceUnavailable):
                continue
            if pending is not None:
                items.append(
                    {
                        "board_id": board.id,
                        "board_name": board.name,
                        "revision_id": pending.id,
                        "revision_number": pending.revision_number,
                        "author_name": pending.author_name,
                        "author_type": pending.author_type,
                        "created_at": pending.created_at,
                    }
                )
        return {"items": items, "total": len(items)}


__all__ = [
    "APPROVING",
    "MATERIAL_HEADER",
    "PROPOSAL_CLOSED",
    "REFERENCE_CHANGED",
    "REFERENCE_MAX_CHARACTERS",
    "REFERENCE_TOO_LONG",
    "REJECTING",
    "BoardReferenceService",
    "PromptMaterial",
    "ReferenceMaterial",
    "ReferenceProposalService",
    "ReferenceRevision",
    "ReferenceWritten",
    "WaitingProposal",
    "WaitingProposals",
    "capture_for_thread",
    "content_hash",
    "current_material",
    "material_block",
    "prompt_material",
    "revision_entry",
    "thread_material",
]
