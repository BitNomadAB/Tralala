"""The pyright-strict scope has no way around the checker: no ``Any``, no ``cast``, no ignore.

``pyrightconfig.json`` lists the strict scope: all of ``app/`` (the routes, the app factory and the
development reset, ``app/core``, ``app/schemas``, the generated rows, the repositories, the storage
layer and every service), the unit tests and the build tools. Strict mode reports an *unknown* type
but accepts a declared ``Any``, a ``cast`` and an ignore comment, each of which switches the check
off for one value. This guard reads every file in the scope and refuses all three.

Every module pyright checks is in the strict scope; one that is included but not strict would run
in pyright's ``standard`` mode, so an entry dropped from ``strict`` would lose strictness without a
sound. The scope guard below names those modules (none) exactly, and refuses a module of ``app/``
that neither list covers, so a new module joins the strict scope with its first line: the scope
can only grow.

A typed value needs a type that says its keys: a module-level alias of ``dict[str, object]`` in
``app/services`` is refused, but for the ones ``OPEN_ALIASES`` lists with their reason, a list that
only shrinks.
"""

from __future__ import annotations

import ast
import io
import json
import re
import tokenize
from collections.abc import Collection, Iterable
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
_TYPING = {"typing", "typing_extensions"}
_ESCAPES = {"Any", "cast"}
_IGNORE = re.compile(r"#\s*(?:type|pyright)\s*:\s*ignore\b")


def strict_files(root: Path = BACKEND_ROOT) -> list[Path]:
    config = json.loads((root / "pyrightconfig.json").read_text(encoding="utf-8"))
    files: list[Path] = []
    for entry in config["strict"]:
        path = root / entry
        found = sorted(path.rglob("*.py")) if path.is_dir() else [path]
        files += [file for file in found if "__pycache__" not in file.parts]
    return files


def escapes(source: str, filename: str = "<source>") -> list[str]:
    """Every ``Any``, ``cast`` and ignore comment in ``source``, as ``file:line: what``."""
    found: list[str] = []
    tree = ast.parse(source, filename)
    modules = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name in _TYPING
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in _TYPING:
            found += [
                f"{filename}:{node.lineno}: imports {node.module}.{alias.name}"
                for alias in node.names
                if alias.name in _ESCAPES
            ]
        elif (
            isinstance(node, ast.Attribute)
            and node.attr in _ESCAPES
            and isinstance(node.value, ast.Name)
            and node.value.id in modules
        ):
            found.append(f"{filename}:{node.lineno}: uses {node.value.id}.{node.attr}")
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and _IGNORE.search(token.string):
            found.append(f"{filename}:{token.start[0]}: {token.string.strip()}")
    return found


def test_the_strict_scope_has_no_escape_hatch() -> None:
    files = strict_files()
    assert any(file.name == "lists.py" for file in files)
    found: list[str] = []
    for path in files:
        relative = path.relative_to(BACKEND_ROOT).as_posix()
        found += escapes(path.read_text(encoding="utf-8"), relative)
    assert found == [], "the strict scope must type its values, not switch pyright off:\n" + (
        "\n".join(found)
    )


@pytest.mark.parametrize(
    "source",
    [
        "from typing import Any",
        "from typing import Protocol, cast",
        "from typing_extensions import Any",
        "import typing\nvalue: typing.Any = 1",
        "import typing as t\nvalue = t.cast(int, 1)",
        "value = 1  # type: ignore",
        "value = 1  # type: ignore[assignment]",
        "value = 1  # pyright: ignore[reportUnknownVariableType]",
    ],
)
def test_the_guard_flags_an_escape(source: str) -> None:
    assert escapes(source) != []


@pytest.mark.parametrize(
    "source",
    [
        "from typing import Protocol, Self",
        "# pyright: reportPrivateUsage=false",
        "note = 'Any cast # type: ignore inside a string is text'",
        "class Row:\n    def cast(self) -> None: ...\nRow().cast()",
    ],
)
def test_the_guard_accepts_typed_code(source: str) -> None:
    assert escapes(source) == []


# Checked in pyright's standard mode, not strict: nothing. An entry leaves this set by moving into
# "strict", and a new one needs the reason it cannot be strict yet.
STANDARD_ONLY: frozenset[str] = frozenset()


def scope(root: Path = BACKEND_ROOT) -> tuple[list[str], list[str]]:
    """The ``include`` and ``strict`` entries of ``pyrightconfig.json``."""
    config = json.loads((root / "pyrightconfig.json").read_text(encoding="utf-8"))
    return [str(entry) for entry in config["include"]], [str(entry) for entry in config["strict"]]


def covered(module: str, entries: Collection[str]) -> bool:
    """Whether ``module`` (relative to the backend) is, or lies inside, one of ``entries``."""
    return any(module == entry or module.startswith(f"{entry}/") for entry in entries)


