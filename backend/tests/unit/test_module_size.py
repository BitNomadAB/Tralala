"""Backend modules stay small enough to read whole.

A module is measured in effective lines: every line that holds code, a docstring included, while a
blank line and a line that holds only a comment are not counted, as the frontend's ESLint
``max-lines`` counts (``skipBlankLines``, ``skipComments``). ``LIMITS`` names the modules held to a
limit today, each with its limit; a module joins the list when it is brought under the limit, and
a limit is never raised.
"""

from __future__ import annotations

import io
import tokenize
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MAX_LINES = 500
# ``<module relative to the backend>`` -> its limit in effective lines; the list only grows.
LIMITS: dict[str, int] = {
    "app/services/discussions.py": MAX_LINES,
}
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
    lines: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in _NOT_CODE:
            lines.update(range(token.start[0], token.end[0] + 1))
    return len(lines)


def over_limit(sizes: dict[str, int], limits: dict[str, int]) -> list[str]:
    """``<module>: <lines> > <limit>`` for each listed module above its limit."""
    return [
        f"{module}: {sizes[module]} > {limit}"
        for module, limit in limits.items()
        if sizes[module] > limit
    ]


def test_each_listed_module_stays_within_its_limit() -> None:
    sizes = {
        module: effective_lines((BACKEND_ROOT / module).read_text(encoding="utf-8"))
        for module in LIMITS
    }
    assert over_limit(sizes, LIMITS) == []


def test_every_limit_names_a_module_and_none_exceeds_the_maximum() -> None:
    assert [module for module in LIMITS if not (BACKEND_ROOT / module).is_file()] == []
    assert [module for module, limit in LIMITS.items() if limit > MAX_LINES] == []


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
