"""Services reach a database only through the repository Protocols and the units of work.

AGENTS.md rule 1: a service never holds ``BoardDatabaseManager``, ``Registry``, a connection or SQL
text of its own. This guard reads every module in ``app/services/`` and fails on the two things
that make that possible: importing from SQLAlchemy or from ``app.storage``, and calling ``text`` or
``exec_driver_sql``. Without those imports a module in pyright's strict scope cannot type a storage
handle either, so the import rule and the strict scope together hold the line. There is no list of
exceptions: every service module follows the rule.

The composition root (``services/__init__.py``) builds the storage objects, so it may import them;
it is held to the rest. It holds no SQL text: no ``text`` or ``exec_driver_sql`` call and no string
literal that is an SQL statement (one handed to any call included). It reads through the
units of work like every service.

The layers in front of the services are held to the same line (DA037): every module of ``app/api``
and ``app/core``, ``app/main.py`` and the command-line modules ``app/reset_admin.py`` and
``app/dev_reset.py`` import nothing from SQLAlchemy, ``app.storage`` or ``app.repositories`` and
call no ``text`` or ``exec_driver_sql``; a router calls a service, never a database. ``OUTSIDE``
names the few exceptions, each with why, and an entry that no longer occurs is a problem too.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
SERVICES = BACKEND_ROOT / "app" / "services"

# The composition root builds the storage objects and hands them to the SQL repositories; wiring is
# its job, so it is the one exception to the import rule, and only to that rule.
COMPOSITION_ROOT = "__init__.py"

FORBIDDEN_CALLS = frozenset({"text", "exec_driver_sql"})
FORBIDDEN_PREFIXES = ("sqlalchemy.", "app.storage")
# A string that opens as an SQL statement is SQL text, in any case: a keyword with the word that
# makes it a statement (``SELECT ... FROM``, ``INSERT INTO``, ``UPDATE t SET``), so prose that
# starts with "with" or "update" is not.
SQL_STATEMENT = re.compile(
    r"^\s*(?:"
    r"SELECT\s.*\bFROM\s|SELECT\s+[\d*(]"
    r"|INSERT\s+(?:OR\s+\w+\s+)?INTO\s|REPLACE\s+INTO\s|UPDATE\s+\w+\s+SET\s|DELETE\s+FROM\s"
    r"|WITH\s+(?:RECURSIVE\s+)?\w+\s*(?:\([^)]*\)\s*)?AS\s*\("
    r"|(?:CREATE|DROP|ALTER)\s+(?:UNIQUE\s+|TEMP\s+|TEMPORARY\s+)?(?:TABLE|INDEX|VIEW|TRIGGER)\s"
    r"|PRAGMA\s+\w+|BEGIN(?:\s+(?:IMMEDIATE|EXCLUSIVE|DEFERRED))?\s*;?\s*$|VACUUM\s*;?\s*$"
    r"|ATTACH\s+(?:DATABASE\s+)?\S"
    r")",
    re.IGNORECASE | re.DOTALL,
)


def _forbidden(module: str) -> bool:
    return module == "sqlalchemy" or module.startswith(FORBIDDEN_PREFIXES)


def _relative_module(node: ast.ImportFrom, package: str = "app.services") -> str:
    """The absolute module an import names, as seen from ``package``."""
    if node.level == 0:
        return node.module or ""
    parts = package.split(".")
    base = parts[: max(0, len(parts) - (node.level - 1))]
    return ".".join([*base, *([node.module] if node.module else [])])


def _call_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def storage_reaches(
    source: str,
    package: str = "app.services",
    forbidden: Callable[[str], bool] = _forbidden,
) -> list[str]:
    """Every import or call in ``source`` that reaches a database without a repository."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend(
                f"line {node.lineno}: import {alias.name}"
                for alias in node.names
                if forbidden(alias.name)
            )
        elif isinstance(node, ast.ImportFrom):
            module = _relative_module(node, package)
            if forbidden(module):
                found.append(f"line {node.lineno}: from {module} import ...")
        elif isinstance(node, ast.Call) and _call_name(node) in FORBIDDEN_CALLS:
            found.append(f"line {node.lineno}: {_call_name(node)}(...)")
    return found