def uncovered(modules: Iterable[str], entries: Collection[str]) -> list[str]:
    """The ``modules`` that none of ``entries`` covers, in their order."""
    return [module for module in modules if not covered(module, entries)]


def app_modules(root: Path = BACKEND_ROOT) -> list[str]:
    """Every Python module of ``app/`` that holds code, as a path relative to the backend."""
    return [
        path.relative_to(root).as_posix()
        for path in sorted((root / "app").rglob("*.py"))
        if "__pycache__" not in path.parts and path.read_text(encoding="utf-8").strip()
    ]


def test_only_the_named_modules_are_checked_below_strict() -> None:
    include, strict = scope()
    assert [entry for entry in strict if entry not in include] == [], (
        "pyright ignores a strict entry that is not also included"
    )
    assert set(include) - set(strict) == STANDARD_ONLY


def test_every_app_module_is_type_checked_strictly() -> None:
    include, strict = scope()
    modules = app_modules()
    # The walk found the app, so the checks below cannot pass over nothing.
    assert {"app/main.py", "app/services/__init__.py", "app/services/runtime.py"} <= set(modules)
    assert uncovered(modules, include) == [], (
        "every module of app/ is in pyrightconfig.json's include list"
    )
    assert uncovered(modules, strict) == [], "every module of app/ is checked strictly"


def test_a_module_outside_the_scope_is_named() -> None:
    modules = ["app/core/dates.py", "app/services/new_service.py", "app/main.py"]
    assert uncovered(modules, ["app/core", "app/main.py"]) == ["app/services/new_service.py"]
    assert uncovered(modules, ["app/core", "app/services", "app/main.py"]) == []


@pytest.mark.parametrize(
    ("module", "expected"),
    [
        ("app/core/dates.py", True),
        ("app/main.py", True),
        ("app/core", True),
        ("app/corelib/dates.py", False),
        ("app/main.pyc", False),
        ("app/storage/sqlite.py", False),
    ],
)
def test_covered_matches_whole_path_segments(module: str, expected: bool) -> None:
    assert covered(module, ["app/core", "app/main.py"]) is expected


# A service answers typed values (AGENTS.md): a module-level alias of ``dict[str, object]`` in
# ``app/services`` names an open dictionary its readers can only read back by string keys, which
# pyright cannot check. ``<module>::<alias>`` with why it is still open; the list only shrinks.
OPEN_ALIASES: dict[str, str] = {
    "app/services/agent_tools_args.py::ToolResult": (
        "a worker tool's answer: each tool of the catalogue answers its own shape as JSON"
    ),
    "app/services/loop_history.py::HistoryEntry": (
        "a finalized Loop's answer, which the acceptance and the QA decision extend with fields "
        "of their own"
    ),
    "app/services/loop_history_snapshot.py::Envelope": (
        "a Loop's history snapshot as stored JSON, read back whatever version wrote it"
    ),
    "app/services/loop_qa_cycles.py::Entry": (
        "a QA cycle's answer, which the QA service extends with the Loop's decision"
    ),
}


def _is_open_dict(node: ast.expr | None) -> bool:
    """``dict[str, object]``."""
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Name)
        and node.value.id == "dict"
        and isinstance(node.slice, ast.Tuple)
        and [isinstance(part, ast.Name) and part.id for part in node.slice.elts]
        == ["str", "object"]
    )


def _is_type_alias(annotation: ast.expr) -> bool:
    """``TypeAlias`` or ``typing.TypeAlias``."""
    if isinstance(annotation, ast.Name):
        return annotation.id == "TypeAlias"
    return isinstance(annotation, ast.Attribute) and annotation.attr == "TypeAlias"


def open_aliases(source: str) -> list[str]:
    """The module-level aliases of ``dict[str, object]`` in ``source``: ``X = ...``,
    ``X: TypeAlias = ...`` and ``type X = ...``."""
    found: list[str] = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.TypeAlias) and _is_open_dict(node.value):
            found.append(node.name.id)
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and _is_open_dict(node.value)
        ):
            found.append(node.targets[0].id)
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and _is_type_alias(node.annotation)
            and _is_open_dict(node.value)
        ):
            found.append(node.target.id)
    return found


def test_no_service_module_adds_an_open_dictionary_alias() -> None:
    found = {
        f"{path.relative_to(BACKEND_ROOT).as_posix()}::{name}"
        for path in sorted((BACKEND_ROOT / "app" / "services").rglob("*.py"))
        if "__pycache__" not in path.parts
        for name in open_aliases(path.read_text(encoding="utf-8"))
    }
    assert sorted(found - set(OPEN_ALIASES)) == [], "type the value: declare a TypedDict"
    assert sorted(set(OPEN_ALIASES) - found) == [], "typed now: remove it from OPEN_ALIASES"


