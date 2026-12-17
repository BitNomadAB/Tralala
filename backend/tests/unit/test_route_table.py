"""The routes of one resource live in one router module, and a move between modules changes no
route.

The table is read the way the application mounts it, without building the application: the routers
``app/main.py`` includes (read from its syntax tree, with their prefixes) are imported, and each
route gives its method, its full path, its response model, its status code, its tags and its
handler's body. A route moved to another module keeps all of them.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import textwrap
from pathlib import Path
from typing import NamedTuple

from fastapi import APIRouter
from fastapi.routing import APIRoute

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MAIN = BACKEND_ROOT / "app" / "main.py"
LABELS = BACKEND_ROOT / "app" / "api" / "v1" / "labels.py"
ROUTE_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
API = "/api/v1"


class Mounted(NamedTuple):
    module: str
    attribute: str
    prefix: str


class RouteEntry(NamedTuple):
    method: str
    path: str
    response_model: str
    status_code: int | None
    tags: tuple[str, ...]
    handler: str
    body: str


def _aliases(tree: ast.Module) -> dict[str, str]:
    """``from .api.v1 import cards as card_routes`` -> ``card_routes: app.api.v1.cards``."""
    found: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module is not None:
            for name in node.names:
                found[name.asname or name.name] = f"app.{node.module}.{name.name}"
    return found


def _mounted(alias: dict[str, str], node: ast.expr, prefix: str) -> Mounted | None:
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        module = alias.get(node.value.id)
        if module is not None:
            return Mounted(module, node.attr, prefix)
    return None


def mounted_routers(source: str) -> list[Mounted]:
    """The routers ``create_app`` includes, in order: a loop over a tuple of routers included
    with a prefix, and a router included on its own."""
    tree = ast.parse(source)
    alias = _aliases(tree)
    found: list[tuple[int, Mounted]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "include_router" or not node.args:
            continue
        prefix = next(
            (
                str(keyword.value.value)
                for keyword in node.keywords
                if keyword.arg == "prefix" and isinstance(keyword.value, ast.Constant)
            ),
            "",
        )
        one = _mounted(alias, node.args[0], prefix)
        if one is not None:
            found.append((node.lineno, one))
            continue
        loop = next(
            (
                outer
                for outer in ast.walk(tree)
                if isinstance(outer, ast.For)
                and isinstance(outer.iter, ast.Tuple)
                and any(inner is node for inner in ast.walk(outer))
            ),
            None,
        )
        if loop is not None and isinstance(loop.iter, ast.Tuple):
            found.extend(
                (element.lineno, entry)
                for element in loop.iter.elts
                if (entry := _mounted(alias, element, prefix)) is not None
            )
    return [entry for _, entry in sorted(found, key=lambda item: item[0])]


def _body(route: APIRoute) -> str:
    """The handler without its decorator: what it checks and which service it calls."""
    function = ast.parse(textwrap.dedent(inspect.getsource(route.endpoint))).body[0]
    assert isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef)
    statements = [
        statement
        for statement in function.body
        if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
    ]
    return "; ".join(ast.unparse(statement) for statement in statements)


def _model_name(model: object) -> str:
    """A response model by its name (``Envelope[ChecklistOut]``)."""
    name = getattr(model, "__name__", None)
    return name if isinstance(name, str) else repr(model)


def route_table() -> list[RouteEntry]:
    table: list[RouteEntry] = []
    for mounted in mounted_routers(MAIN.read_text(encoding="utf-8")):
        router: object = getattr(importlib.import_module(mounted.module), mounted.attribute)
        assert isinstance(router, APIRouter), mounted
        table.extend(
            RouteEntry(
                method=method,
                path=mounted.prefix + route.path,
                response_model=_model_name(route.response_model),
                status_code=route.status_code,
                tags=tuple(str(tag) for tag in route.tags),
                handler=route.name,
                body=_body(route),
            )
            for route in router.routes
            if isinstance(route, APIRoute)
            for method in sorted(route.methods or ())
        )
    return table


# The checklist and comment routes that are not created or listed under a Ticket, as they were
# mounted before they left the labels router.
OPEN = "Envelope[dict]"
CHECKLIST_AND_COMMENT_ROUTES = [
    RouteEntry(
        "PATCH",
        f"{API}/boards/{{board_id}}/checklists/{{checklist_id}}",
        "Envelope[ChecklistOut]",
        None,
        ("checklists",),
        "update_checklist",
        "return ok(request, ctx.services.checklist.update(ctx.actor, board_id, "
        "checklist_id=checklist_id, payload=payload))",
    ),
    RouteEntry(
        "DELETE",
        f"{API}/boards/{{board_id}}/checklists/{{checklist_id}}",
        OPEN,
        None,
        ("checklists",),
        "delete_checklist",
        "ctx.services.checklist.delete(ctx.actor, board_id, checklist_id=checklist_id); "
        "return ok(request, {'id': checklist_id, 'deleted': True})",
    ),
    RouteEntry(
        "POST",
        f"{API}/boards/{{board_id}}/checklists/{{checklist_id}}/items",
        "Envelope[ChecklistItemOut]",
        201,
        ("checklists",),
        "add_checklist_item",
        "return ok(request, ctx.services.checklist.add_item(ctx.actor, board_id, "
        "checklist_id=checklist_id, payload=payload))",
    ),
    RouteEntry(
        "PATCH",
        f"{API}/boards/{{board_id}}/checklist-items/{{item_id}}",
        "Envelope[ChecklistItemOut]",
        None,
        ("checklists",),
        "update_checklist_item",
        "return ok(request, ctx.services.checklist.update_item(ctx.actor, board_id, "
        "item_id=item_id, payload=payload))",
    ),
    RouteEntry(
        "DELETE",
        f"{API}/boards/{{board_id}}/checklist-items/{{item_id}}",
        OPEN,
        None,
        ("checklists",),
        "delete_checklist_item",
        "ctx.services.checklist.delete_item(ctx.actor, board_id, item_id=item_id); "
        "return ok(request, {'id': item_id, 'deleted': True})",
    ),
    RouteEntry(
        "PATCH",
        f"{API}/boards/{{board_id}}/comments/{{comment_id}}",
        "Envelope[CommentOut]",
        None,
        ("comments",),
        "update_comment",
        "return ok(request, ctx.services.comment.update(ctx.actor, board_id, "
        "comment_id=comment_id, payload=payload))",
    ),
    RouteEntry(
        "DELETE",
        f"{API}/boards/{{board_id}}/comments/{{comment_id}}",
        OPEN,
        None,
        ("comments",),
        "delete_comment",
        "ctx.services.comment.delete(ctx.actor, board_id, comment_id=comment_id); "
        "return ok(request, {'id': comment_id, 'deleted': True})",
    ),
]


def _routes_of(source: str) -> list[tuple[str, str]]:
    """``(router, path)`` of every route a module declares with ``@<router>.<method>(path)``."""
    return [
        (decorator.func.value.id, str(decorator.args[0].value))
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        for decorator in node.decorator_list
        if isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr in ROUTE_METHODS
        and isinstance(decorator.func.value, ast.Name)
        and decorator.args
        and isinstance(decorator.args[0], ast.Constant)
    ]


def test_the_labels_router_declares_only_label_routes() -> None:
    routes = _routes_of(LABELS.read_text(encoding="utf-8"))
    assert routes
    strays = [
        (router, path)
        for router, path in routes
        if router != "router" or not path.startswith("/boards/{board_id}/labels")
    ]
    assert strays == []


def test_the_checklist_and_comment_routes_keep_their_contract() -> None:
    moved = {(entry.method, entry.path) for entry in CHECKLIST_AND_COMMENT_ROUTES}
    mounted = [entry for entry in route_table() if (entry.method, entry.path) in moved]
    assert sorted(mounted) == sorted(CHECKLIST_AND_COMMENT_ROUTES)


def test_every_route_is_mounted_once() -> None:
    table = route_table()
    assert len(table) > 100
    keys = [(entry.method, entry.path) for entry in table]
    assert sorted(key for key in set(keys) if keys.count(key) > 1) == []


def test_the_mounted_routers_are_read_from_a_loop_and_from_a_single_include() -> None:
    source = (
        "from .api import mcp as mcp_routes\n"
        "from .api.v1 import cards as card_routes\n"
        "def create_app():\n"
        "    for router in (card_routes.router, card_routes.extra):\n"
        "        app.include_router(router, prefix='/api/v1')\n"
        "    app.include_router(mcp_routes.router)\n"
    )
    assert mounted_routers(source) == [
        Mounted("app.api.v1.cards", "router", "/api/v1"),
        Mounted("app.api.v1.cards", "extra", "/api/v1"),
        Mounted("app.api.mcp", "router", ""),
    ]
