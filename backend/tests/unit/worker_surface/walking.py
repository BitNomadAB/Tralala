"""The walk from service methods through everything they reach, and where it cannot follow."""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from types import MappingProxyType

from tests.unit.worker_surface.bodies import (
    _argument_values,
    _bindings,
    _calls_a_base,
    _class_of_expression,
    _is_static,
    _is_super_init,
    _parameters,
)
from tests.unit.worker_surface.evaluate import (
    _bound,
    _callees,
    _class_called,
    _evaluate,
    _function_called,
    _locals,
    _super_init,
)
from tests.unit.worker_surface.held import Held
from tests.unit.worker_surface.lists import KEPT_DECORATORS
from tests.unit.worker_surface.model import (
    Body,
    Code,
    Scope,
    Walked,
    _function_of,
    _holds_service,
    _is_service_object,
    _method_body,
)
from tests.unit.worker_surface.syntax import Function

__all__ = [
    "DYNAMIC_ACCESS",
    "DYNAMIC_ATTRIBUTES",
    "LOOKS_ONLY",
    "_decorator_name",
    "_unmodelled_decorators",
    "reached_through",
    "walk_through",
]


def _scope(code: Code, body: Body, function: Function) -> Scope:
    """A body as the walk reads it: its host stands for an object of its owner, every other
    parameter for what its annotation says, and every local name for what it is given
    (``plans = self.plans``)."""
    names = _bound(code, body.module, function, None, 0)  # what the annotations say
    first = _parameters(function)[:1]
    if body.is_method and first and not _is_static(function):
        names[first[0]] = Held(frozenset({body.name.split(".", 1)[0]}))
    if body.host:
        names[body.host] = Held(frozenset({body.owner}))
    method = body.name if body.is_method else ""
    return Scope(body.module, _locals(code, body.module, function, names), method=method)


def _wholly_read(code: Code, scope: Scope, call: ast.Call) -> bool:
    """Every thing ``call`` may run is one the guard reads: a class it read, a module-level
    function of a service module, the ``__init__`` up the line that ``super().__init__`` runs, or
    a callee whose every alternative is a service method (an object called is read through its
    ``__call__``). One alternative the guard cannot name is enough for a hand-over to go where it
    cannot follow."""
    if _is_super_init(call):
        return _super_init(code, scope) is not None
    built = _class_called(code, scope, call.func)
    if built is not None:
        return built[2] in code.classes
    if _function_called(code, scope, call.func) is not None:
        return True
    callee = _evaluate(code, scope, call.func)
    objects_read = all(f"{owner}.__call__" in code.methods for owner in callee.classes)
    return callee.named and not callee.lost and bool(callee) and objects_read


def handed_to(code: Code, scope: Scope, call: ast.Call) -> list[tuple[ast.expr, Body]]:
    """The bodies ``call`` hands an object of a service class to, each with the argument that
    carries it (the body's own service, one it holds, a local name for one, what a method
    returns), positionally or by keyword, to a function or a method the guard can read
    (``_callees``). In the body it arrives in, the parameter that received it stands for an
    object of that class."""
    return [
        (value, Body(owner, parameter, target.module, target.name, target.is_method))
        for target, function, offset in _callees(code, scope, call)
        for value, parameter in _bindings(call, function, offset)
        for owner in sorted(_evaluate(code, scope, value).classes & code.classes.keys())
    ]


def _carried(code: Code, scope: Scope, call: ast.Call) -> list[Body]:
    """A call that builds an object of a class read with a service, or a method bound to one,
    among its arguments: every method of that class, read with ``self`` standing for the object,
    whose members hold what the calls that build it hand it (``bind_members``)."""
    built = _class_called(code, scope, call.func)
    if built is None or built[2] not in code.classes:
        return []
    handed = (_evaluate(code, scope, value) for value in _argument_values(call))
    if not any(_holds_service(code, value) for value in handed):
        return []
    prefix = f"{built[2]}."
    return [_method_body(code, key) for key in sorted(code.methods) if key.startswith(prefix)]


# Calls that look at an object and run nothing of it.
LOOKS_ONLY = frozenset({"isinstance", "id", "type"})
# Builtins that run one method of what they are handed, by its name.
PROTOCOL_CALLS: Mapping[str, str] = MappingProxyType(
    {
        "len": "__len__",
        "str": "__str__",
        "repr": "__repr__",
        "iter": "__iter__",
        "next": "__next__",
        "bool": "__bool__",
        "hash": "__hash__",
        "format": "__format__",
    }
)
# Calls and attributes that reach into an object by a name computed at run time.
DYNAMIC_ACCESS = frozenset({"getattr", "setattr", "delattr", "hasattr", "vars"})
DYNAMIC_ATTRIBUTES = frozenset({"__dict__"})


def _builtin(scope: Scope, call: ast.Call, names: Iterable[str]) -> str | None:
    """The builtin a call runs, when it is one of ``names`` and the module does not rebind it."""
    func = call.func
    if not isinstance(func, ast.Name) or func.id not in names or func.id in scope.names:
        return None
    return func.id


