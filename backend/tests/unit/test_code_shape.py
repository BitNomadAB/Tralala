"""Code-shape guards over ``app/`` (GCS-T17), each with fixtures that prove it fails.

1. SQL text is fixed at import time. An f-string that reads as SQL may only interpolate a
   module-level or imported name, a call to one of the ``app.core.sql`` helpers (each checks an
   identifier against an allowed tuple), or a local name whose every assignment is built from those
   and literals (a choice between two fixed fragments included); ``%`` and ``.format`` never build
   SQL. ``python -m tools.dbgen`` compiles every statement, so this keeps request data out of the
   statement text as well as out of the binds.
2. No bare ``threading.Thread``: background work runs on the executors the services own, and the
   listed exceptions say why they are threads.
3. No ``print``: output goes through logging.
4. A serializer (a function named ``serialize...`` or ``..._entry``) builds its answer field by
   field and never copies a whole row with ``asdict``: a column a migration adds would otherwise
   reach every reader without a decision (SE038). The listed exceptions answer through a
   ``DeclaredOutModel``, which drops what it does not declare, and say so.
5. Ruff's ``PLR0913`` refuses a function of more than five parameters. The modules
   ``pyproject.toml`` exempts by name each still hold such a function, so the list only shrinks.
6. A service takes its default clock and id source from ``app.core.dates.utc_moment`` and
   ``app.core.identifiers.new_uuid``; no service module defines its own ``_now`` or ``_new_id``.
7. No section-banner comment (``# --- reads ---``): a module that needs one to be read holds
   more than one thing, and is split instead.
8. Every clock a service is handed is an ``app.core.dates.Clock``, a function that gives the
   moment; the moment becomes text where it is stored (``iso_utc``), so whoever builds a service
   hands every one the same kind of clock. A parameter, a field or a property named ``clock``,
   ``now`` or ``timestamp`` that is a function, and a ``Callable[[], datetime]`` under any name,
   is annotated ``Clock``; the listed exceptions say why theirs is another kind of clock.

A route declared ``async def`` that blocks the event loop is refused by ``test_async_routes.py``
(GCS-T14), and hand-built JSON log lines by the logging guard (GCS-T13).
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
APP = BACKEND_ROOT / "app"

SQL_WORDS = re.compile(
    r"\b(SELECT|INSERT INTO|UPDATE|DELETE FROM|WHERE|PRAGMA|CREATE|DROP|ALTER TABLE|VALUES)\b"
)
SQL_HELPERS = frozenset({"column_list", "identifier", "assignments", "insert_columns", "where"})

# Each exception names the file and the reason; the lists only shrink.
THREAD_EXCEPTIONS: dict[str, str] = {
    "app/services/backup_scheduler.py": "one long-lived daemon that wakes on a timer",
    "app/services/log_store.py": "one long-lived daemon that writes the log's queue in batches",
}
SQL_EXCEPTIONS: dict[str, str] = {
    "app/core/sql.py": "the helpers themselves join the fragments of the caller's allowed tuples",
}
# A serializer is a function whose name says it builds an answer.
SERIALIZER_NAME = re.compile(r"^serialize|_entry$")
_DECLARED_DISCUSSIONS = (
    "the discussions' answers pass through their DeclaredOutModel, which drops an undeclared "
    "column; the row is still copied whole"
)
# Each exception names the file and the function, with the reason; the list only shrinks.
ASDICT_EXCEPTIONS: dict[str, str] = {
    "app/services/discussion_views.py::message_entry": _DECLARED_DISCUSSIONS,
    "app/services/runs_views.py::round_entry": _DECLARED_DISCUSSIONS,
}


def _modules() -> list[Path]:
    return sorted(path for path in APP.rglob("*.py") if "generated" not in path.parts)


def _relative(path: Path) -> str:
    return path.relative_to(BACKEND_ROOT).as_posix()


def _is_sql(node: ast.JoinedStr | ast.Constant) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and bool(SQL_WORDS.search(node.value))
    return any(
        isinstance(part, ast.Constant)
        and isinstance(part.value, str)
        and SQL_WORDS.search(part.value)
        for part in node.values
    )


def _is_helper_call(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "sql"
        and node.func.attr in SQL_HELPERS
    )


def _module_names(tree: ast.Module) -> set[str]:
    """Names bound at import time: module-level assignments and imports."""
    names: set[str] = set()
    for statement in tree.body:
        targets: list[ast.expr] = []
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        elif isinstance(statement, ast.Import | ast.ImportFrom):
            names.update((alias.asname or alias.name).split(".")[0] for alias in statement.names)
        for target in targets:
            names.update(node.id for node in ast.walk(target) if isinstance(node, ast.Name))
    return names


def _fixed(node: ast.expr, known: set[str]) -> bool:
    """Built only from literals, known fixed names and the SQL helpers."""
    if isinstance(node, ast.Constant) or _is_helper_call(node):
        return True
    if isinstance(node, ast.Name):
        return node.id in known
    if isinstance(node, ast.IfExp):
        return _fixed(node.body, known) and _fixed(node.orelse, known)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _fixed(node.left, known) and _fixed(node.right, known)
    if isinstance(node, ast.JoinedStr):
        return all(
            _fixed(part.value, known)
            for part in node.values
            if isinstance(part, ast.FormattedValue)
        )
    return False


def _fixed_locals(function: ast.AST, module_names: set[str]) -> set[str]:
    """Local names whose every assignment in the function is fixed text."""
    assignments: dict[str, list[ast.expr]] = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments.setdefault(target.id, []).append(node.value)
                elif _is_helper_call(node.value):
                    for name in ast.walk(target):
                        if isinstance(name, ast.Name):
                            assignments.setdefault(name.id, []).append(node.value)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            assignments.setdefault(node.target.id, []).append(node.value)
    fixed: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, values in assignments.items():
            known = module_names | fixed
            if name not in fixed and all(_fixed(value, known) for value in values):
                fixed.add(name)
                changed = True
    return fixed


def sql_findings(source: str) -> list[str]:
    """Every place SQL text is built from something that is not fixed at import time."""
    tree = ast.parse(source)
    module_names = _module_names(tree)
    allowed: dict[int, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            local = _fixed_locals(node, module_names)
            for inner in ast.walk(node):
                allowed.setdefault(id(inner), set()).update(local)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr) and _is_sql(node):
            for part in node.values:
                if not isinstance(part, ast.FormattedValue):
                    continue
                value = part.value
                if _fixed(value, module_names | allowed.get(id(value), set())):
                    continue
                found.append(f"line {node.lineno}: {{{ast.unparse(value)}}}")
        elif (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Mod)
            and isinstance(node.left, ast.Constant)
            and _is_sql(node.left)
        ):
            found.append(f"line {node.lineno}: SQL built with %")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format"
            and isinstance(node.func.value, ast.Constant)
            and _is_sql(node.func.value)
        ):
            found.append(f"line {node.lineno}: SQL built with .format")
    return found


def thread_findings(source: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name == "Thread":
                found.append(f"line {node.lineno}: Thread(...)")
    return found


def print_findings(source: str) -> list[str]:
    return [
        f"line {node.lineno}: print(...)"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "print"
    ]


def _calls_asdict(function: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "asdict")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "asdict")
        )
        for node in ast.walk(function)
    )


def asdict_findings(source: str) -> list[str]:
    """The serializers in ``source`` that copy a row with ``asdict``, by name."""
    return [
        node.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and SERIALIZER_NAME.search(node.name)
        and _calls_asdict(node)
    ]


@pytest.mark.parametrize("path", _modules(), ids=_relative)
def test_sql_text_is_fixed_at_import_time(path: Path) -> None:
    if _relative(path) in SQL_EXCEPTIONS:
        return
    found = sql_findings(path.read_text(encoding="utf-8"))
    assert not found, f"{_relative(path)} builds SQL from runtime values: {found}"


@pytest.mark.parametrize("path", _modules(), ids=_relative)
def test_no_bare_thread(path: Path) -> None:
    found = thread_findings(path.read_text(encoding="utf-8"))
    if _relative(path) in THREAD_EXCEPTIONS:
        assert found, f"{_relative(path)} starts no thread any more: remove its exception"
        return
    assert not found, f"{_relative(path)} starts a bare thread: {found}"


@pytest.mark.parametrize("path", _modules(), ids=_relative)
def test_no_print(path: Path) -> None:
    found = print_findings(path.read_text(encoding="utf-8"))
    assert not found, f"{_relative(path)} prints instead of logging: {found}"


@pytest.mark.parametrize("path", _modules(), ids=_relative)
def test_no_serializer_copies_a_whole_row(path: Path) -> None:
    found = {
        f"{_relative(path)}::{name}"
        for name in asdict_findings(path.read_text(encoding="utf-8"))
    }
    listed = {key for key in ASDICT_EXCEPTIONS if key.startswith(f"{_relative(path)}::")}
    assert found <= listed, f"serializers copy a whole row with asdict: {sorted(found - listed)}"
    assert listed <= found, f"build field by field now: remove their exception: {listed - found}"


def test_the_exception_lists_name_existing_files() -> None:
    names = {_relative(path) for path in _modules()}
    assert set(THREAD_EXCEPTIONS) <= names
    assert set(SQL_EXCEPTIONS) <= names
    assert {key.split("::")[0] for key in ASDICT_EXCEPTIONS} <= names
    assert {key.split("::")[0] for key in CLOCK_EXCEPTIONS} <= names


@pytest.mark.parametrize(
    "source",
    [
        'def f(name):\n    return text(f"SELECT * FROM {name}")\n',
        "def f(q):\n    return f\"SELECT id FROM cards WHERE title = '{q}'\"\n",
        'def f(q):\n    return text("SELECT * FROM cards WHERE id = %s" % q)\n',
        'def f(q):\n    return "DELETE FROM cards WHERE id = {}".format(q)\n',
        'def f(self):\n    return f"UPDATE cards SET {self.column} = 1"\n',
        'def f(q):\n    joins = ""\n    joins += q\n    return f"SELECT 1 FROM c{joins}"\n',
    ],
)
def test_the_sql_guard_flags_runtime_values(source: str) -> None:
    assert sql_findings(source)


@pytest.mark.parametrize(
    "source",
    [
        '_COLUMNS = "id, name"\n_Q = text(f"SELECT {_COLUMNS} FROM lists")\n',
        'def f(cols):\n    return text(f"SELECT {sql.column_list(cols)} FROM cards")\n',
        "def f(c, a):\n    name = sql.identifier(c, a)\n"
        '    return f"UPDATE loops SET {name} = 1"\n',
        'def f(q):\n    return f"Search for {q} returned nothing"\n',
        'from .sqlite import LIMIT\n_Q = f"PRAGMA busy_timeout={LIMIT}"\n',
        '_J = "x"\ndef f(q):\n    d = "DESC" if q else "ASC"\n    j = _J if q else ""\n'
        '    return f"SELECT 1 FROM c{j} ORDER BY a {d}"\n',
    ],
)
def test_the_sql_guard_accepts_fixed_text(source: str) -> None:
    assert not sql_findings(source)


@pytest.mark.parametrize(
    "source",
    [
        "import threading\nthreading.Thread(target=run).start()\n",
        "from threading import Thread\nThread(target=run).start()\n",
    ],
)
def test_the_thread_guard_flags_a_thread(source: str) -> None:
    assert thread_findings(source)


def test_the_thread_guard_accepts_an_executor() -> None:
    assert not thread_findings("ThreadPoolExecutor(max_workers=2).submit(run)\n")


def test_the_print_guard_flags_print_and_accepts_logging() -> None:
    assert print_findings("print('hello')\n")
    assert not print_findings("logger.info('hello')\n")


@pytest.mark.parametrize(
    "source",
    [
        "def serialize_job(job):\n    return dict(asdict(job))\n",
        "def message_entry(row):\n    entry = dataclasses.asdict(row)\n    return entry\n",
        "class S:\n    def serialize(self, row):\n        return {**asdict(row)}\n",
    ],
)
def test_the_asdict_guard_flags_a_serializer_that_copies_a_row(source: str) -> None:
    assert asdict_findings(source)


@pytest.mark.parametrize(
    "source",
    [
        "def serialize_job(job):\n    return {'id': job.id, 'status': job.status}\n",
        "def add(self, row):\n    self.connection.execute(_INSERT, asdict(row))\n",
    ],
)
def test_the_asdict_guard_accepts_a_declared_answer_and_a_write(source: str) -> None:
    assert not asdict_findings(source)


MAX_PARAMETERS = 5


def _counted(function: ast.FunctionDef | ast.AsyncFunctionDef, *, method: bool) -> int:
    """The parameters Ruff's ``PLR0913`` counts: neither ``*args`` nor ``**kwargs``, nor a
    method's ``self`` or ``cls``, nor a name that starts with ``_``."""
    arguments = function.args
    names = [argument.arg for argument in (*arguments.posonlyargs, *arguments.args)]
    if method and names and names[0] in {"self", "cls"}:
        names = names[1:]
    names += [argument.arg for argument in arguments.kwonlyargs]
    return len([name for name in names if not name.startswith("_")])


