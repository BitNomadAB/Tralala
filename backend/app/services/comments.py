"""A Ticket's comments.

A Ticket's comments do not follow its Loop, so a later Loop can point back at the work it replaced
(rule 11b); one written after the Loop was completed is marked. The service reaches the board
database only through the board unit of work, the registry (who wrote a comment) only through the
registry unit of work and the board's registry row through ``BoardChecks`` (``BoardParts``). A
comment that mentions someone is handed to ``MentionQueue``, best effort. A comment sent with an
idempotency key is written once: the same key and text from the same actor answer the comment it
wrote (``services.idempotency``), so a double press or a retry adds none.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Sequence
from datetime import datetime
from typing import Protocol, TypedDict

from ..core.context import ActorContext
from ..core.errors import Forbidden, NotFound
from ..db.generated.board import CommentsRow, LoopsRow
from ..db.generated.registry import BoardsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.registry import RegistryUnitOfWork
from ..schemas.subresources import CommentCreate
from . import idempotency
from .board_parts import BoardParts, new_uuid, utc_now
from .conversation_plain import require_for_you
from .lists import BoardChecks
from .loops import after_completion, ensure_ticket_commentable, ticket_loop

logger = logging.getLogger("tralala.subresources")

# How long a comment's idempotency key answers with the comment it wrote; the composition root
# passes the installation's ``idempotency_ttl_seconds``, which has the same default.
COMMENT_KEY_SECONDS = 24 * 60 * 60


class CommentEntry(TypedDict):
    """A comment as the API returns it: its row, who wrote it, and if after its Loop completed."""

    id: str
    card_id: str
    actor_id: str
    content: str
    human_content: str | None
    created_at: str
    updated_at: str
    actor_name: str | None
    actor_type: str | None
    after_loop_completed: bool


class MentionQueue(Protocol):
    """Where a comment that mentions an agent asks for an answer (``MentionService``)."""

    def queue(
        self, actor: ActorContext, board_id: str, card_id: str, comment_id: str, content: str
    ) -> object: ...


class CommentService(BoardParts):
    def __init__(
        self,
        boards: BoardChecks,
        store: BoardUnitOfWork,
        accounts: RegistryUnitOfWork,
        *,
        mentions: MentionQueue,
        clock: Callable[[], datetime] = utc_now,
        new_id: Callable[[], str] = new_uuid,
        idempotency_ttl_seconds: int = COMMENT_KEY_SECONDS,
    ) -> None:
        super().__init__(boards, store, clock=clock, new_id=new_id)
        self.accounts = accounts
        self.idempotency_ttl_seconds = idempotency_ttl_seconds
        # Required, so no comment service exists that drops a mention without a word; the
        # mention service is built first.
        self.mentions = mentions

    def _decorate(
        self, comments: Sequence[CommentsRow], loop: LoopsRow | None
    ) -> list[CommentEntry]:
        """Each comment with its author's name and type: a person or token actor by its actor
        row, otherwise an agent profile of that id; unknown when neither exists."""
        authors = self._authors({comment.actor_id for comment in comments})
        return [
            {
                "id": comment.id,
                "card_id": comment.card_id,
                "actor_id": comment.actor_id,
                "content": comment.content,
                "human_content": comment.human_content,
                "created_at": comment.created_at,
                "updated_at": comment.updated_at,
                "actor_name": authors.get(comment.actor_id, (None, None))[0],
                "actor_type": authors.get(comment.actor_id, (None, None))[1],
                "after_loop_completed": after_completion(comment.updated_at, loop),
            }
            for comment in comments
        ]

    def _authors(self, actor_ids: Collection[str]) -> dict[str, tuple[str, str]]:
        if not actor_ids:
            return {}
        with self.accounts.reader() as registry:
            actors = registry.actors.many(actor_ids)
            missing = [actor_id for actor_id in actor_ids if actor_id not in actors]
            agents = registry.agents.names(missing) if missing else {}
        found = {actor_id: (actor.name, actor.type) for actor_id, actor in actors.items()}
        found.update((agent_id, (name, "agent")) for agent_id, name in agents.items())
        return found

    @staticmethod
    def _comment(
        repos: BoardRepositories, actor: ActorContext, comment_id: str
    ) -> tuple[CommentsRow, LoopsRow]:
        """The comment the actor may change and its Ticket's Loop: a person any comment, an agent
        only its own, whatever the Loop's state."""
        comment = repos.comments.get(comment_id)
        if comment is None:
            raise NotFound("Comment not found")
        if not actor.is_user and comment.actor_id != actor.actor_id:
            raise Forbidden("Agents may only modify their own comments")
        return comment, ensure_ticket_commentable(repos, comment.card_id)

    def list(self, board_id: str, card_id: str) -> list[CommentEntry]:
        self.boards.require_row(board_id)
        with self.store.reader(board_id) as repos:
            comments = repos.comments.for_card(card_id)
            loop = ticket_loop(repos, card_id)
        return self._decorate(comments, loop)

    def create(
        self, actor: ActorContext, board_id: str, card_id: str, payload: CommentCreate
    ) -> CommentEntry:
        return self.create_once(actor, board_id, card_id, payload)[0]

    def _installation_names(self) -> list[str]:
        with self.accounts.reader() as registry:
            return [
                *(row.name for row in registry.boards.all() if row.is_global == 0),
                *(row.name for row in registry.code_repositories.all()),
                *(row.name for row in registry.agents.listing(contains=None, enabled=None)),
            ]

    @staticmethod
    def _human_content(
        actor: ActorContext, text: str | None, *, known: Sequence[str]
    ) -> str | None:
        if actor.credential_id is not None:
            return require_for_you(text, field="for_you", known=known)
        if text is None:
            return None
        return text.strip() or None

    def create_once(
        self,
        actor: ActorContext,
        board_id: str,
        card_id: str,
        payload: CommentCreate,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[CommentEntry, bool]:
        """The new comment and False, or, for a key this actor already wrote a comment with, that
        comment as it is now and True. The same key with another text or Ticket is refused
        (``409 idempotency_key_reused``); a key whose comment was deleted since answers ``404``."""
        actor.require("comments:write")
        board = self.boards.ensure_active(board_id)
        board_name = board.name if isinstance(board, BoardsRow) else ""
        install_names = self._installation_names() if actor.credential_id is not None else []
        fingerprint_payload: dict[str, object] = {
            "op": "comment.create",
            "board_id": board_id,
            "card_id": card_id,
            "content": payload.content,
        }
        if payload.human_content is not None:
            fingerprint_payload["human_content"] = payload.human_content
        fingerprint = idempotency.request_fingerprint(fingerprint_payload)
        with self.store.writer(board_id) as repos:
            loop = ensure_ticket_commentable(repos, card_id)
            card = repos.cards.get(card_id)
            human_content = self._human_content(
                actor,
                payload.human_content,
                known=[
                    board_name,
                    *install_names,
                    loop.name,
                    loop.key,
                    card.title if card is not None else "",
                ],
            )
            first = (
                self._written_with(repos, actor, idempotency_key, fingerprint)
                if idempotency_key
                else None
            )
            replayed = first is not None
            row = (
                first
                if first is not None
                else self._write(repos, actor, card_id, payload, human_content=human_content)
            )
            if idempotency_key and not replayed:
                idempotency.remember(
                    repos.idempotency,
                    actor_id=actor.actor_id,
                    key=idempotency_key,
                    fingerprint=fingerprint,
                    answer={"comment_id": row.id},
                    now=self._clock(),
                    ttl_seconds=self.idempotency_ttl_seconds,
                )
        if replayed:
            return self._decorate([row], loop)[0], True
        if "@" in payload.content:
            try:
                self.mentions.queue(actor, board_id, card_id, row.id, payload.content)
            except Exception:  # the comment is saved; mentions are best effort
                logger.exception("comment_mentions_not_queued", extra={"comment_id": row.id})
        return self._decorate([row], loop)[0], False

    def _write(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        card_id: str,
        payload: CommentCreate,
        *,
        human_content: str | None = None,
    ) -> CommentsRow:
        """A new comment by ``actor`` on the Ticket, with its activity entry."""
        now = self._now()
        row = CommentsRow(
            id=self._new_id(),
            card_id=card_id,
            actor_id=actor.actor_id,
            content=payload.content,
            created_at=now,
            updated_at=now,
            human_content=human_content,
        )
        repos.comments.add(row)
        self._log(
            repos,
            actor,
            action="comment.created",
            entity_type="comment",
            entity_id=row.id,
            changes={"card_id": card_id},
        )
        return row

    def _written_with(
        self, repos: BoardRepositories, actor: ActorContext, key: str, fingerprint: str
    ) -> CommentsRow | None:
        """The comment the actor wrote with ``key``, or None when the key has written none yet."""
        stored = idempotency.stored_answer(
            repos.idempotency,
            actor_id=actor.actor_id,
            key=key,
            fingerprint=fingerprint,
            now=self._clock(),
        )
        if stored is None:
            return None
        comment_id = stored.get("comment_id")
        first = repos.comments.get(comment_id) if isinstance(comment_id, str) else None
        if first is None:
            raise NotFound("The comment this idempotency key wrote has been deleted")
        return first

    def update(
        self, actor: ActorContext, board_id: str, comment_id: str, payload: CommentCreate
    ) -> CommentEntry:
        actor.require("comments:write")
        board = self.boards.ensure_active(board_id)
        board_name = board.name if isinstance(board, BoardsRow) else ""
        install_names = self._installation_names() if actor.credential_id is not None else []
        with self.store.writer(board_id) as repos:
            comment, loop = self._comment(repos, actor, comment_id)
            card = repos.cards.get(comment.card_id)
            human_content = self._human_content(
                actor,
                payload.human_content,
                known=[
                    board_name,
                    *install_names,
                    loop.name,
                    loop.key,
                    card.title if card is not None else "",
                ],
            )
            now = self._now()
            repos.comments.edit(comment_id, payload.content, now=now, human_content=human_content)
            self._log(
                repos,
                actor,
                action="comment.updated",
                entity_type="comment",
                entity_id=comment_id,
                changes={"card_id": comment.card_id},
            )
        edited = comment.__replace__(
            content=payload.content, human_content=human_content, updated_at=now
        )
        return self._decorate([edited], loop)[0]

    def delete(self, actor: ActorContext, board_id: str, comment_id: str) -> None:
        actor.require("comments:write")
        self.boards.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            comment, _ = self._comment(repos, actor, comment_id)
            repos.comments.delete(comment_id)
            self._log(
                repos,
                actor,
                action="comment.deleted",
                entity_type="comment",
                entity_id=comment_id,
                changes={"card_id": comment.card_id},
            )


__all__ = ["COMMENT_KEY_SECONDS", "CommentEntry", "CommentService", "MentionQueue"]
