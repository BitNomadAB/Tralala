"""``BoardReferenceRepository`` over SQLAlchemy."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db.generated.board import BOARD_REFERENCE_REVISIONS_COLUMNS, BoardReferenceRevisionsRow
from ..board_reference import ReferenceStatus

_COLUMNS = sql.column_list(BOARD_REFERENCE_REVISIONS_COLUMNS)
_R_COLUMNS = sql.column_list(BOARD_REFERENCE_REVISIONS_COLUMNS, "r")
_REVISION = f"SELECT {_COLUMNS} FROM board_reference_revisions"  # noqa: S608 - generated columns
_GET = text(f"{_REVISION} WHERE id = :id")
_WITH_STATUS = text(f"{_REVISION} WHERE status = :status ORDER BY revision_number DESC LIMIT 1")
_LATEST_NUMBER = text(
    "SELECT COALESCE(MAX(revision_number), 0) AS number FROM board_reference_revisions"
)
_ADD = text(
    "INSERT INTO board_reference_revisions (id, revision_number, content, content_hash, status,"
    " author_actor_id, author_type, author_name, decided_by_actor_id, decided_by_name,"
    " decided_at, created_at, base_revision_id)"
    " VALUES (:id, :revision_number, :content, :content_hash, :status, :author_actor_id,"
    " :author_type, :author_name, :decided_by_actor_id, :decided_by_name, :decided_at,"
    " :created_at, :base_revision_id)"
)
_SET_STATUS = text(
    "UPDATE board_reference_revisions SET status = :status,"
    " decided_by_actor_id = :decided_by_actor_id, decided_by_name = :decided_by_name,"
    " decided_at = :decided_at WHERE id = :id"
)
_FOR_DISCUSSION = text(
    f"SELECT {_R_COLUMNS} FROM discussion_reference d"  # noqa: S608 - generated columns
    " JOIN board_reference_revisions r ON r.id = d.reference_revision_id"
    " WHERE d.discussion_id = :discussion_id"
)
_CAPTURE = text(
    "INSERT INTO discussion_reference (discussion_id, reference_revision_id, captured_at)"
    " VALUES (:discussion_id, :reference_revision_id, :captured_at)"
)


class SqlBoardReferenceRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _status(self, status: str) -> BoardReferenceRevisionsRow | None:
        row = self._connection.execute(_WITH_STATUS, {"status": status}).mappings().first()
        return None if row is None else BoardReferenceRevisionsRow.from_mapping(row)

    def current(self) -> BoardReferenceRevisionsRow | None:
        return self._status("current")

    def pending(self) -> BoardReferenceRevisionsRow | None:
        return self._status("proposed")

    def get(self, revision_id: str) -> BoardReferenceRevisionsRow | None:
        row = self._connection.execute(_GET, {"id": revision_id}).mappings().first()
        return None if row is None else BoardReferenceRevisionsRow.from_mapping(row)

    def latest_number(self) -> int:
        number = self._connection.execute(_LATEST_NUMBER).scalar_one()
        return number if isinstance(number, int) else 0

    def add(self, row: BoardReferenceRevisionsRow) -> None:
        self._connection.execute(
            _ADD,
            {
                "id": row.id,
                "revision_number": row.revision_number,
                "content": row.content,
                "content_hash": row.content_hash,
                "status": row.status,
                "author_actor_id": row.author_actor_id,
                "author_type": row.author_type,
                "author_name": row.author_name,
                "decided_by_actor_id": row.decided_by_actor_id,
                "decided_by_name": row.decided_by_name,
                "decided_at": row.decided_at,
                "created_at": row.created_at,
                "base_revision_id": row.base_revision_id,
            },
        )

    def set_status(self, revision_id: str, change: ReferenceStatus) -> None:
        self._connection.execute(
            _SET_STATUS,
            {
                "id": revision_id,
                "status": change.status,
                "decided_by_actor_id": change.decided_by_actor_id,
                "decided_by_name": change.decided_by_name,
                "decided_at": change.decided_at,
            },
        )

    def for_discussion(self, discussion_id: str) -> BoardReferenceRevisionsRow | None:
        row = (
            self._connection.execute(_FOR_DISCUSSION, {"discussion_id": discussion_id})
            .mappings()
            .first()
        )
        return None if row is None else BoardReferenceRevisionsRow.from_mapping(row)

    def capture(self, discussion_id: str, revision_id: str, captured_at: str) -> None:
        self._connection.execute(
            _CAPTURE,
            {
                "discussion_id": discussion_id,
                "reference_revision_id": revision_id,
                "captured_at": captured_at,
            },
        )
