"""Labels, checklists and comments change for different reasons, so each service has its own module.

``subresources`` only re-exports the names they were imported by before; it defines none of them.
"""

from __future__ import annotations

import ast
from pathlib import Path

import app.services.subresources as subresources
from app.services.checklists import ChecklistService
from app.services.comments import CommentService
from app.services.labels import LabelService

SERVICES = Path(__file__).resolve().parents[2] / "app" / "services"
HOMES = {
    "LabelService": "labels.py",
    "ChecklistService": "checklists.py",
    "CommentService": "comments.py",
}


def _classes(path: Path) -> set[str]:
    return {
        node.name
        for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, ast.ClassDef)
    }


def test_each_service_is_defined_in_its_own_module() -> None:
    defined = {
        name: sorted(path.name for path in SERVICES.glob("*.py") if name in _classes(path))
        for name in HOMES
    }
    assert defined == {name: [home] for name, home in HOMES.items()}


def test_the_old_module_defines_nothing_and_keeps_the_names_importable() -> None:
    assert _classes(SERVICES / "subresources.py") == set()
    assert subresources.LabelService is LabelService
    assert subresources.ChecklistService is ChecklistService
    assert subresources.CommentService is CommentService
