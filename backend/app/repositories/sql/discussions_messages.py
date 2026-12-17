"""A discussion's messages over SQLAlchemy, and the replies a thread has had."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db import values
from ...db.generated.board import (
    DISCUSSION_MESSAGES_COLUMNS,
    DiscussionMessagesRow,
)
from ..discussions import Replies

_MESSAGES = sql.column_list(DISCUSSION_MESSAGES_COLUMNS)

_LIVE = "discussion_id = :id AND deleted_at IS NULL"
_FOR_THREAD = text(
    f"SELECT {_MESSAGES} FROM discussion_messages"  # noqa: S608 - generated
    f" WHERE {_LIVE} ORDER BY created_at"
)
_NEWEST_MESSAGES = text(
    f"SELECT {_MESSAGES} FROM discussion_messages"  # noqa: S608 - generated
    f" WHERE {_LIVE} ORDER BY created_at DESC LIMIT :limit"
)
_COUNT_MESSAGES = text(f"SELECT COUNT(*) FROM discussion_messages WHERE {_LIVE}")  # noqa: S608
# An answer is a role agent's: an agent's message whose author is one of the thread's participants
# of kind ``agent`` (a key writes as an agent too, under its own actor id, and a key or a person may
# take part in a private thread); its entry that says it could not answer (status ``failed``) is
# not an answer.
_AGENT_ANSWERS = text(
    f"SELECT COUNT(*) FROM discussion_messages WHERE {_LIVE} AND author_type = 'agent'"  # noqa: S608
    " AND status != 'failed' AND author_actor_id IN (SELECT p.participant_id"
    " FROM discussion_participants p WHERE p.discussion_id = :id AND p.participant_type = 'agent')"
)
# Each thread's replies in one statement: what anyone but its opener wrote, not deleted, and the
# author of the newest such message. The entry a participant that could not answer leaves (status
# ``failed``) is a message, but no reply.
_REPLIES = text(
    "SELECT t.id AS discussion_id,"
    " (SELECT COUNT(*) FROM discussion_messages rc WHERE rc.discussion_id = t.id"
    "   AND rc.deleted_at IS NULL AND rc.author_actor_id != t.created_by_actor_id"
    "   AND rc.status != 'failed')"
    " AS reply_count,"
    " rm.author_name AS last_reply_name, rm.author_type AS last_reply_type"
    " FROM discussion_threads t"
    " LEFT JOIN discussion_messages rm ON rm.id = (SELECT nr.id FROM discussion_messages nr"
    "   WHERE nr.discussion_id = t.id AND nr.deleted_at IS NULL"
    "   AND nr.author_actor_id != t.created_by_actor_id AND nr.status != 'failed'"
    "   ORDER BY nr.created_at DESC, nr.rowid DESC LIMIT 1)"
    " WHERE t.id IN :ids"
).bindparams(bindparam("ids", expanding=True))
_LAST_DIGEST = text(
    "SELECT content_sha256 FROM discussion_messages"
    " WHERE discussion_id = :id AND author_actor_id = :actor AND deleted_at IS NULL"
    " ORDER BY created_at DESC, rowid DESC LIMIT 1"
)
_BELONGS = text(
    "SELECT 1 FROM discussion_messages WHERE id = :id AND discussion_id = :thread"
    " AND deleted_at IS NULL"
)
_GET_MESSAGE = text(
    f"SELECT {_MESSAGES} FROM discussion_messages"  # noqa: S608 - generated
    " WHERE id = :id AND deleted_at IS NULL"
)
_EDIT_MESSAGE = text(
    "UPDATE discussion_messages SET content = :content, human_content = :human_content,"
    " edited_at = :edited_at WHERE id = :id AND deleted_at IS NULL"
)
_SOFT_DELETE_MESSAGE = text(
    "UPDATE discussion_messages SET deleted_at = :now WHERE id = :id AND deleted_at IS NULL"
)
_ADD_MESSAGE = text(
    "INSERT INTO discussion_messages (id, discussion_id, parent_message_id, author_actor_id, "
    "author_type, author_name, author_role, content, status, model, created_at, deleted_at, "
    "round_number, content_sha256, answer_json, after_closed, ref_card_id, human_content, "
    "edited_at) "
    "VALUES (:id, :discussion_id, :parent_message_id, :author_actor_id, :author_type, "
    ":author_name, :author_role, :content, :status, :model, :created_at, :deleted_at, "
    ":round_number, :content_sha256, :answer_json, :after_closed, :ref_card_id, :human_content, "
    ":edited_at)"
)


def replies_in_row(row: values.ColumnValues) -> Replies:
    """A result row's ``reply_count``, ``last_reply_name`` and ``last_reply_type``."""
    return Replies(
        count=values.integer(row, "reply_count"),
        last_by_name=values.text_or_none(row, "last_reply_name"),
        last_by_type=values.text_or_none(row, "last_reply_type"),
    )


class SqlDiscussionMessageRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def get(self, message_id: str) -> DiscussionMessagesRow | None:
        row = self._connection.execute(_GET_MESSAGE, {"id": message_id}).mappings().first()
        return None if row is None else DiscussionMessagesRow.from_mapping(row)

    def for_thread(self, discussion_id: str) -> list[DiscussionMessagesRow]:
        result = self._connection.execute(_FOR_THREAD, {"id": discussion_id}).mappings()
        return [DiscussionMessagesRow.from_mapping(row) for row in result]

    def newest(self, discussion_id: str, *, limit: int) -> list[DiscussionMessagesRow]:
        parameters = {"id": discussion_id, "limit": limit}
        result = self._connection.execute(_NEWEST_MESSAGES, parameters).mappings()
        return [DiscussionMessagesRow.from_mapping(row) for row in result]

    def count(self, discussion_id: str) -> int:
        return int(self._connection.execute(_COUNT_MESSAGES, {"id": discussion_id}).scalar_one())

    def agent_answers(self, discussion_id: str) -> int:
        return int(self._connection.execute(_AGENT_ANSWERS, {"id": discussion_id}).scalar_one())

    def replies(self, discussion_ids: Sequence[str]) -> dict[str, Replies]:
        if not discussion_ids:
            return {}
        result = self._connection.execute(_REPLIES, {"ids": list(discussion_ids)}).mappings()
        return {values.text(row, "discussion_id"): replies_in_row(row) for row in result}

    def last_digest(self, discussion_id: str, author_actor_id: str) -> str | None:
        parameters = {"id": discussion_id, "actor": author_actor_id}
        row = self._connection.execute(_LAST_DIGEST, parameters).mappings().first()
        return None if row is None else values.text_or_none(row, "content_sha256")

    def belongs(self, message_id: str, discussion_id: str) -> bool:
        parameters = {"id": message_id, "thread": discussion_id}
        return self._connection.execute(_BELONGS, parameters).first() is not None

    def add(self, row: DiscussionMessagesRow) -> None:
        self._connection.execute(_ADD_MESSAGE, asdict(row))

    def edit(
        self, message_id: str, *, content: str, human_content: str | None, edited_at: str
    ) -> None:
        self._connection.execute(
            _EDIT_MESSAGE,
            {
                "id": message_id,
                "content": content,
                "human_content": human_content,
                "edited_at": edited_at,
            },
        )

    def soft_delete(self, message_id: str, *, now: str) -> None:
        self._connection.execute(_SOFT_DELETE_MESSAGE, {"id": message_id, "now": now})