def _protocol_methods(code: Code, scope: Scope, call: ast.Call) -> list[str] | None:
    """For ``len(x)`` and its kind: the method of each class ``x`` may be an object of that the
    builtin runs; None for any other call."""
    builtin = _builtin(scope, call, PROTOCOL_CALLS)
    if builtin is None:
        return None
    method = PROTOCOL_CALLS[builtin]
    classes = {owner for value in call.args for owner in _evaluate(code, scope, value).classes}
    return sorted({f"{owner}.{method}" for owner in classes} & code.methods.keys())


def _service_parts(code: Code, scope: Scope, body: Body, value: ast.expr) -> list[ast.expr]:
    """The parts of an argument that are a service object or a method bound to one: the
    argument itself, or what a container written in place (``[self]``, ``*parts``,
    ``**options``) holds."""
    if isinstance(value, ast.Starred):
        return _service_parts(code, scope, body, value.value)
    if isinstance(value, ast.List | ast.Tuple | ast.Set):
        return [part for item in value.elts for part in _service_parts(code, scope, body, item)]
    if isinstance(value, ast.Dict):
        items = [*(key for key in value.keys if key is not None), *value.values]
        return [part for item in items for part in _service_parts(code, scope, body, item)]
    if _is_host(code, scope, body, value):
        return [value]
    return [value] if _is_service_object(code, _evaluate(code, scope, value)) else []


def _is_host(code: Code, scope: Scope, body: Body, value: ast.expr) -> bool:
    """The body's own service object: its host, or a local name given it."""
    return (
        body.owner in code.bearers
        and isinstance(value, ast.Name)
        and (value.id == body.host or body.owner in _evaluate(code, scope, value).classes)
    )


def _handed_services(code: Code, scope: Scope, body: Body, call: ast.Call) -> list[ast.expr]:
    """Every part of the call's arguments that is a service object, a method bound to one, or
    something a service went into, the parts of an unpacked or written-in-place container
    included; a call that only looks at an object hands nothing."""
    if _builtin(scope, call, LOOKS_ONLY | DYNAMIC_ACCESS) is not None:
        return []  # a computed reach is named on its own (`_reaches_dynamically`)
    values = [*call.args, *(keyword.value for keyword in call.keywords)]
    return [part for value in values for part in _service_parts(code, scope, body, value)]


def _reaches_dynamically(code: Code, scope: Scope, node: ast.expr) -> bool:
    """``getattr(<service>, name)`` and its kind, on the service or on its class
    (``type(<service>)``, ``<service>.__class__``), or ``<service>.__dict__``: a reach into a
    service, or a method bound to one, by a name the guard cannot read."""
    target: ast.expr | None = None
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in DYNAMIC_ACCESS
        and node.args
    ):
        target = node.args[0]
    elif isinstance(node, ast.Attribute) and node.attr in DYNAMIC_ATTRIBUTES:
        target = node.value
    if target is None:
        return False
    target = _class_of_expression(target) or target
    return _holds_service(code, _evaluate(code, scope, target))


def walk_through(code: Code, methods: Iterable[str], bodies: Iterable[Body] = ()) -> Walked:
    """``methods`` and everything they reach through the service object, all the way down, each
    body read once per name that stands for a service in it:

    - a method of the object's class or of a service it holds that the body names,
      ``self.<method>``, ``self.<attribute>.<method>`` and deeper, through a local name or a
      property, called or only named (a bound method passed on as a value is run by whoever
      takes it), inherited methods included, and a method a member holds as a value
      (``bind(...)``, ``standing=self.auth.still_stands``);
    - a function or method the body hands the object, or a service it holds, to (``handed_to``),
      which reaches the same way through the parameter that received it and may hand it on;
    - every method of a class the body builds with a service (``_carried``), and the method a
      builtin such as ``len`` runs of what it is handed.

    A hand-over counts as followed only when the guard reads every thing the callee may be
    (``_wholly_read``). Where it does not, the body's own service object handed over (or
    unpacked into the call), and a call to a replaced base method (``super().<method>``), are
    named in ``unread``; any other service, method bound to one or thing a service went into is
    named in ``handed_off`` by place, callee and argument, and so is a call of something a
    service object went into (``Held.lost``); a reach into a service by a computed name
    (``getattr``) is named in ``dynamic``. The guard never passes in silence on any of them."""
    pending = [_entry_body(code, key) for key in methods]
    pending += bodies
    seen: set[Body] = set()
    unread: set[str] = set()
    handed_off: set[str] = set()
    decorated: set[str] = set()
    dynamic: set[str] = set()
    while pending:
        body = pending.pop()
        function = _function_of(code, body)
        if body in seen or function is None:
            continue
        seen.add(body)
        scope = _scope(code, body, function)
        unknown = _unmodelled_decorators(function)
        if unknown:
            decorated.add(f"{body.name} (@{', @'.join(unknown)})")
        for node in ast.walk(function):
            if isinstance(node, ast.Attribute | ast.Name) and isinstance(node.ctx, ast.Load):
                found = _evaluate(code, scope, node).methods
                pending += [_method_body(code, key) for key in sorted(found)]
            if isinstance(node, ast.expr) and _reaches_dynamically(code, scope, node):
                dynamic.add(f"{body.name}:{node.lineno}")
            if isinstance(node, ast.Call):
                _walk_call(code, scope, body, node, pending, unread, handed_off)
            if isinstance(node, ast.With | ast.AsyncWith):
                pending += _entered(code, scope, node)
    return Walked(
        frozenset(body.name for body in seen if body.is_method),
        tuple(sorted({body for body in seen if not body.is_method}, key=_body_order)),
        tuple(sorted(unread)),
        tuple(sorted(dynamic)),
        tuple(sorted(handed_off)),
        tuple(sorted(decorated)),
    )


