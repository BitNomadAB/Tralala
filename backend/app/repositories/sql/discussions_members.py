"""A discussion's participants and their votes over SQLAlchemy."""

from __future__ import annotations

from dataclasses import asdict

from sqlalchemy import text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db import values
from ...db.generated.board import (
    DISCUSSION_PARTICIPANTS_COLUMNS,
    DISCUSSION_VOTES_COLUMNS,
    DiscussionParticipantsRow,
    DiscussionVotesRow,
)
from ..discussions import NamedVote

_PARTICIPANTS = sql.column_list(DISCUSSION_PARTICIPANTS_COLUMNS)
_VOTES = sql.column_list(DISCUSSION_VOTES_COLUMNS)

_PARTICIPANTS_OF = text(
    f"SELECT {_PARTICIPANTS} FROM discussion_participants"  # noqa: S608 - generated
    " WHERE discussion_id = :id AND participant_type = 'agent' ORDER BY joined_at"
)
_MEMBERS_OF = text(
    f"SELECT {_PARTICIPANTS} FROM discussion_participants"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY joined_at, rowid"
)
_COUNT_PARTICIPANTS = text(
    "SELECT COUNT(*) FROM discussion_participants WHERE discussion_id = :id"
    " AND participant_type = 'agent'"
)
_ADD_PARTICIPANT = text(
    "INSERT INTO discussion_participants (id, discussion_id, participant_id, participant_type, "
    "display_name, role_template_id, role_template_name, role_template_updated_at, role_source,"
    " system_prompt, system_prompt_sha256, snapshot_at, joined_at) VALUES (:id, :discussion_id,"
    " :participant_id, :participant_type, :display_name, :role_template_id, "
    ":role_template_name, :role_template_updated_at, :role_source, :system_prompt, "
    ":system_prompt_sha256, :snapshot_at, :joined_at)"
)
_NAMED_VOTES = text(
    "SELECT v.participant_id, p.display_name, v.position, v.justification, v.round_number,"
    " v.created_at FROM discussion_votes v"
    " LEFT JOIN discussion_participants p ON p.participant_id = v.participant_id"
    " WHERE v.discussion_id = :id ORDER BY v.created_at, v.rowid"
)
_LATEST_POSITION = text(
    "SELECT position FROM discussion_votes WHERE discussion_id = :id"
    " AND participant_id = :participant ORDER BY round_number DESC, rowid DESC LIMIT 1"
)
_VOTES_NEWEST_FIRST = text(
    f"SELECT {_VOTES} FROM discussion_votes"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY rowid DESC"
)
_ADD_VOTE = text(
    "INSERT INTO discussion_votes (id, discussion_id, participant_id, position, justification, "
    "created_at, round_number) VALUES (:id, :discussion_id, :participant_id, :position, "
    ":justification, :created_at, :round_number)"
)


class SqlDiscussionParticipantRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def for_thread(self, discussion_id: str) -> list[DiscussionParticipantsRow]:
        result = self._connection.execute(_PARTICIPANTS_OF, {"id": discussion_id}).mappings()
        return [DiscussionParticipantsRow.from_mapping(row) for row in result]

    def count(self, discussion_id: str) -> int:
        result = self._connection.execute(_COUNT_PARTICIPANTS, {"id": discussion_id})
        return int(result.scalar_one())

    def members(self, discussion_id: str) -> list[DiscussionParticipantsRow]:
        result = self._connection.execute(_MEMBERS_OF, {"id": discussion_id}).mappings()
        return [DiscussionParticipantsRow.from_mapping(row) for row in result]

    def add(self, row: DiscussionParticipantsRow) -> None:
        self._connection.execute(_ADD_PARTICIPANT, asdict(row))


class SqlDiscussionVoteRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def with_names(self, discussion_id: str) -> list[NamedVote]:
        result = self._connection.execute(_NAMED_VOTES, {"id": discussion_id}).mappings()
        return [
            {
                "participant_id": values.text(row, "participant_id"),
                "display_name": values.text_or_none(row, "display_name"),
                "position": values.text(row, "position"),
                "justification": values.text(row, "justification"),
                "round_number": values.integer(row, "round_number"),
                "created_at": values.text(row, "created_at"),
            }
            for row in result
        ]

    def latest_position(self, discussion_id: str, participant_id: str) -> str | None:
        parameters = {"id": discussion_id, "participant": participant_id}
        row = self._connection.execute(_LATEST_POSITION, parameters).mappings().first()
        return None if row is None else values.text(row, "position")

    def newest_first(self, discussion_id: str) -> list[DiscussionVotesRow]:
        result = self._connection.execute(_VOTES_NEWEST_FIRST, {"id": discussion_id}).mappings()
        return [DiscussionVotesRow.from_mapping(row) for row in result]

    def add(self, row: DiscussionVotesRow) -> None:
        self._connection.execute(_ADD_VOTE, asdict(row))
