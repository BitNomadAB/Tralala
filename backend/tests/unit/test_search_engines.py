"""No installation asks to be listed by a search engine.

An installation is nobody's public site: what a crawler could reach without signing in is the
sign-in page, the API documentation and the guide for AI clients. Every tier that answers says so
with the same words: the backend on every response, the web server on what it serves itself, the
dev server likewise, and the shell as a robots meta for a crawler that only reads the page.
``/robots.txt`` stays the backend's ``404``; the header is what a crawler obeys on every address.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.core.security import SEARCH_ENGINES

REPO_ROOT = Path(__file__).resolve().parents[3]


def _text(relative: str) -> str:
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def test_a_crawler_is_told_not_to_list_and_not_to_follow() -> None:
    assert SEARCH_ENGINES == "noindex, nofollow"


def test_the_backend_sends_it_on_every_response() -> None:
    middleware = _text("backend/app/main.py")
    assert 'response.headers["X-Robots-Tag"] = SEARCH_ENGINES' in middleware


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
