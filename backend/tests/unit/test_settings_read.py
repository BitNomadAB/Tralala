"""A setting the installation accepts has an effect, and the limits agents are told are the ones
the routes keep.

``Settings`` is the single point of configuration: a field nothing in ``app/`` reads is accepted
from the environment and does nothing. And ``/llms/rest.md`` may only state one cap for list pages
when every listing route keeps that cap.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from app.api.llms_documents import rest_md
from app.core.config import Settings

APP = Path(__file__).resolve().parents[2] / "app"
CONFIG = APP / "core" / "config.py"
API = APP / "api"
PAGE_CAP_CLAIM = re.compile(r"list pages at\s+(\d+)\s+items")


def _fields(tree: ast.Module) -> set[str]:
    """The fields ``Settings`` declares in ``config.py``."""
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Settings":
            return {
                item.target.id
                for item in node.body
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
            }
    raise AssertionError("config.py declares no Settings")


def _read(node: ast.AST) -> str | None:
    """The attribute ``node`` reads: ``x.name``, or ``getattr(x, "name", ...)``."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    ):
        return node.args[1].value
    return None


def _attributes_read() -> set[str]:
    return {
        name
        for path in APP.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if (name := _read(node)) is not None
    }


def test_every_setting_is_read_somewhere_in_the_app() -> None:
    fields = _fields(ast.parse(CONFIG.read_text(encoding="utf-8")))
    assert {"data_dir", "secret_key", "bulk_limit"} <= fields
    assert sorted(fields - _attributes_read()) == []


def _limit_caps(tree: ast.Module) -> list[int]:
    """The ``le`` of every ``Query(...)`` that bounds a parameter named ``limit``."""
    caps: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.arg) or node.arg != "limit" or node.annotation is None:
            continue
        for call in ast.walk(node.annotation):
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)):
                continue
            if call.func.id != "Query":
                continue
            caps.extend(
                keyword.value.value
                for keyword in call.keywords
                if keyword.arg == "le"
                and isinstance(keyword.value, ast.Constant)
                and isinstance(keyword.value.value, int)
            )
    return caps


def test_the_rest_document_states_no_list_page_cap_the_routes_do_not_keep(
    settings: Settings,
) -> None:
    caps = {
        cap
        for path in API.rglob("*.py")
        for cap in _limit_caps(ast.parse(path.read_text(encoding="utf-8")))
    }
    assert {200, 500} <= caps
    for claim in PAGE_CAP_CLAIM.findall(rest_md(settings)):
        assert {int(claim)} == caps
