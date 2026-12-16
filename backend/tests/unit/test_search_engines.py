"""No installation asks to be listed by a search engine.

An installation is nobody's public site: what a crawler could reach without signing in is the
sign-in page, the API documentation and the guide for AI clients. Every tier that answers says so
with the same words: the backend on every response, the web server on what it serves itself, the
dev server likewise, and the shell as a robots meta for a crawler that only reads the page.
``/robots.txt`` stays the backend's ``404``; the header is what a crawler obeys on every address.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from app.core.security import SEARCH_ENGINES, answer_headers

REPO_ROOT = Path(__file__).resolve().parents[3]


def _text(relative: str) -> str:
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def test_a_crawler_is_told_not_to_list_and_not_to_follow() -> None:
    assert SEARCH_ENGINES == "noindex, nofollow"


@pytest.mark.parametrize(
    "path", ["/", "/api/v1/health", "/api/v1/boards", "/mcp", "/llms.txt", "/docs", "/robots.txt"]
)
def test_the_backend_says_it_whatever_the_address(path: str) -> None:
    assert answer_headers(path)["X-Robots-Tag"] == SEARCH_ENGINES


@pytest.mark.parametrize("path", ["/api/v1/boards", "/api/v1/health", "/api/", "/mcp"])
def test_an_answer_of_the_api_or_of_the_mcp_endpoint_is_never_stored(path: str) -> None:
    assert answer_headers(path)["Cache-Control"] == "no-store"


@pytest.mark.parametrize("path", ["/", "/llms.txt", "/docs", "/mcp/other", "/apix"])
def test_another_answer_says_nothing_about_storing(path: str) -> None:
    assert "Cache-Control" not in answer_headers(path)


def test_every_answer_carries_the_same_protective_headers() -> None:
    assert answer_headers("/llms.txt") == {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": SEARCH_ENGINES,
    }


def _functions_that_call(source: str, name: str) -> set[str]:
    """The functions of ``source`` whose own body calls ``name``."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Call)
                    and isinstance(inner.func, ast.Name)
                    and inner.func.id == name
                ):
                    found.add(node.name)
    return found


def test_the_request_middleware_and_every_error_answer_carry_them() -> None:
    """The middleware sets them on what a route answers. An error answered outside it (a body
    over the limit, an exception nothing handled) is built by ``_error_response``, as every
    error is, so it carries them itself. Nothing else in the module writes one of these headers."""
    main = _text("backend/app/main.py")
    callers = _functions_that_call(main, "answer_headers")
    assert {"observability", "_error_response"} <= callers
    for header in answer_headers("/api/v1/boards"):
        assert header not in main


def test_every_error_the_application_answers_is_built_by_the_one_function() -> None:
    main = ast.parse(_text("backend/app/main.py"))
    handlers = [
        node
        for node in ast.walk(main)
        if isinstance(node, ast.AsyncFunctionDef)
        and any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr == "exception_handler"
            for decorator in node.decorator_list
        )
    ]
    assert handlers
    for handler in handlers:
        assert "_error_response" in {
            inner.func.id
            for inner in ast.walk(handler)
            if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name)
        }, handler.name


def test_the_web_server_sends_it_for_the_whole_origin() -> None:
    caddyfile = _text("frontend/Caddyfile")
    # The first ``header { ... }`` block of the site is the policy for every response.
    block = re.search(r"^\theader \{\n(.*?)^\t\}", caddyfile, re.MULTILINE | re.DOTALL)
    assert block is not None
    lines = [line.strip() for line in block.group(1).splitlines()]
    assert f'X-Robots-Tag "{SEARCH_ENGINES}"' in lines


def test_the_dev_server_sends_it_too() -> None:
    assert f'"X-Robots-Tag": "{SEARCH_ENGINES}"' in _text("frontend/vite.config.ts")


def test_the_shell_carries_it_as_a_robots_meta() -> None:
    shell = _text("frontend/index.html")
    assert f'<meta name="robots" content="{SEARCH_ENGINES}" />' in shell
