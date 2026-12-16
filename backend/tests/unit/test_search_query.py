"""The escaping of a person's search words into an FTS5 ``MATCH`` expression, which the Ticket
search and the Loop history search share; the guard below refuses a second definition of it in
``app/``.
"""

from __future__ import annotations

import ast
from pathlib import Path

from app.services.search_query import fts_query

APP = Path(__file__).resolve().parents[2] / "app"


def test_each_word_is_a_quoted_prefix_and_the_words_are_joined_by_and() -> None:
    assert fts_query("doc bug") == '"doc"* AND "bug"*'


def test_a_quote_cannot_close_the_phrase() -> None:
    assert fts_query('say "hi" there') == '"say"* AND " hi "* AND "there"*'
    assert fts_query('"') == '" "*'


def test_operators_and_syntax_stay_inside_their_phrase() -> None:
    assert fts_query("a OR b NOT c") == '"a"* AND "OR"* AND "b"* AND "NOT"* AND "c"*'
    assert fts_query("title:x* (y) ^z -w") == '"title:x*"* AND "(y)"* AND "^z"* AND "-w"*'


def test_empty_text_and_whitespace_give_an_empty_expression() -> None:
    assert fts_query("") == ""
    assert fts_query("  \t\n ") == ""


def _definitions(tree: ast.Module) -> int:
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == "fts_query"
    )


def test_only_one_module_defines_the_search_escaping() -> None:
    defining = sorted(
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if _definitions(ast.parse(path.read_text(encoding="utf-8")))
    )
    assert defining == ["services/search_query.py"]
