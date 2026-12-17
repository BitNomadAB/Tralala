"""What one handler reaches: its scopes, the service methods it calls, how it takes services."""

from __future__ import annotations

import ast

from tests.unit.worker_surface.bodies import (
    _aliases,
    _calls,
    _parameters,
    _receiver,
    _receivers,
    _service_call,
)
from tests.unit.worker_surface.library import ROOT_CLASS, _function_named
from tests.unit.worker_surface.model import Body, Code, Reach
from tests.unit.worker_surface.openings import _opening_scopes, _required
from tests.unit.worker_surface.syntax import Function
from tests.unit.worker_surface.walking import (
    DYNAMIC_ACCESS,
    DYNAMIC_ATTRIBUTES,
    LOOKS_ONLY,
    _unmodelled_decorators,
    walk_through,
)

__all__ = [
    "reach",
]


def _taken_as_values(
    code: Code, function: Function, name: str, services: frozenset[str]
) -> list[str]:
    """A handler or helper reaches a service only by calling a method on it,
    ``services.<attribute>.<method>(...)``. A service taken any other way (kept under a name,
    handed to a function, reached into, a method taken without calling it) is a problem: the
    guard would not see what is called on it. So is a reach into ``services`` by a name computed
    at run time (``getattr(services, name)``, ``services.__dict__``)."""
    if not services:
        return []
    called = {
        id(call.func.value)
        for call in _calls(function)
        if isinstance(call.func, ast.Attribute) and _service_call(call, services) is not None
    }
    problems = [
        f"{name}:{node.lineno} takes services.{node.attr} other than to call a method on it, "
        "which the guard cannot follow"
        for node in ast.walk(function)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in services
        and node.attr in code.services
        and id(node) not in called
    ]
    return problems + [
        f"{name}:{node.lineno} reaches into services by a name it computes, which the guard "
        "cannot follow"
        for node in ast.walk(function)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in DYNAMIC_ACCESS
            and any(isinstance(value, ast.Name) and value.id in services for value in node.args)
        )
        or (
            isinstance(node, ast.Attribute)
            and node.attr in DYNAMIC_ATTRIBUTES
            and isinstance(node.value, ast.Name)
            and node.value.id in services
        )
    ]


def _services_elsewhere(
    code: Code, module: str, function: Function, name: str, services: frozenset[str]
) -> list[str]:
    """``services`` itself is only ever reached into (``services.<attribute>``), given another
    local name, or handed to a function of a service module the guard reads; handed to any other
    call, or used any other way (returned, kept in a container), the guard cannot see what is
    done with it."""
    if not services:
        return []
    parents = {
        id(child): parent for parent in ast.walk(function) for child in ast.iter_child_nodes(parent)
    }
    problems: list[str] = []
    for node in ast.walk(function):
        if not (
            isinstance(node, ast.Name) and node.id in services and isinstance(node.ctx, ast.Load)
        ):
            continue
        parent = parents.get(id(node))
        if isinstance(parent, ast.Attribute) or (
            isinstance(parent, ast.Assign | ast.AnnAssign | ast.NamedExpr)
            and parent.value is node
        ):
            continue
        if isinstance(parent, ast.keyword):
            parent = parents.get(id(parent))
        if isinstance(parent, ast.Call) and parent.func is not node:
            if _function_named(code.library, module, parent.func) is not None or (
                isinstance(parent.func, ast.Name)
                and parent.func.id in LOOKS_ONLY | DYNAMIC_ACCESS
            ):
                continue
            problems.append(
                f"{name}:{node.lineno} hands services to a call the guard cannot read"
            )
            continue
        problems.append(
            f"{name}:{node.lineno} takes services other than to reach into it or hand it to a "
            "function the guard reads, which the guard cannot follow"
        )
    return problems


def _handler(code: Code, handler: str) -> tuple[str, Function]:
    """The handler as the catalogue's entry module names it, with the module that defines it."""
    for module in code.catalogue:
        found = code.library.function(module, handler)
        if found is not None:
            return found
    raise KeyError(handler)


def reach(code: Code, handler: str) -> Reach:
    """Follow the handler into the functions it hands ``services`` or the actor to (a
    catalogue-module helper, a function of a service module, each the one its own module names
    or imports) and into the service methods it calls: one level for its scopes (rule 3, only
    through the catalogue's modules), and all the way down through ``self`` for the methods it
    reaches (rule 4, ``walk_through``)."""
    opening: set[str] = set()
    checked: set[str] = set()
    methods: set[str] = set()
    problems: list[str] = []
    home, start = _handler(code, handler)
    parameters = _parameters(start)
    first = frozenset(parameters[:1])
    pending: list[tuple[str, str, frozenset[str], str | None]] = [
        (home, start.name, first, parameters[1] if len(parameters) > 1 else None)
    ]
    seen: set[tuple[str, str, frozenset[str], str | None]] = set()
    bodies: list[Body] = []  # the handler and its helpers, read as a walk reads a body
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        module, name, given, actor = current
        names = code.library.names(module)
        function = None if names is None else names.functions.get(name)
        if function is None:
            continue
        services = _aliases(function, given)
        bodies += [Body(ROOT_CLASS, name_, module, name, False) for name_ in sorted(given)]
        unknown = _unmodelled_decorators(function)
        if unknown:
            problems.append(
                f"{name} is decorated with {', '.join(unknown)}, which the guard cannot read"
            )
        if actor is not None and module in code.catalogue:
            opening |= _opening_scopes(function, actor)
            found, unreadable = _required(function, actor, name)
            checked |= found
            problems += unreadable
        problems += _taken_as_values(code, function, name, services)
        problems += _services_elsewhere(code, module, function, name, services)
        for call in _calls(function):
            target = _service_call(call, services)
            if target is not None:
                attribute, method_name = target
                key = f"{code.services.get(attribute)}.{method_name}"
                method = code.methods.get(key)
                if method is None:
                    problems.append(
                        f"{name}:{call.lineno} calls services.{attribute}.{method_name}, which is "
                        "not a service method the guard can read"
                    )
                    continue
                methods.add(key)
                bound = _receiver(call, method, actor, 1)
                if bound is not None and module in code.catalogue:
                    opening |= _opening_scopes(method, bound)
                    found, unreadable = _required(method, bound, key)
                    checked |= found
                    problems += unreadable
                continue
            entry = _function_named(code.library, module, call.func)
            if entry is not None:
                helper = entry[1]
                handed_actor = None if actor is None else _receiver(call, helper, actor, 0)
                pending.append(
                    (entry[0], helper.name, _receivers(call, helper, services, 0), handed_actor)
                )
    walked = walk_through(code, methods, bodies)
    return Reach(
        frozenset(opening),
        frozenset(checked),
        walked.methods,
        tuple(problems),
        walked.beside,
        walked.unread,
        walked.dynamic,
        walked.handed_off,
        walked.decorated,
    )
