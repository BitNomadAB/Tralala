"""``WorkInstructionRepository`` over SQLAlchemy."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from ...core import sql
from ...db.generated.registry import WORK_INSTRUCTIONS_COLUMNS, WorkInstructionsRow
from ..errors import ConstraintViolationError

_INSTRUCTION = (
    f"SELECT {sql.column_list(WORK_INSTRUCTIONS_COLUMNS)}"  # noqa: S608 - from generated columns
    " FROM work_instructions"
)
_OF_ACTOR = text(f"{_INSTRUCTION} WHERE actor_id = :actor ORDER BY name, id")
_GET = text(f"{_INSTRUCTION} WHERE id = :id AND actor_id = :actor")
_COUNT = text("SELECT COUNT(*) AS total FROM work_instructions WHERE actor_id = :actor")
_ADD = text(
    "INSERT INTO work_instructions (id, actor_id, name, text, created_at, updated_at)"
    " VALUES (:id, :actor_id, :name, :text, :created_at, :updated_at)"
)
_UPDATE = text(
    "UPDATE work_instructions SET name = :name, text = :text, updated_at = :updated_at"
    " WHERE id = :id AND actor_id = :actor_id"
)
_DELETE = text("DELETE FROM work_instructions WHERE id = :id AND actor_id = :actor")


def _parameters(row: WorkInstructionsRow) -> dict[str, str]:
    return {
        "id": row.id,
        "actor_id": row.actor_id,
        "name": row.name,
        "text": row.text,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


class SqlWorkInstructionRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def of_actor(self, actor_id: str) -> list[WorkInstructionsRow]:
        result = self._connection.execute(_OF_ACTOR, {"actor": actor_id}).mappings()
        return [WorkInstructionsRow.from_mapping(row) for row in result]

    def get(self, actor_id: str, instruction_id: str) -> WorkInstructionsRow | None:
        parameters = {"id": instruction_id, "actor": actor_id}
        row = self._connection.execute(_GET, parameters).mappings().first()
        return None if row is None else WorkInstructionsRow.from_mapping(row)

    def count(self, actor_id: str) -> int:
        return int(self._connection.execute(_COUNT, {"actor": actor_id}).scalar_one())

    def add(self, row: WorkInstructionsRow) -> None:
        try:
            self._connection.execute(_ADD, _parameters(row))
        except IntegrityError as exc:
            raise ConstraintViolationError(str(exc.orig)) from exc

    def update(self, row: WorkInstructionsRow) -> None:
        try:
            self._connection.execute(_UPDATE, _parameters(row))
        except IntegrityError as exc:
            raise ConstraintViolationError(str(exc.orig)) from exc

    def delete(self, actor_id: str, instruction_id: str) -> None:
        self._connection.execute(_DELETE, {"id": instruction_id, "actor": actor_id})