def _docstrings(tree: ast.AST) -> set[int]:
    """The ids of the string nodes that are a module's, class's or function's docstring."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def _string_texts(tree: ast.AST) -> list[tuple[int, str]]:
    """Each string literal that is not a docstring, by line. An f-string is one text, each of its
    values read as ``?``, so ``f"SELECT {columns} FROM boards"`` reads as a statement."""
    skip = _docstrings(tree)
    texts: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts: list[str] = []
            for value in node.values:
                skip.add(id(value))
                text = value.value if isinstance(value, ast.Constant) else None
                parts.append(text if isinstance(text, str) else "?")
            texts.append((node.lineno, "".join(parts)))
    texts.extend(
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
    )
    return texts


def sql_text(source: str) -> list[str]:
    """Every ``text``/``exec_driver_sql`` call and every SQL string literal in ``source``.

    The composition root is held to this: it wires storage objects but never writes SQL itself.
    A docstring is prose, so it is not read; every other string, an f-string included, is.
    """
    tree = ast.parse(source)
    found = [
        f"line {node.lineno}: {_call_name(node)}(...)"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _call_name(node) in FORBIDDEN_CALLS
    ]
    found.extend(
        f"line {line}: SQL text {value[:40]!r}"
        for line, value in _string_texts(tree)
        if SQL_STATEMENT.match(value)
    )
    return found


def _service_modules() -> list[Path]:
    return sorted(path for path in SERVICES.glob("*.py") if path.name != COMPOSITION_ROOT)


@pytest.mark.parametrize("path", _service_modules(), ids=lambda path: path.name)
def test_a_service_reaches_storage_only_through_repositories(path: Path) -> None:
    reaches = storage_reaches(path.read_text(encoding="utf-8"))
    assert not reaches, (
        f"{path.name} reaches storage without a repository (AGENTS.md rule 1): {reaches}"
    )


def test_the_composition_root_holds_no_sql_text() -> None:
    found = sql_text((SERVICES / COMPOSITION_ROOT).read_text(encoding="utf-8"))
    assert not found, f"the composition root holds SQL text (AGENTS.md rule 1): {found}"


@pytest.mark.parametrize(
    "source",
    [
        'board_ids = [row["id"] for row in self.registry.read("SELECT id FROM boards")]\n',
        "rows = registry.read('select id from boards order by created_at')\n",
        'QUERY = "DELETE FROM boards WHERE id = :id"\n',
        'statement = f"UPDATE boards SET name = :name WHERE id = {key}"\n',
        'statement = f"SELECT {columns} FROM boards"\n',
        'MIGRATE = """\nCREATE TABLE boards (id TEXT)\n"""\n',
        "conn.execute(text('SELECT 1'))\n",
        "conn.exec_driver_sql('PRAGMA foreign_keys')\n",
    ],
)
def test_the_root_guard_refuses_sql_text(source: str) -> None:
    assert sql_text(source)


@pytest.mark.parametrize(
    "source",
    [
        "from ..storage.registry import Registry\nregistry = Registry(settings)\n",
        "store = SqlRegistryUnitOfWork(self.registry)\n",
        "with self.registry_store.reader() as repos:\n    ids = [r.id for r in repos.boards.all()]",
        'logger.info("agent_credentials_resealed", extra={"items": resealed})\n',
        'def initialize(self) -> None:\n    """Select the boards, then update each one."""\n',
        '"""Delete nothing: this module only wires."""\n',
        'note = "with the registry open, the boards are read"\n',
        'logger.info("update the board, then select it from the list")\n',
        'message = f"Begin with {name}: create the board, then delete nothing"\n',
    ],
)
def test_the_root_guard_accepts_wiring(source: str) -> None:
    assert not sql_text(source)


@pytest.mark.parametrize(
    "source",
    [
        "from sqlalchemy import text\n",
        "import sqlalchemy\n",
        "from sqlalchemy.engine import Connection\n",
        "from ..storage.board_db import BoardDatabaseManager\n",
        "from ..storage import registry\n",
        "from app.storage.sqlite import utcnow\n",
        "import app.storage.registry\n",
        "conn.execute(text('SELECT 1'))\n",
        "conn.exec_driver_sql('SELECT 1')\n",
        "def f(sql):\n    return sql.text('x')\n",
    ],
)
def test_the_guard_refuses_each_way_to_reach_storage(source: str) -> None:
    assert storage_reaches(source)


@pytest.mark.parametrize(
    "source",
    [
        "from ..repositories.board import BoardUnitOfWork\n",
        "from ..core.dates import utcnow\n",
        "from .ordering import place\n",
        "message = 'SELECT text FROM t'\n",
        "def text_of(x: str) -> str:\n    return x\n",
    ],
)
def test_the_guard_accepts_repository_code(source: str) -> None:
    assert not storage_reaches(source)


# --- the layers in front of the services ---------------------------------------------------------

APP = BACKEND_ROOT / "app"
OUTSIDE_FORBIDDEN_PREFIXES = (*FORBIDDEN_PREFIXES, "app.repositories")

# (module, what it reaches, without its line) -> why. This list only shrinks.
OUTSIDE: Mapping[tuple[str, str], str] = MappingProxyType(
    {
        ("main.py", "from app.storage.sqlite import ..."): (
            "asks once at startup whether this SQLite has FTS5, a capability of the runtime, not a"
            " row"
        ),
        ("reset_admin.py", "from sqlalchemy.exc import ..."): (
            "the command line names a storage failure as one; it reads and writes through services"
        ),
        ("core/transactions.py", "exec_driver_sql(...)"): (
            "the BEGIN listener every engine registers; it sends BEGIN, never a statement of a row"
        ),
    }
)


def _outside_forbidden(module: str) -> bool:
    return module == "sqlalchemy" or module.startswith(OUTSIDE_FORBIDDEN_PREFIXES)


def _outside_modules() -> list[Path]:
    found = [*(APP / "api").rglob("*.py"), *(APP / "core").rglob("*.py")]
    found += [APP / "main.py", APP / "reset_admin.py", APP / "dev_reset.py"]
    return sorted(path for path in found if "__pycache__" not in path.parts)


def _package(path: Path) -> str:
    """The package a module of ``app/`` sits in (``app.api.v1`` for a router)."""
    return ".".join(path.relative_to(APP.parent).parent.parts)


def outside_reaches(path: Path) -> list[str]:
    """What the module reaches without a service, each without its line."""
    source = path.read_text(encoding="utf-8")
    found = storage_reaches(source, _package(path), _outside_forbidden)
    return [finding.split(": ", 1)[1] for finding in found]


@pytest.mark.parametrize(
    "path", _outside_modules(), ids=lambda path: path.relative_to(APP).as_posix()
)
def test_a_layer_in_front_of_the_services_reaches_no_database(path: Path) -> None:
    name = path.relative_to(APP).as_posix()
    reaches = [found for found in outside_reaches(path) if (name, found) not in OUTSIDE]
    assert not reaches, (
        f"{name} reaches storage without a service (AGENTS.md rule 1): {reaches}; call a service,"
        " or name the module and its reason on OUTSIDE in tests/unit/test_service_layer.py"
    )


def test_every_outside_exception_still_occurs() -> None:
    stale = [
        (name, found)
        for name, found in OUTSIDE
        if found not in outside_reaches(APP / name)
    ]
    assert not stale, f"remove these entries from OUTSIDE: {stale}"


def test_the_outside_guard_covers_the_layers_the_rule_names() -> None:
    names = {path.relative_to(APP).as_posix() for path in _outside_modules()}
    assert {"main.py", "reset_admin.py", "dev_reset.py", "api/v1/boards.py"} <= names
    assert {"core/config.py", "core/transactions.py"} <= names


@pytest.mark.parametrize(
    ("source", "package"),
    [
        ("from ...storage.registry import Registry\n", "app.api.v1"),
        ("from ...repositories.sql.cards import SqlCardRepository\n", "app.api.v1"),
        ("from ..repositories.board import BoardUnitOfWork\n", "app.core"),
        ("from .storage.board_db import BoardDatabaseManager\n", "app"),
        ("from sqlalchemy import text\n", "app.api"),
        ("import app.storage.sqlite\n", "app"),
        ("conn.exec_driver_sql('SELECT 1')\n", "app.api.v1"),
    ],
)
def test_the_outside_guard_refuses_each_way_to_reach_storage(source: str, package: str) -> None:
    assert storage_reaches(source, package, _outside_forbidden)


@pytest.mark.parametrize(
    ("source", "package"),
    [
        ("from ...services.cards import CardService\n", "app.api.v1"),
        ("from ...schemas.repositories import RepositoryOut\n", "app.api.v1"),
        ("from ..core.config import Settings\n", "app.api"),
        ("from .services import build_services\n", "app"),
    ],
)
def test_the_outside_guard_accepts_service_calls(source: str, package: str) -> None:
    assert not storage_reaches(source, package, _outside_forbidden)
