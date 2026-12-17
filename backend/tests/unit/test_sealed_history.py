"""A completed Loop's history snapshot is written once and never changed (AGENTS.md rule 11b).

Finalization writes the history row with its final envelope and hash in one INSERT, the evidence
rows after it; nothing in the application updates or deletes a history row or an evidence row
afterwards, so the repository offers no way to. Board revision ``0039`` (read here as text, never
run) makes SQLite refuse an UPDATE or DELETE of a ``loop_history`` row, and revision ``0042`` does
the same for a ``loop_history_artifacts`` row, so a later code path or a tool that changes a
snapshot or its files is stopped instead of only detected.
"""

from __future__ import annotations

from pathlib import Path

from app.repositories.loop_history import LoopHistoryRepository

VERSIONS = Path(__file__).resolve().parents[2] / "migrations/board/versions"
REVISION = VERSIONS / "0039_sealed_loop_history.py"
ARTIFACTS_REVISION = VERSIONS / "0042_sealed_loop_history_artifacts.py"
CHANGING = ("seal", "update", "delete", "remove", "replace", "set_", "clear")


def revision_text(path: Path = REVISION) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_the_history_repository_has_no_way_to_change_a_stored_snapshot() -> None:
    methods = [name for name in vars(LoopHistoryRepository) if not name.startswith("_")]
    assert "add_native" in methods
    assert [name for name in methods if name.startswith(CHANGING)] == []


def test_the_revision_refuses_an_update_of_a_history_row() -> None:
    assert (
        "CREATE TRIGGER loop_history_never_updated BEFORE UPDATE ON loop_history BEGIN"
        " SELECT RAISE(ABORT, 'loop_history_sealed: a completed Loop''s history never changes');"
        " END"
    ) in revision_text()


def test_the_revision_refuses_a_delete_of_a_history_row() -> None:
    assert (
        "CREATE TRIGGER loop_history_never_deleted BEFORE DELETE ON loop_history BEGIN"
        " SELECT RAISE(ABORT, 'loop_history_sealed: a completed Loop''s history never changes');"
        " END"
    ) in revision_text()


def test_the_revision_follows_the_card_search_trigger() -> None:
    assert 'down_revision: str | None = "0038_card_search_trigger_on_text"' in revision_text()


def test_the_artifacts_revision_refuses_an_update_of_a_stored_file() -> None:
    assert (
        "CREATE TRIGGER loop_history_artifacts_never_updated BEFORE UPDATE"
        " ON loop_history_artifacts BEGIN SELECT RAISE(ABORT,"
        " 'loop_history_artifacts_sealed: a completed Loop''s files never change'); END"
    ) in revision_text(ARTIFACTS_REVISION)


def test_the_artifacts_revision_refuses_a_delete_of_a_stored_file() -> None:
    assert (
        "CREATE TRIGGER loop_history_artifacts_never_deleted BEFORE DELETE"
        " ON loop_history_artifacts BEGIN SELECT RAISE(ABORT,"
        " 'loop_history_artifacts_sealed: a completed Loop''s files never change'); END"
    ) in revision_text(ARTIFACTS_REVISION)


def test_the_artifacts_revision_follows_the_mention_job_model() -> None:
    assert 'down_revision: str | None = "0041_mention_job_model"' in revision_text(
        ARTIFACTS_REVISION
    )