@pytest.mark.parametrize(
    "source",
    [
        "Entry = dict[str, object]\n",
        "type Entry = dict[str, object]\n",
        "from typing import TypeAlias\nEntry: TypeAlias = dict[str, object]\n",
        "import typing\nEntry: typing.TypeAlias = dict[str, object]\n",
    ],
)
def test_the_alias_guard_flags_an_open_dictionary_alias(source: str) -> None:
    assert open_aliases(source) == ["Entry"]


@pytest.mark.parametrize(
    "source",
    [
        "type JsonObject = dict[str, JsonValue]\n",
        "entry: dict[str, object] = {}\n",
        "def f() -> None:\n    Entry = dict[str, object]\n",
        "class Entry(TypedDict):\n    id: str\n",
        "Entries = list[dict[str, object]]\n",
    ],
)
def test_the_alias_guard_accepts_a_typed_or_local_value(source: str) -> None:
    assert open_aliases(source) == []


# A table's row travels as its generated dataclass: a parameter named ``*_row`` typed as an open
# mapping is read back by string keys, so a renamed or retyped column would not fail pyright.
def _is_open_mapping(node: ast.expr | None) -> bool:
    """``Mapping[str, object]`` (also ``abc.Mapping``) or ``dict[str, object]``."""
    if not isinstance(node, ast.Subscript):
        return False
    base = node.value
    name = ""
    if isinstance(base, ast.Name):
        name = base.id
    elif isinstance(base, ast.Attribute):
        name = base.attr
    return (
        name in {"Mapping", "dict"}
        and isinstance(node.slice, ast.Tuple)
        and [isinstance(part, ast.Name) and part.id for part in node.slice.elts]
        == ["str", "object"]
    )


def open_row_parameters(source: str) -> list[str]:
    """``function:parameter`` for every parameter named ``*_row`` typed as an open mapping."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        arguments = node.args
        found.extend(
            f"{node.name}:{argument.arg}"
            for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
            if argument.arg.endswith("_row") and _is_open_mapping(argument.annotation)
        )
    return found


def test_no_service_takes_a_row_as_an_open_mapping() -> None:
    found = [
        f"{path.relative_to(BACKEND_ROOT).as_posix()}::{entry}"
        for path in sorted((BACKEND_ROOT / "app" / "services").rglob("*.py"))
        if "__pycache__" not in path.parts
        for entry in open_row_parameters(path.read_text(encoding="utf-8"))
    ]
    assert found == [], "pass the typed row, not a mapping of its columns"


@pytest.mark.parametrize(
    "source",
    [
        "def f(agent_row: Mapping[str, object]) -> None: ...\n",
        "def f(*, agent_row: abc.Mapping[str, object]) -> None: ...\n",
        "class P:\n    def __call__(self, agent_row: dict[str, object]) -> None: ...\n",
    ],
)
def test_the_row_guard_flags_an_open_mapping(source: str) -> None:
    assert len(open_row_parameters(source)) == 1


@pytest.mark.parametrize(
    "source",
    [
        "def f(agent_row: AgentsRow) -> None: ...\n",
        "def f(changes: Mapping[str, object]) -> None: ...\n",
        "def f(row: Mapping[str, JsonValue]) -> None: ...\n",
    ],
)
def test_the_row_guard_accepts_a_typed_row(source: str) -> None:
    assert open_row_parameters(source) == []


# The installation's settings travel as ``Settings``: typed ``object``, a wrong value passes pyright
# and only fails where an attribute is first read.
def settings_as_object(source: str) -> list[str]:
    """``line:name`` for every parameter or annotated field named ``settings`` typed ``object``."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            arguments = node.args
            found.extend(
                f"{argument.lineno}:{node.name}"
                for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
                if argument.arg == "settings" and _is_object(argument.annotation)
            )
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "settings"
            and _is_object(node.annotation)
        ):
            found.append(f"{node.lineno}:settings")
    return found


def _is_object(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Name) and node.id == "object"


def test_no_module_of_the_app_takes_its_settings_as_an_object() -> None:
    found = [
        f"{module}:{entry}"
        for module in app_modules()
        for entry in settings_as_object((BACKEND_ROOT / module).read_text(encoding="utf-8"))
    ]
    assert found == [], "take the application's Settings"


@pytest.mark.parametrize(
    "source",
    [
        "def f(settings: object) -> None: ...\n",
        "def f(*, settings: object) -> None: ...\n",
        "class P:\n    def __call__(self, settings: object) -> None: ...\n",
        "class C:\n    settings: object\n",
    ],
)
def test_the_settings_guard_flags_an_object(source: str) -> None:
    assert len(settings_as_object(source)) == 1


@pytest.mark.parametrize(
    "source",
    [
        "def f(settings: Settings) -> None: ...\n",
        "def f(value: object) -> None: ...\n",
        "class C:\n    settings: RunSettings\n",
    ],
)
def test_the_settings_guard_accepts_the_settings_type(source: str) -> None:
    assert settings_as_object(source) == []
