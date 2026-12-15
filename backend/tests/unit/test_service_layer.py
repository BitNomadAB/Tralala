"""Services reach a database only through the repository Protocols and the units of work.

AGENTS.md rule 1: a service never holds ``BoardDatabaseManager``, ``Registry``, a connection or SQL
text of its own. This guard reads every module in ``app/services/`` and fails on the two things
that make that possible: importing from SQLAlchemy or from ``app.storage``, and calling ``text`` or
``exec_driver_sql``. Without those imports a module in pyright's strict scope cannot type a storage
handle either, so the import rule and the strict scope together hold the line. There is no list of
exceptions: every service module follows the rule.

The composition root (``services/__init__.py``) builds the storage objects, so it may import them;
it is held to the rest. It holds no SQL text: no ``text`` or ``exec_driver_sql`` call and no string
literal that is an SQL statement (a ``Registry.read("SELECT ...")`` included). It reads through the
units of work like every service.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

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


def _relative_module(node: ast.ImportFrom) -> str:
    """The absolute module an import names, as seen from ``app.services``."""
    if node.level == 0:
        return node.module or ""
    base = ["app", "services"][: max(0, 2 - (node.level - 1))]
    return ".".join([*base, *([node.module] if node.module else [])])


def _call_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def storage_reaches(source: str) -> list[str]:
    """Every import or call in ``source`` that reaches a database without a repository."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend(
                f"line {node.lineno}: import {alias.name}"
                for alias in node.names
                if _forbidden(alias.name)
            )
        elif isinstance(node, ast.ImportFrom):
            module = _relative_module(node)
            if _forbidden(module):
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