def _walk_call(
    code: Code,
    scope: Scope,
    body: Body,
    call: ast.Call,
    pending: list[Body],
    unread: set[str],
    handed_off: set[str],
) -> None:
    """One call in a body the walk reads: what it hands on, and where the walk cannot follow."""
    protocol = _protocol_methods(code, scope, call)
    if protocol is not None:
        pending += [_method_body(code, key) for key in protocol]
        return
    handed = handed_to(code, scope, call)
    pending += [new for _, new in handed]
    carried = _carried(code, scope, call)
    pending += carried
    followed: list[ast.expr] = []
    built = _class_called(code, scope, call.func)
    initless = built is not None and f"{built[2]}.__init__" not in code.methods
    if built is not None and built[2] in code.classes and initless:
        # A class without an `__init__` the guard reads (a dataclass) holds what it is built
        # with in its fields (`bind_members`), whose methods read them.
        followed = _argument_values(call)
    elif _wholly_read(code, scope, call):
        # What a callee the guard reads (a class's `__init__` included) takes as a parameter is
        # read there, with that parameter standing for it; what lands in its `*args` or
        # `**kwargs` is not, nor a thing a service went into, which the body cannot name.
        followed = [
            value
            for _, function, offset in _callees(code, scope, call)
            for value, _ in _bindings(call, function, offset)
            if not _evaluate(code, scope, value).lost
        ]
    callee = ast.unparse(call.func)
    if _calls_a_base(call):
        unread.add(f"{body.name}:{call.lineno}")
    computed = isinstance(call.func, ast.Call) and _builtin(scope, call.func, DYNAMIC_ACCESS)
    if _evaluate(code, scope, call.func).lost and not computed:
        # A call of something a service object went into (an item of a list of services); the
        # call of a computed reach is named as that reach.
        handed_off.add(f"{body.name}: {callee}(...)")
    for part in _handed_services(code, scope, body, call):
        if any(part is value for value in followed):
            continue
        if _is_host(code, scope, body, part):
            unread.add(f"{body.name}:{call.lineno}")
        else:
            handed_off.add(f"{body.name}: {callee}({ast.unparse(part)})")


CONTEXT_METHODS = ("__enter__", "__exit__", "__aenter__", "__aexit__")


def _entered(code: Code, scope: Scope, node: ast.With | ast.AsyncWith) -> list[Body]:
    """The methods a ``with`` statement runs of each object it enters."""
    owners = {
        owner for item in node.items for owner in _evaluate(code, scope, item.context_expr).classes
    }
    keys = {f"{owner}.{name}" for owner in owners for name in CONTEXT_METHODS}
    return [_method_body(code, key) for key in sorted(keys & code.methods.keys())]


def _entry_body(code: Code, key: str) -> Body:
    """The body a walk starts from: "Class.method", or "module:function" for a function."""
    if ":" in key:
        module, name = key.split(":", 1)
        return Body("", "", module, name, False)
    return _method_body(code, key)


# Decorators the guard models: the body runs as the method it reads (a static or class method,
# a property's getter).
MODELLED_DECORATORS = frozenset({"staticmethod", "classmethod", "property", "cached_property"})


def _decorator_name(decorator: ast.expr) -> str:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Attribute):
        return target.attr
    return target.id if isinstance(target, ast.Name) else ast.unparse(target)


def _unmodelled_decorators(function: Function) -> list[str]:
    """The decorators of a function the guard neither models nor lists as keeping its body
    (``KEPT_DECORATORS``): the decorator may put something else in its place."""
    names = [_decorator_name(decorator) for decorator in function.decorator_list]
    return [
        name for name in names if name not in MODELLED_DECORATORS and name not in KEPT_DECORATORS
    ]


def _body_order(body: Body) -> tuple[str, str, str, str]:
    return (body.module, body.name, body.owner, body.host)


def reached_through(code: Code, methods: Iterable[str]) -> frozenset[str]:
    """Every service method ``walk_through`` reads from ``methods``."""
    return walk_through(code, methods).methods
