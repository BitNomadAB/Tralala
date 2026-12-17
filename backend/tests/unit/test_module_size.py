"""Backend modules and functions stay small enough to read whole.

A module is measured in effective lines: every line that holds code, a docstring included, while a
blank line and a line that holds only a comment are not counted, as the frontend's ESLint
``max-lines`` counts (``skipBlankLines``, ``skipComments``). Every module of ``app/`` (but the
generated rows) and of ``tools/`` holds at most ``MAX_LINES``, and every function's body (after its
docstring) at most ``MAX_FUNCTION_LINES``.

``OVERSIZED`` and ``LONG_FUNCTIONS`` name what was over its limit when the limit came; an entry
leaves its list once it is under the limit, and none joins. ``EXEMPT`` names the modules that hold
a catalogue or a document as code, and a function that builds a worker tool catalogue
(``CATALOGUE_BUILDER``) is exempt from the function limit by its name.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MAX_LINES = 500
MAX_FUNCTION_LINES = 80
_CATALOGUE = "the worker tool catalogue, one entry after another"
_DOCUMENT = "a document for agents written as code, one section after another"
# ``<module relative to the backend>`` -> why it is not held to the limits.
EXEMPT: dict[str, str] = {
    "app/api/llms_documents.py": _DOCUMENT,
    "app/api/mcp_protocol.py": "the MCP protocol's messages and their shapes, one after another",
    "app/services/agent_tools.py": _CATALOGUE,
    "app/services/loop_documents_generated.py": "the stored forms of the generated documents",
    "app/services/loop_generation_prompts.py": "the generation prompts, one text after another",
    "tools/dbgen/sqlcheck.py": "the build step's SQL checker, one statement form after another",
}
CATALOGUE_BUILDER = re.compile(r"^tool_catalog$|_tools$")
# Modules over ``MAX_LINES`` when the limit came; the list only shrinks.
OVERSIZED: frozenset[str] = frozenset(
    {
        "app/api/v1/loops.py",
        "app/repositories/sql/discussions.py",
        "app/services/agent_tools_decisions.py",
        "app/services/agent_tools_loops.py",
        "app/services/agent_tools_plan.py",
        "app/services/agent_tools_read.py",
        "app/services/agents.py",
        "app/services/auth.py",
        "app/services/auth_tokens.py",
        "app/services/boards.py",
        "app/services/cards.py",
        "app/services/connections.py",
        "app/services/loop_documents.py",
        "app/services/loop_generation.py",
        "app/services/loop_plans.py",
        "app/services/loop_qa.py",
        "app/services/loops.py",
        "app/services/mentions.py",
        "app/services/orchestrator.py",
        "app/services/poc_decisions.py",
        "app/services/private_log.py",
        "app/services/repo_snapshot.py",
        "app/services/repositories.py",
        "app/services/runs.py",
        "tools/dbgen/rules.py",
    }
)
# ``<module>::<qualified name>`` of the functions over ``MAX_FUNCTION_LINES`` when the limit came;
# the list only shrinks.
LONG_FUNCTIONS: frozenset[str] = frozenset(
    {
        "app/main.py::create_app",
        "app/services/__init__.py::Services.__init__",
        "app/services/agent_tools_fasttrack.py::_run_action",
        "app/services/agent_tools_read.py::_read_ticket",
        "app/services/agent_tools_tickets.py::create_ticket",
        "app/services/agents_probe.py::probe_connection",
        "app/services/cards_writes.py::insert_card",
        "app/services/discussion_ask.py::ask_participant",
        "app/services/discussion_messages.py::add_message",
        "app/services/loop_documents_review.py::record_review",
        "app/services/loop_documents_review.py::reset_scope",
        "app/services/loop_generation.py::LoopGenerationService._start",
        "app/services/loop_history.py::LoopHistoryService.import_legacy",
        "app/services/loop_history_snapshot.py::snapshot",
        "app/services/loop_plans_readiness.py::phase_views",
        "app/services/loop_qa.py::LoopQaService.decide",
        "app/services/loop_qa_cycles.py::ensure_qa_cycle",
        "app/services/loops.py::LoopService.confirm_all_ready_human_tickets",
        "app/services/orchestrator.py::Orchestrator._keep",
        "app/services/runs_rounds.py::record_round",
    }
)
_NOT_CODE = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
)


def effective_lines(source: str) -> int:
    """How many lines of ``source`` hold code: a token that spans lines (a docstring, a long
    string) counts each line it spans, a comment or a blank line none."""
    return len(_code_lines(source))


def _code_lines(source: str) -> set[int]:
    """The numbers of the lines of ``source`` that hold code."""
    lines: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in _NOT_CODE:
            lines.update(range(token.start[0], token.end[0] + 1))
    return lines


def function_lengths(source: str) -> dict[str, int]:
    """Each function's body in effective lines, after its docstring, by its qualified name
    (``Class.method``, ``outer.inner``); a nested function counts in its outer one as well."""
    lines = _code_lines(source)
    lengths: dict[str, int] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                body = child.body
                first = body[0]
                if (
                    len(body) > 1
                    and isinstance(first, ast.Expr)
                    and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)
                ):
                    first = body[1]
                end = child.end_lineno or first.lineno
                name = f"{prefix}{child.name}"
                lengths[name] = len([line for line in lines if first.lineno <= line <= end])
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(ast.parse(source), "")
    return lengths


def over_limit(sizes: dict[str, int], limits: dict[str, int]) -> list[str]:
    """``<module>: <lines> > <limit>`` for each listed module above its limit."""
    return [
        f"{module}: {sizes[module]} > {limit}"
        for module, limit in limits.items()
        if sizes[module] > limit
    ]


def backend_modules(root: Path = BACKEND_ROOT) -> list[str]:
    """Every module of ``app/`` but the generated rows, and of ``tools/``."""
    return [
        path.relative_to(root).as_posix()
        for top in ("app", "tools")
        for path in sorted((root / top).rglob("*.py"))
        if "__pycache__" not in path.parts and "generated" not in path.parts
    ]


def _sources() -> dict[str, str]:
    return {
        module: (BACKEND_ROOT / module).read_text(encoding="utf-8")
        for module in backend_modules()
        if module not in EXEMPT
    }


def test_every_module_is_within_the_limit_or_listed() -> None:
    sizes = {module: effective_lines(source) for module, source in _sources().items()}
    limits = {module: MAX_LINES for module in sizes if module not in OVERSIZED}
    assert over_limit(sizes, limits) == [], "split the module by what it does"
    under = sorted(module for module in OVERSIZED if sizes.get(module, 0) <= MAX_LINES)
    assert under == [], "within the limit now: remove it from OVERSIZED"


def test_every_function_is_within_the_limit_or_listed() -> None:
    lengths = {
        f"{module}::{name}": length
        for module, source in _sources().items()
        for name, length in function_lengths(source).items()
        if not CATALOGUE_BUILDER.search(name.rsplit(".", 1)[-1])
    }
    over = sorted(
        f"{name}: {length} > {MAX_FUNCTION_LINES}"
        for name, length in lengths.items()
        if length > MAX_FUNCTION_LINES and name not in LONG_FUNCTIONS
    )
    assert over == [], "split the function into named steps"
    under = sorted(name for name in LONG_FUNCTIONS if lengths.get(name, 0) <= MAX_FUNCTION_LINES)
    assert under == [], "within the limit now: remove it from LONG_FUNCTIONS"


def test_every_exemption_names_a_module() -> None:
    modules = set(backend_modules())
    assert sorted(set(EXEMPT) - modules) == []
    assert sorted(OVERSIZED & set(EXEMPT)) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f():\n    return 1\n", {"f": 1}),
        ('def f():\n    """Doc\n\n    more."""\n    x = 1\n\n    return x\n', {"f": 2}),
        ('def f():\n    """Only a docstring."""\n', {"f": 1}),
        (
            "class C:\n    def m(self):\n        def inner():\n            return 1\n"
            "        return inner()\n",
            {"C.m": 3, "C.m.inner": 1},
        ),
    ],
)
def test_a_function_is_measured_by_its_body(source: str, expected: dict[str, int]) -> None:
    assert function_lengths(source) == expected


@pytest.mark.parametrize(
    ("name", "builds"),
    [("tool_catalog", True), ("plan_tools", True), ("tools_md", False), ("read_tool", False)],
)
def test_a_catalogue_builder_is_known_by_its_name(name: str, builds: bool) -> None:
    assert bool(CATALOGUE_BUILDER.search(name)) is builds


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("", 0),
        ("x = 1\n", 1),
        ("x = 1\n\n\ny = 2\n", 2),
        ("# a comment\nx = 1  # and a trailing one\n    # indented comment\n", 1),
        ('def f():\n    """One\n\n    two."""\n    return 1\n', 5),
        ("call(\n    1,\n\n    2,\n)\n", 4),
        ("text = '''a\n\nb'''\n", 3),
    ],
)
def test_effective_lines_count_code_and_skip_blank_and_comment_lines(
    source: str, expected: int
) -> None:
    assert effective_lines(source) == expected


def test_a_module_above_its_limit_is_named() -> None:
    sizes = {"app/a.py": 501, "app/b.py": 500}
    limits = {"app/a.py": 500, "app/b.py": 500}
    assert over_limit(sizes, limits) == ["app/a.py: 501 > 500"]
