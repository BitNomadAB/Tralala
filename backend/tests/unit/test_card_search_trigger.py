"""The card search index is written again only when a Ticket's indexed text changes.

``app/storage/schema/fts.py`` creates the FTS5 index of ``cards`` and its triggers (read here as
text, never run). A move, an assignment, a wait or a version bump changes no indexed column, so the
update trigger names the indexed columns and fires for nothing else. The triggers are created with
``IF NOT EXISTS``, so board revision ``0038`` drops the old trigger and ``ensure_fts`` creates the
new one on an existing board.
"""

from __future__ import annotations

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
FTS = BACKEND / "app/storage/schema/fts.py"
REVISION = BACKEND / "migrations/board/versions/0038_card_search_trigger_on_text.py"


def fts_text() -> str:
    return " ".join(FTS.read_text(encoding="utf-8").split())


def test_the_card_update_trigger_fires_only_for_the_indexed_columns() -> None:
    assert (
        "CREATE TRIGGER IF NOT EXISTS cards_fts_au AFTER UPDATE OF title, description ON cards"
        in fts_text()
    )


def test_the_trigger_names_exactly_the_columns_the_index_holds() -> None:
    text = fts_text()
    index = re.search(r"cards_fts USING fts5\(([^)]*)\)", text)
    trigger = re.search(r"cards_fts_au AFTER UPDATE OF (.*?) ON cards", text)
    assert index is not None
    assert trigger is not None
    indexed = [part.strip() for part in index.group(1).split(",") if "=" not in part]
    assert [part.strip() for part in trigger.group(1).split(",")] == indexed


def test_the_revision_drops_the_old_trigger_so_ensure_fts_creates_the_new_one() -> None:
    text = REVISION.read_text(encoding="utf-8")
    assert 'op.execute("DROP TRIGGER IF EXISTS cards_fts_au")' in text
    assert 'down_revision: str | None = "0037_card_value_checks"' in text
