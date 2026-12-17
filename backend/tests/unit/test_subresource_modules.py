"""Labels, checklists and comments change for different reasons, so each service has its own module.

Each is imported from the module that defines it; the module that once forwarded their names is
gone, so nothing can import them through it again.
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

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


def test_the_forwarding_module_no_longer_exists() -> None:
    assert not (SERVICES / "subresources.py").exists()
    assert importlib.util.find_spec("app.services.subresources") is None
