"""A name with a leading underscore stays in its module: what several modules share is a public
name of a module of its own, so it is visible and can be guarded.

This guard reads every ``from ... import`` in ``app/`` and refuses a private name (one leading
underscore) taken from another module. ``PRIVATE_IMPORTS`` lists the imports that still do, each
with its reason; the list only shrinks, and an entry that no longer matches an import fails too.
Ruff's ``PLC2701`` cannot hold this line: it lets a module import another one's private name when
both sit in the same package, which every import here does.
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
APP = BACKEND_ROOT / "app"

_HANDLER = (
    "the catalogue maps each tool to its handler, which the worker-catalogue guard reads by this "
    "name; making the handlers public is a change of its own"
)
_DISCUSSIONS = (
    "the discussion tools are being restructured beside this change; they take the public names "
    "of agent_tools_args after it"
)
# Each entry is ``<file>::<module>.<name>``, with its reason; the list only shrinks.
PRIVATE_IMPORTS: dict[str, str] = {
    "app/services/agent_tools.py::.agent_tools_read._read_board": _HANDLER,
    "app/services/agent_tools.py::.agent_tools_read._read_ticket": _HANDLER,
    "app/services/agent_tools.py::.agent_tools_write._assign_ticket": _HANDLER,
    "app/services/agent_tools.py::.agent_tools_write._create_loop": _HANDLER,
    "app/services/agent_tools.py::.agent_tools_write._move_ticket": _HANDLER,
    "app/services/agent_tools.py::.agent_tools_write._run_analysis": _HANDLER,
    "app/services/agent_tools.py::.agent_tools_write._run_roadmap": _HANDLER,
    "app/services/agent_tools.py::.agent_tools_write._write_info": _HANDLER,
    "app/services/agent_tools_write.py::.agent_tools_read._ticket_location": (
        "where a Ticket sits, which the read and the move tools both answer with; it is not an "
        "argument helper"
    ),
    "app/services/agent_tools_discussions.py::.agent_tools_read._require": _DISCUSSIONS,
    "app/services/agent_tools_discussions.py::.agent_tools_read._text": _DISCUSSIONS,
    "app/services/agent_tools_discussions.py::.agent_tools_read._whole_number": _DISCUSSIONS,
    "app/services/agent_tools_discussions.py::.agent_tools_write._seconds_since": _DISCUSSIONS,
}


def private_imports(source: str) -> list[str]:
    """``<module>.<name>`` of every private name ``source`` imports from another module."""
    return [
        f"{'.' * node.level}{node.module or ''}.{alias.name}"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name.startswith("_") and not alias.name.startswith("__")
    ]


def _found() -> set[str]:
    return {
        f"{path.relative_to(BACKEND_ROOT).as_posix()}::{name}"
        for path in sorted(APP.rglob("*.py"))
        for name in private_imports(path.read_text(encoding="utf-8"))
    }


def test_no_module_imports_another_modules_private_name() -> None:
    assert sorted(_found() - set(PRIVATE_IMPORTS)) == []


def test_every_listed_private_import_still_exists() -> None:
    assert sorted(set(PRIVATE_IMPORTS) - _found()) == []


def test_the_guard_reads_relative_and_absolute_imports() -> None:
    source = (
        "from .agent_tools_read import ToolArguments, _text\n"
        "from app.services.loops import _check\n"
        "from __future__ import annotations\n"
        "from .x import __all__\n"
    )
    assert private_imports(source) == [".agent_tools_read._text", "app.services.loops._check"]
