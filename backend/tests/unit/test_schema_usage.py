"""Every schema class in ``app/schemas`` is used by the application.

A top-level class of a schema module counts as used when another module of ``app/`` names it (an
import, a name, an attribute or a string annotation), or when its own module names it outside its
own body (another class's field, an annotation, a function). A name in ``__all__`` is a listing,
not a use, and a class naming itself (a recursive model) is not used by that.

The guard is a function over source text, with fixtures that prove it fails.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
APP = BACKEND_ROOT / "app"
SCHEMAS = "app/schemas/"

# Schema class -> why it stays without a reader in ``app/``.
UNUSED_ON_PURPOSE: dict[str, str] = {
    "ErrorEnvelope": (
        "the error answer's shape beside Envelope; the API contract names it, and no route"
        " declares error responses yet"
    ),
}


def _listing(node: ast.AST) -> bool:
    """Whether ``node`` assigns ``__all__``."""
    targets: list[ast.expr] = []
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        targets = [node.target]
    return any(isinstance(target, ast.Name) and target.id == "__all__" for target in targets)


def _names(tree: ast.AST, *, skip: tuple[ast.AST, ...] = ()) -> set[str]:
    """Every name ``tree`` refers to, outside the ``skip`` subtrees and ``__all__``."""
    found: set[str] = set()
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if node in skip or _listing(node):
            continue
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
        pending.extend(ast.iter_child_nodes(node))
    return found


def unused_schema_classes(modules: Mapping[str, str]) -> list[str]:
    """``module:Class`` for every top-level class of a schema module (a key under
    ``app/schemas/``) that no other module in ``modules`` and nothing else in its own module
    names. ``modules`` maps a module's path to its source."""
    trees = {path: ast.parse(source) for path, source in modules.items()}
    elsewhere: dict[str, set[str]] = {
        path: _names(tree) for path, tree in trees.items()
    }
    unused: list[str] = []
    for path, tree in sorted(trees.items()):
        if not path.startswith(SCHEMAS):
            continue
        others: set[str] = set()
        for other, names in elsewhere.items():
            if other != path:
                others |= names
        for node in tree.body:
            if not isinstance(node, ast.ClassDef) or node.name in others:
                continue
            if node.name not in _names(tree, skip=(node,)):
                unused.append(f"{path}:{node.name}")
    return unused


def _app_modules() -> dict[str, str]:
    return {
        path.relative_to(BACKEND_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(APP.rglob("*.py"))
        if "generated" not in path.parts
    }


def test_every_schema_class_is_used_in_the_application() -> None:
    unused = [
        entry
        for entry in unused_schema_classes(_app_modules())
        if entry.rsplit(":", 1)[1] not in UNUSED_ON_PURPOSE
    ]
    assert unused == []


def test_every_class_kept_on_purpose_still_exists_and_is_still_unused() -> None:
    unused = {entry.rsplit(":", 1)[1] for entry in unused_schema_classes(_app_modules())}
    assert set(UNUSED_ON_PURPOSE) <= unused


SCHEMA = (
    "from pydantic import BaseModel\n"
    "class Used(BaseModel):\n    a: int\n"
    "class Dead(BaseModel):\n    b: int\n"
)


@pytest.mark.parametrize(
    "reader",
    [
        "from app.schemas.x import Used\n",
        "from app.schemas import x\ndef f(body: x.Used) -> None: ...\n",
        "import app.schemas.x\nvalue = app.schemas.x.Used(a=1)\n",
        "def f(body: 'Used') -> None: ...\n",
        "from ..schemas.x import Used as Body\n",
    ],
)
def test_a_class_another_module_names_is_used(reader: str) -> None:
    modules = {"app/schemas/x.py": SCHEMA, "app/api/r.py": reader}
    assert unused_schema_classes(modules) == ["app/schemas/x.py:Dead"]


@pytest.mark.parametrize(
    "own",
    [
        "class Outer(BaseModel):\n    dead: Dead\n",
        "class Outer(BaseModel):\n    dead: list['Dead']\n",
        "def build() -> Dead:\n    return Dead(b=1)\n",
        "Alias = Dead\n",
    ],
)
def test_a_class_its_own_module_names_elsewhere_is_used(own: str) -> None:
    modules = {"app/schemas/x.py": SCHEMA + own, "app/api/r.py": "from app.schemas.x import Used\n"}
    unused = unused_schema_classes(modules)
    assert "app/schemas/x.py:Dead" not in unused


@pytest.mark.parametrize(
    "own",
    [
        "__all__ = ['Dead', 'Used']\n",
        "__all__: list[str] = ['Dead']\n",
        "__all__ += ['Dead']\n",
        "class Tree(BaseModel):\n    children: list['Tree']\n",
    ],
)
def test_a_listing_or_a_self_reference_is_no_use(own: str) -> None:
    modules = {"app/schemas/x.py": SCHEMA + own, "app/api/r.py": "from app.schemas.x import Used\n"}
    unused = unused_schema_classes(modules)
    assert "app/schemas/x.py:Dead" in unused
    assert ("app/schemas/x.py:Tree" in unused) == own.startswith("class Tree")


def test_a_class_outside_the_schema_package_is_not_judged() -> None:
    modules = {"app/services/s.py": "class Helper:\n    pass\n"}
    assert unused_schema_classes(modules) == []

