"""The board routes answer declared field lists (TH040-UNP-008, SE038): each answer is built
field by field by its service on the fakes, its keys are exactly those of its ``TypedDict`` and of
the route's ``DeclaredOutModel``, and a field nobody declared never passes the model.

The values the answers carried before are pinned where they are made: the board's by
``test_board_service.py`` and ``test_agent_tools_read.py``, the backups' and the validation's by
``test_backup_service.py``."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from pydantic import BaseModel

from app.core.config import Settings
from app.repositories.backups import FileVerification
from app.schemas.boards import (
    ArchivedFilesOut,
    AskableAgentOut,
    BackupCreatedOut,
    BackupOut,
    BackupRestoredOut,
    BoardActorsOut,
    BoardDeletedOut,
    BoardMigrationOut,
    BoardOut,
    BoardPersonOut,
    BoardValidationOut,
    FileVerificationOut,
    RepositoryPathsOut,
    RestoredFilesOut,
)
from app.schemas.common import DeclaredOutModel
from app.services.agents_views import AskableAgent, AssignablePerson
from app.services.backups import (
    ArchivedFiles,
    BackupCreated,
    BackupEntry,
    BackupRestored,
    BoardValidation,
    RestoredFiles,
)
from app.services.boards_registry import BoardEntry
from app.services.repository_links import LinkPaths
from tests.unit.fakes.board import BOARD_ID
from tests.unit.test_agent_tools_read import ALPHA, board_world
from tests.unit.test_backup_service import ADMIN, WRITER, make

SECRET = "an internal field nobody declared"
MIGRATION_MANAGER = Path(__file__).resolve().parents[2] / "app" / "storage" / "migration_manager.py"


def _declared(model: type[BaseModel], keys: frozenset[str] | set[str]) -> None:
    assert issubclass(model, DeclaredOutModel), model
    assert set(model.model_fields) == set(keys), model


def _all_keys(entry: frozenset[str], optional: frozenset[str]) -> set[str]:
    return set(entry) | set(optional)


def test_a_board_answers_exactly_its_declared_fields(settings: Settings, tmp_path: Path) -> None:
    answer = board_world(settings, tmp_path).board.get(ALPHA)
    assert set(answer) == set(BoardEntry.__required_keys__)
    _declared(BoardOut, BoardEntry.__required_keys__)
    _declared(RepositoryPathsOut, LinkPaths.__required_keys__)
    wider = {**answer, "internal": SECRET}
    dumped = BoardOut.model_validate(wider).model_dump()
    assert SECRET not in json.dumps(dumped)
    assert dumped == answer


def test_a_deleted_board_and_the_board_s_actors_declare_what_their_routes_answer() -> None:
    _declared(BoardDeletedOut, {"id", "deleted"})
    _declared(BoardActorsOut, {"people", "agents"})
    _declared(BoardPersonOut, AssignablePerson.__required_keys__)
    _declared(AskableAgentOut, AskableAgent.__required_keys__)


def _report_fields() -> set[str]:
    """The fields of the storage layer's ``MigrationReport``, which the route answers whole
    (``to_dict``), read from its source: a unit test never imports ``app.storage``."""
    tree = ast.parse(MIGRATION_MANAGER.read_text(encoding="utf-8"))
    (report,) = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "MigrationReport"
    ]
    return {
        statement.target.id
        for statement in report.body
        if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name)
    }


def test_a_retried_migration_declares_every_field_of_its_report() -> None:
    _declared(BoardMigrationOut, _report_fields())


def test_the_backups_answer_exactly_their_declared_fields(tmp_path: Path) -> None:
    service, _, _, _, _ = make(tmp_path)
    created = service.create(WRITER, BOARD_ID)
    (listed,) = service.list(ADMIN, BOARD_ID)
    restored = service.restore(ADMIN, BOARD_ID, created["name"])
    validation = service.validate(ADMIN, BOARD_ID)

    assert set(created) == set(BackupCreated.__required_keys__)
    assert set(listed) == set(BackupEntry.__required_keys__)
    assert set(validation) == set(BoardValidation.__required_keys__)
    # The snapshot had no archive of the board's files: the restore says why, and warns.
    assert set(restored) == _all_keys(
        BackupRestored.__required_keys__, BackupRestored.__optional_keys__
    )
    assert set(restored["attachments"]) == _all_keys(
        RestoredFiles.__required_keys__, RestoredFiles.__optional_keys__
    )

    _declared(BackupCreatedOut, BackupCreated.__required_keys__)
    _declared(ArchivedFilesOut, ArchivedFiles.__required_keys__)
    _declared(FileVerificationOut, FileVerification.__required_keys__)
    _declared(BackupOut, BackupEntry.__required_keys__)
    _declared(BoardValidationOut, BoardValidation.__required_keys__)
    # What a restore answers only when it happened is declared as optional, never left open.
    _declared(
        BackupRestoredOut,
        _all_keys(BackupRestored.__required_keys__, BackupRestored.__optional_keys__),
    )
    _declared(
        RestoredFilesOut,
        _all_keys(RestoredFiles.__required_keys__, RestoredFiles.__optional_keys__),
    )
    assert not BackupRestoredOut.model_fields["warning"].is_required()
    assert not RestoredFilesOut.model_fields["reason"].is_required()

    for model, answer in (
        (BackupCreatedOut, created),
        (BackupOut, listed),
        (BackupRestoredOut, restored),
        (BoardValidationOut, validation),
    ):
        dumped = model.model_validate({**answer, "internal": SECRET}).model_dump()
        assert SECRET not in json.dumps(dumped)
        assert dumped == answer


def test_what_a_restore_answers_only_when_it_happened_stays_out_otherwise() -> None:
    """A restore that put the board's files back carries no ``warning`` and no ``reason``: the
    declared model leaves them out, as the answer did before, instead of answering ``null``."""
    verification: BoardValidation = {
        "board_id": BOARD_ID,
        "integrity": "ok",
        "foreign_key_violations": [],
        "schema_version": 12,
        "schema_revision": "0012",
        "counts": {"cards": 1},
        "ok": True,
    }
    restored: BackupRestored = {
        "restored_from": "backup-20261103T100000Z.sqlite",
        "board_id": BOARD_ID,
        "attachments": {"restored": 2, "skipped": False},
        "verification": verification,
    }
    assert BackupRestoredOut.model_validate(restored).model_dump() == restored
    schema = BackupRestoredOut.model_json_schema(mode="serialization")
    assert "warning" in schema["properties"]
    assert "warning" not in schema.get("required", [])
