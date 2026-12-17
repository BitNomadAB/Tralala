"""Two import boundaries of the service layer hold by a test.

The SQL implementations of the repository Protocols (``app/repositories/sql``) are built by the
composition root alone (``app/services/__init__.py``): no other service module imports them, in
any form, so a service reaches a database only through the Protocols it is handed. Outside the
service layer only the SQL package itself and the storage it is built on may import it.

The pure rule modules decide from their arguments alone, so a unit test decides them without a
fake: they import only pure parts of the standard library, the errors, the schemas, the generated
rows and each other. No unit of work, repository, clock, id source, file or network reaches them.
A new import is added to ``PURE_ALLOWED`` on purpose, and the imports that already reach further
are named in ``PURE_EXCEPTIONS`` with their reasons; that list only shrinks.

Each guard is a function over source text, with fixtures that prove it refuses and accepts.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
APP = BACKEND_ROOT / "app"

SQL_PACKAGE = "app.repositories.sql"
COMPOSITION_ROOT = "app/services/__init__.py"
# Outside the service layer: the SQL package itself and the storage it is built on.
SQL_IMPORTERS_OUTSIDE_SERVICES = ("app/repositories/sql/", "app/storage/")

PURE_RULE_MODULES = (
    "ticket_face",
    "plain_text",
    "poc_decision_rules",
    "discussion_titles",
    "loop_plans_validation",
    "discussion_answers",
    "loop_documents_human_limits",
)
# What a pure rule module may import: a module here and every module under it, by its full name.
PURE_ALLOWED = (
    "__future__",
    "collections.abc",
    "dataclasses",
    "json",
    "re",
    "typing",
    # Parses an id (``uuid.UUID``); making one is refused by ``PURE_REFUSED_ATTRIBUTES``.
    "uuid",
    "app.core.errors",
    "app.schemas",
    "app.db.generated",
    *(f"app.services.{name}" for name in PURE_RULE_MODULES),
)
# A single name a pure rule module may take from a module that is not allowed as a whole.
PURE_ALLOWED_NAMES = (
    # The type of untrusted JSON (AGENTS.md: typed as ``JsonValue`` and narrowed).
    ("pydantic", "JsonValue"),
)
# A clock or an id source reached through an allowed module (``uuid.uuid4()``).
PURE_REFUSED_ATTRIBUTES = ("now", "utcnow", "today", "uuid1", "uuid4", "uuid6", "uuid7")
# ``<pure module>::<imported module>`` -> why the import reaches outside the pure set today.
PURE_EXCEPTIONS: dict[str, str] = {
    "poc_decision_rules::app.repositories.poc_decisions": (
        "PocDecisionMark, the frozen value a Loop summary counts, is defined beside the repository "
        "Protocol that reads it; the rules take it as a value and open no unit of work"
    ),
    "poc_decision_rules::app.services.loop_identifiers": (
        "format_poc_key, the Loop key formatting the records share; that module imports only "
        "unicodedata"
    ),
    "poc_decision_rules::app.services.plan_views": (
        "Readiness and UnplannedTicket, the views a Loop's progress is computed from; the module "
        "also holds readers over the board repositories, which the rules never call"
    ),
    "discussion_answers::app.services.runtime": (
        "ResponseSchema, the shape of the answer schema handed to the model runtime, is defined in "
        "the runtime module, which holds the provider client"
    ),
}


def module_name(path: str) -> str:
    """``app/services/x.py`` -> ``app.services.x``; a package's ``__init__.py`` is the package."""
    parts = path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _package(path: str) -> list[str]:
    name = module_name(path).split(".")
    return name if path.endswith("/__init__.py") else name[:-1]


def _absolute(node: ast.ImportFrom, path: str) -> str:
    """The module a ``from ... import`` reads from, relative levels resolved against ``path``."""
    if node.level == 0:
        return node.module or ""
    package = _package(path)
    base = package[: len(package) - (node.level - 1)]
    return ".".join([*base, *([node.module] if node.module else [])])


