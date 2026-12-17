"""The registry has no door for SQL text: every read goes through a repository.

``Registry`` (``app/storage/registry.py``, read here as text, never imported) opens the units of
work; it once also took any SQL string through ``read``/``read_one``, a second way into the registry
beside the repositories. The Migration Manager lists the boards it upgrades through the board-row
repository instead, and the fake keeps the same order as the SQL.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.unit.fakes.registry import FakeRegistryRepositories, RegistryState, board_row

APP = Path(__file__).resolve().parents[2] / "app"
REGISTRY = APP / "storage/registry.py"
MIGRATION_MANAGER = APP / "storage/migration_manager.py"


def test_the_registry_takes_no_sql_text() -> None:
    source = REGISTRY.read_text(encoding="utf-8")
    assert re.search(r"\bdef read(_one)?\(", source) is None
    assert re.search(r"\btext\(", source) is None


def test_the_migration_manager_lists_boards_through_the_repository() -> None:
    source = MIGRATION_MANAGER.read_text(encoding="utf-8")
    assert "registry.read(" not in source
    assert "board_ids_in_creation_order()" in source


def test_board_ids_come_oldest_first_and_by_id_on_a_tie() -> None:
    state = RegistryState()
    for board_id, created in (("c", "2026-01-02"), ("b", "2026-01-01"), ("a", "2026-01-02")):
        state.boards[board_id] = board_row(board_id).__replace__(created_at=created)
    assert FakeRegistryRepositories(state).boards.ids_in_creation_order() == ["b", "a", "c"]