def many_parameter_functions(source: str) -> list[str]:
    """The functions in ``source`` that take more than ``MAX_PARAMETERS`` parameters."""
    found: list[str] = []

    def visit(node: ast.AST, *, in_class: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                if _counted(child, method=in_class) > MAX_PARAMETERS:
                    found.append(child.name)
                visit(child, in_class=False)
            else:
                visit(child, in_class=isinstance(child, ast.ClassDef))

    visit(ast.parse(source), in_class=False)
    return found


def exempt_from_parameter_limit() -> list[str]:
    """The modules ``pyproject.toml`` exempts from ``PLR0913`` by name (not by a pattern)."""
    config = tomllib.loads((BACKEND_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    ignores: dict[str, list[str]] = config["tool"]["ruff"]["lint"]["per-file-ignores"]
    return [
        module for module, rules in ignores.items() if "PLR0913" in rules and "*" not in module
    ]


def test_every_module_exempt_from_the_parameter_limit_still_needs_it() -> None:
    exempt = exempt_from_parameter_limit()
    assert "app/services/loops.py" in exempt
    missing = [module for module in exempt if not (BACKEND_ROOT / module).is_file()]
    assert missing == [], "remove the exemption of a module that is gone"
    grouped = [
        module
        for module in exempt
        if not many_parameter_functions((BACKEND_ROOT / module).read_text(encoding="utf-8"))
    ]
    assert grouped == [], "its functions take grouped values now: remove its PLR0913 exemption"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f(a, b, c, d, e, f): ...\n", ["f"]),
        ("def f(a, b, c, d, *, e, f): ...\n", ["f"]),
        ("class C:\n    def m(self, a, b, c, d, e, f): ...\n", ["m"]),
        ("def f(a, b, c, d, e): ...\n", []),
        ("class C:\n    def m(self, a, b, c, d, e): ...\n", []),
        ("def f(a, b, c, d, e, *args, **kwargs): ...\n", []),
        ("def f(a, b, c, d, e, _f): ...\n", []),
    ],
)
def test_the_parameter_count_follows_ruff(source: str, expected: list[str]) -> None:
    assert many_parameter_functions(source) == expected


OWN_DEFAULTS = frozenset({"_now", "_new_id"})


def own_default_findings(source: str) -> list[str]:
    """The module-level functions in ``source`` that redefine a shared default."""
    return [
        f"line {node.lineno}: {node.name}"
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in OWN_DEFAULTS
    ]


@pytest.mark.parametrize(
    "path", sorted((APP / "services").rglob("*.py")), ids=_relative
)
def test_no_service_defines_its_own_clock_or_id_default(path: Path) -> None:
    found = own_default_findings(path.read_text(encoding="utf-8"))
    assert not found, f"{_relative(path)}: use app.core.dates / app.core.identifiers: {found}"


def test_the_default_guard_flags_a_module_level_copy_only() -> None:
    assert own_default_findings("def _now():\n    return datetime.now(UTC)\n")
    assert own_default_findings("def _new_id():\n    return str(uuid4())\n")
    assert not own_default_findings("class S:\n    def _now(self):\n        return 1\n")


CLOCK_NAMES = frozenset({"clock", "now", "timestamp"})
CLOCK_ALIAS = "Clock"
# ``<module>::<owner>.<name>`` of a clock that is not a ``Clock``, with the reason; the list only
# shrinks.
CLOCK_EXCEPTIONS: dict[str, str] = {
    "app/services/log_store.py::LogStore.drain.clock": (
        "a monotonic count of seconds held against a deadline, not the moment it is"
    ),
}


def _names_callable(annotation: ast.expr) -> bool:
    return any(
        (isinstance(node, ast.Name) and node.id == "Callable")
        or (isinstance(node, ast.Attribute) and node.attr == "Callable")
        for node in ast.walk(annotation)
    )


def _spells_out_a_clock(annotation: ast.expr) -> bool:
    """``Callable[[], datetime]``: a clock under any name, written without its alias."""
    return ast.unparse(annotation).replace(" ", "") in {
        "Callable[[],datetime]",
        "Callable[[],datetime.datetime]",
    }


def _annotated(tree: ast.Module) -> list[tuple[str, str, ast.expr]]:
    """``(where, name, annotation)`` of every parameter (``Class.function.parameter``), every
    field of a class (``Class.field``) and every function named like a clock, by its return
    (``Class.function``)."""
    found: list[tuple[str, str, ast.expr]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                where = f"{prefix}{child.name}"
                arguments = child.args
                found.extend(
                    (f"{where}.{argument.arg}", argument.arg, argument.annotation)
                    for argument in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)
                    if argument.annotation is not None
                )
                if child.name in CLOCK_NAMES and child.returns is not None:
                    found.append((where, child.name, child.returns))
                visit(child, f"{where}.")
            elif isinstance(child, ast.ClassDef):
                where = f"{prefix}{child.name}"
                found.extend(
                    (f"{where}.{statement.target.id}", statement.target.id, statement.annotation)
                    for statement in child.body
                    if isinstance(statement, ast.AnnAssign)
                    and isinstance(statement.target, ast.Name)
                )
                visit(child, f"{where}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def clock_findings(source: str) -> list[str]:
    """Where each clock in ``source`` is that is not annotated ``Clock``: a parameter, a field
    or a function named like a clock that is a function, a ``clock`` of any other type, and a
    ``Callable[[], datetime]`` under any name."""
    found: list[str] = []
    for where, name, annotation in _annotated(ast.parse(source)):
        if isinstance(annotation, ast.Name) and annotation.id == CLOCK_ALIAS:
            continue
        if (
            name == "clock"
            or (name in CLOCK_NAMES and _names_callable(annotation))
            or _spells_out_a_clock(annotation)
        ):
            found.append(where)
    return found


@pytest.mark.parametrize(
    "path", sorted((APP / "services").rglob("*.py")), ids=_relative
)
def test_every_service_clock_is_a_clock(path: Path) -> None:
    found = {
        f"{_relative(path)}::{name}" for name in clock_findings(path.read_text(encoding="utf-8"))
    }
    listed = {key for key in CLOCK_EXCEPTIONS if key.startswith(f"{_relative(path)}::")}
    assert found <= listed, f"annotate each clock with Clock: {sorted(found - listed)}"
    assert listed <= found, f"a Clock now: remove its exception: {sorted(listed - found)}"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f(clock: Callable[[], str]): ...\n", ["f.clock"]),
        ("def f(*, now: Callable[[], datetime] = utc_moment): ...\n", ["f.now"]),
        ("class C:\n    timestamp: Callable[[], str]\n", ["C.timestamp"]),
        ("def f(when: Callable[[], datetime]): ...\n", ["f.when"]),
        ("class P:\n    def clock(self) -> Callable[[], str]: ...\n", ["P.clock"]),
        (
            "class S:\n    def __init__(self, *, clock: Callable[[], str] = utcnow): ...\n",
            ["S.__init__.clock"],
        ),
        ("def f(clock: Moments): ...\n", ["f.clock"]),
        ("def f(clock: Clock, now: str, new_id: Callable[[], str]): ...\n", []),
        ("class C:\n    clock: Clock\n    timestamp: str\n", []),
        ("class P:\n    def clock(self) -> Clock: ...\n", []),
    ],
)
def test_the_clock_guard_names_a_clock_that_is_not_a_clock(
    source: str, expected: list[str]
) -> None:
    assert clock_findings(source) == expected


BANNER = re.compile(r"^\s*# ?(---|===)")


def banner_findings(source: str) -> list[str]:
    """The lines of ``source`` that are a section-banner comment."""
    return [
        f"line {number}: {line.strip()}"
        for number, line in enumerate(source.splitlines(), start=1)
        if BANNER.match(line)
    ]


@pytest.mark.parametrize("path", _modules(), ids=_relative)
def test_no_section_banner(path: Path) -> None:
    found = banner_findings(path.read_text(encoding="utf-8"))
    assert not found, f"{_relative(path)} is cut into sections by banners: {found}"


@pytest.mark.parametrize(
    "source",
    ["# --- reads ---\n", "    # --- helpers -----\n", "#=== QA ===\n", "# ---\n"],
)
def test_the_banner_guard_flags_a_banner(source: str) -> None:
    assert banner_findings(source)


@pytest.mark.parametrize(
    "source",
    ["# A comment that says why.\n", "x = 1  # --- trailing\n", "# -- two dashes\n"],
)
def test_the_banner_guard_accepts_a_comment(source: str) -> None:
    assert not banner_findings(source)