def imported(source: str, path: str) -> list[tuple[str, str | None]]:
    """Every import in ``source`` (in a function and under ``TYPE_CHECKING`` included) as
    ``(module, name)``: ``name`` is None for ``import module``, else the name a ``from`` takes."""
    found: list[tuple[str, str | None]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend((alias.name, None) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = _absolute(node, path)
            found.extend((module, alias.name) for alias in node.names)
    return found


def _under(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


def imports_sql_repositories(source: str, path: str) -> bool:
    """Whether the module at ``path`` imports the SQL repositories in any form: the package or a
    module of it, absolute or relative, the package taken as a name from its parent, or its name
    handed to ``importlib``."""
    for module, name in imported(source, path):
        if _under(module, SQL_PACKAGE):
            return True
        if name is not None and _under(f"{module}.{name}", SQL_PACKAGE):
            return True
    return any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _under(node.value, SQL_PACKAGE)
        for node in ast.walk(ast.parse(source))
    )


def _allowed(module: str, name: str | None) -> bool:
    if any(_under(module, entry) for entry in PURE_ALLOWED):
        return True
    if name is None:
        return False
    return (module, name) in PURE_ALLOWED_NAMES or any(
        _under(f"{module}.{name}", entry) for entry in PURE_ALLOWED
    )


def refused_imports(source: str, path: str) -> list[str]:
    """What the pure rule module at ``path`` reaches outside the pure set: each module it imports
    that is not allowed, and each clock or id source it calls through an allowed one."""
    refused = sorted(
        {module for module, name in imported(source, path) if not _allowed(module, name)}
    )
    attributes = sorted(
        {
            node.attr
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Attribute) and node.attr in PURE_REFUSED_ATTRIBUTES
        }
    )
    return [*refused, *(f"attribute {attr}" for attr in attributes)]


def _app_sources() -> dict[str, str]:
    return {
        path.relative_to(BACKEND_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(APP.rglob("*.py"))
        if "generated" not in path.parts
    }


def _may_import_sql(path: str) -> bool:
    return path == COMPOSITION_ROOT or path.startswith(SQL_IMPORTERS_OUTSIDE_SERVICES)


def test_only_the_composition_root_builds_the_sql_repositories() -> None:
    importers = sorted(
        path
        for path, source in _app_sources().items()
        if imports_sql_repositories(source, path)
    )
    assert COMPOSITION_ROOT in importers
    assert [path for path in importers if not _may_import_sql(path)] == []


def test_the_pure_rule_modules_reach_nothing_outside_the_pure_set() -> None:
    found: list[str] = []
    for name in PURE_RULE_MODULES:
        path = f"app/services/{name}.py"
        source = (BACKEND_ROOT / path).read_text(encoding="utf-8")
        found.extend(f"{name}::{entry}" for entry in refused_imports(source, path))
    assert [entry for entry in found if entry not in PURE_EXCEPTIONS] == []
    # The list only shrinks: an exception that no longer matches an import is removed.
    assert sorted(entry for entry in PURE_EXCEPTIONS if entry not in found) == []


SERVICE = "app/services/example.py"


@pytest.mark.parametrize(
    "source",
    [
        "import app.repositories.sql\n",
        "import app.repositories.sql.board as board\n",
        "from app.repositories.sql import board\n",
        "from app.repositories.sql.board import SqlBoardUnitOfWork\n",
        "from app.repositories import sql\n",
        "from ..repositories.sql.registry import SqlRegistryUnitOfWork\n",
        "from ..repositories import sql\n",
        "def build():\n    from ..repositories.sql.backups import SqliteBoardSnapshots\n",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    from ..repositories.sql.board import SqlBoardUnitOfWork\n",
        "import importlib\nmodule = importlib.import_module('app.repositories.sql.board')\n",
    ],
)
def test_every_form_of_importing_the_sql_repositories_is_seen(source: str) -> None:
    assert imports_sql_repositories(source, SERVICE)


def test_a_relative_import_inside_the_repositories_package_is_seen() -> None:
    assert imports_sql_repositories("from .sql import board\n", "app/repositories/lists.py")
    assert imports_sql_repositories("from . import sql\n", "app/repositories/lists.py")
    assert imports_sql_repositories("from .. import sql\n", "app/repositories/lists/x.py")


@pytest.mark.parametrize(
    "source",
    [
        "from ..repositories.board import BoardRepositories\n",
        "from ..repositories.registry import RegistryUnitOfWork\n",
        "from ..storage.sqlite import write_transaction\n",
        "from . import sql_helpers\n",
        "from ..core import sql\n",
        "import sqlite3\n",
        "text = 'app.repositories.sqlish'\n",
    ],
)
def test_the_protocols_and_lookalikes_are_not_the_sql_repositories(source: str) -> None:
    assert not imports_sql_repositories(source, SERVICE)


def test_the_composition_root_resolves_relative_imports_as_a_package() -> None:
    assert module_name(COMPOSITION_ROOT) == "app.services"
    assert imports_sql_repositories("from ..repositories.sql import board\n", COMPOSITION_ROOT)
    assert not imports_sql_repositories("from .sql import board\n", COMPOSITION_ROOT)


def test_only_the_root_and_the_storage_may_import_the_sql_repositories() -> None:
    assert _may_import_sql(COMPOSITION_ROOT)
    assert _may_import_sql("app/repositories/sql/board.py")
    assert _may_import_sql("app/storage/registry.py")
    assert not _may_import_sql("app/services/lists.py")
    assert not _may_import_sql("app/api/v1/boards.py")
    assert not _may_import_sql("app/repositories/board.py")


PURE = "app/services/ticket_face.py"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import pathlib\n", ["pathlib"]),
        ("from pathlib import Path\n", ["pathlib"]),
        ("import os\n", ["os"]),
        ("import io\n", ["io"]),
        ("import socket\n", ["socket"]),
        ("import httpx\n", ["httpx"]),
        ("import time\n", ["time"]),
        ("from datetime import datetime\n", ["datetime"]),
        ("from ..core.dates import utcnow\n", ["app.core.dates"]),
        ("from ..repositories.board import BoardUnitOfWork\n", ["app.repositories.board"]),
        (
            "from ..repositories.sql.board import SqlBoardUnitOfWork\n",
            ["app.repositories.sql.board"],
        ),
        ("from ..storage import sqlite\n", ["app.storage"]),
        ("from .loops import ensure_ticket_writable\n", ["app.services.loops"]),
        ("from . import connections\n", ["app.services"]),
        ("from pydantic import BaseModel\n", ["pydantic"]),
        ("import uuid\nvalue = str(uuid.uuid4())\n", ["attribute uuid4"]),
        ("def f(clock):\n    return clock.now()\n", ["attribute now"]),
        ("def f():\n    import os\n", ["os"]),
        ("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import httpx\n", ["httpx"]),
    ],
)
def test_a_pure_rule_module_is_refused_each_impure_import(
    source: str, expected: list[str]
) -> None:
    assert refused_imports(source, PURE) == expected


@pytest.mark.parametrize(
    "source",
    [
        "from __future__ import annotations\n",
        "import json\nimport re\n",
        "from collections.abc import Sequence\nfrom dataclasses import dataclass\n",
        "from typing import Final, TypedDict\n",
        "import uuid\nok = uuid.UUID('6a1f0f3e-8c43-4b0e-9a57-1e2b8f8a9d3c')\n",
        "from pydantic import JsonValue\n",
        "from ..core.errors import ValidationFailure\n",
        "from ..schemas.loops import PlanPayload\n",
        "from ..schemas import briefs\n",
        "from ..db.generated.board import PocDecisionsRow\n",
        "from .plain_text import plain_rules\n",
        "from . import plain_text\n",
        "from .discussion_titles import checked_title\n",
    ],
)
def test_a_pure_rule_module_may_import_the_pure_set(source: str) -> None:
    assert refused_imports(source, PURE) == []
