"""What an expression may be: read through names, members, calls and what they return."""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence

from tests.unit.worker_surface.bodies import (
    CLOSURE,
    _argument_values,
    _class_of_expression,
    _is_static,
    _is_stub,
    _is_super_init,
    _own_nodes,
    _parameters,
)
from tests.unit.worker_surface.held import (
    LOST,
    NOTHING,
    UNKNOWN,
    WRAPPED,
    Held,
    _holds_any,
    _merge,
    _stripped,
    _union,
)
from tests.unit.worker_surface.library import (
    ROOT_CLASS,
    ClassRef,
    _class_named,
    _function_named,
    _names_root,
    lineage,
)
from tests.unit.worker_surface.model import (
    Arguments,
    Body,
    Code,
    Scope,
    _holds_service,
    _is_service_object,
    _method_body,
)
from tests.unit.worker_surface.syntax import (
    Function,
    _annotation_names,
    _decorated,
    _is_protocol,
    _union_names,
)

__all__ = [
    "_annotation_value",
    "_arguments",
    "_bound",
    "_callees",
    "_class_called",
    "_evaluate",
    "_function_called",
    "_locals",
    "_returns",
    "_service_typed",
    "_static_names",
    "_super_init",
]


# Names in an annotation that may stand for a service without naming its class.
OPEN_TYPES = frozenset({"Callable", "object", "Any"})


RETURN_DEPTH = 6  # how many calls deep a returned value is read before the guard stops naming it


def _evaluate(code: Code, scope: Scope, node: ast.expr) -> Held:
    """What ``node`` may be, as far as the guard can name it; a part it cannot name says where
    it comes from."""
    found = _value_of(code, scope, node)
    if found.named or found.origins:
        return found
    return found | Held(origins=frozenset({f"{scope.module}:{ast.unparse(node)}"}))


def _lost_in(code: Code, values: Sequence[Held]) -> Held:
    """What a place the guard cannot follow holds when ``values`` go into it: lost with a
    service object among them, wrapped with only a bound service method, unknown otherwise."""
    if any(_is_service_object(code, value) for value in values):
        return LOST
    if any(_holds_service(code, value) or value.wrapped for value in values):
        return WRAPPED
    return UNKNOWN


def _value_of(code: Code, scope: Scope, node: ast.expr) -> Held:
    if isinstance(node, ast.Constant | ast.JoinedStr):
        return NOTHING
    if isinstance(node, ast.Name):
        if node.id in scope.names:
            return scope.names[node.id]
        statement = code.library.top_level(scope.module).get(node.id)
        key = f"{scope.module}:{node.id}"
        if (
            isinstance(statement, ast.Assign | ast.AnnAssign)
            and statement.value is not None
            and key not in scope.stack
        ):
            # A module-level value holds what its assignment gives it (`_DOCS = Service(...)`).
            return _evaluate(code, Scope(scope.module, {}, scope.stack | {key}), statement.value)
        return code.library.top_value(scope.module, node.id)
    if isinstance(node, ast.Attribute):
        unbound = _unbound_methods(code, scope, node)
        if unbound:
            return Held(methods=unbound)
        return _member(code, _evaluate(code, scope, node.value), node.attr)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == CLOSURE:
        name = ast.unparse(node.args[0]).strip("'")
        captured = [_evaluate(code, scope, part) for part in node.args[1:]]
        origin = frozenset({f"{scope.module}:def {name}"})
        if any(_holds_service(code, value) or value.lost or value.wrapped for value in captured):
            return Held(named=False, wrapped=True, origins=origin)
        return Held(named=False, origins=origin)
    if isinstance(node, ast.Call):
        return _returned(code, scope, node)
    if isinstance(node, ast.IfExp):
        return _evaluate(code, scope, node.body) | _evaluate(code, scope, node.orelse)
    if isinstance(node, ast.BoolOp):
        return _union(_evaluate(code, scope, value) for value in node.values)
    if isinstance(node, ast.NamedExpr | ast.Await | ast.Starred):
        return _evaluate(code, scope, node.value)
    if isinstance(node, ast.Lambda):
        # A closure is read where it is written, with what it closes over; a service its
        # caller hands it is reported at that call, which runs a callee the guard does not read
        # whole. Over a service it is wrapped, as a bound method is.
        captured = [
            _evaluate(code, scope, part)
            for part in ast.walk(node.body)
            if isinstance(part, ast.Name) and part.id in scope.names
        ]
        if any(_holds_service(code, value) or value.lost or value.wrapped for value in captured):
            return WRAPPED
        return UNKNOWN
    if isinstance(node, ast.BinOp | ast.UnaryOp | ast.Compare):
        # An operator on values that hold no service gives a value that holds none.
        operands = [_evaluate(code, scope, part) for part in ast.iter_child_nodes(node)
                    if isinstance(part, ast.expr)]
        lost = [part for part in operands if _holds_service(code, part) or part.wrapped]
        return _lost_in(code, lost) if lost else NOTHING
    # Anything else (a container, a subscript): built of values that hold no service, it holds
    # none; with a service in it, the guard cannot name what is taken out.
    parts = [
        _evaluate(code, scope, child)
        for child in ast.iter_child_nodes(node)
        if isinstance(child, ast.expr)
    ]
    if any(_holds_service(code, part) for part in parts):
        return _lost_in(code, parts)
    return NOTHING if all(part.named and not part for part in parts) else UNKNOWN


def _classes_named(code: Code, scope: Scope, node: ast.expr) -> frozenset[str]:
    """The classes an expression names as a class: ``Class``, ``module.Class``, and ``type(x)``
    or ``x.__class__`` for each class ``x`` may be an object of."""
    named = _class_named(code.library, scope.module, node)
    if named is not None:
        return frozenset({named[2]})
    inner = _class_of_expression(node)
    return frozenset() if inner is None else _evaluate(code, scope, inner).classes


def _unbound_methods(code: Code, scope: Scope, node: ast.Attribute) -> frozenset[str]:
    """``Class.method`` named on a class the guard read (``Service.method(self.held, ...)``,
    ``type(self.held).method(...)``), as "Class.method"."""
    keys = {f"{name}.{node.attr}" for name in _classes_named(code, scope, node.value)}
    return frozenset(keys & code.methods.keys())


def _member(code: Code, base: Held, attribute: str) -> Held:
    """What ``<base>.<attribute>`` may be: for each class ``base`` may be an object of, its
    method bound to that object, a property's value or a member's. An attribute of a value that
    holds no service holds none."""
    if not base.classes:
        # The attribute of a bound method (``__self__``) is something the guard cannot name; a
        # property's getter is not a value.
        bound = base.methods - code.properties
        return Held(
            named=base.named and not bound, lost=base.lost, wrapped=base.wrapped or bool(bound)
        )
    return _union(
        [Held(named=base.named), *(_attribute(code, owner, attribute) for owner in base.classes)]
    )


def _attribute(code: Code, owner: str, attribute: str) -> Held:
    key = f"{owner}.{attribute}"
    stored = code.held.get(owner, {}).get(attribute)
    if f"{owner}.__getattribute__" in code.methods:
        return LOST  # every attribute of it is computed, which the guard cannot read
    if key in code.methods:
        bound = Held(methods=frozenset({key}))
        if key in code.properties:
            return bound | (UNKNOWN if stored is None else stored)
        return bound
    declared = code.members.get(owner, {}).get(attribute)
    if declared is None or declared not in code.classes:
        # `held_by` also names the function a member is built by (`self.index = build(...)`).
        return _unheld(code, owner) if stored is None else stored
    stored = UNKNOWN if stored is None else stored
    # A member declared as a concrete class is one (pyright holds the annotations); one declared
    # as a protocol is what the objects that build it hand it.
    return Held(
        stored.classes | {declared}, stored.methods, stored.named or declared not in code.protocols
    )


def _unheld(code: Code, owner: str) -> Held:
    """An attribute nothing the guard reads stores: what the class's ``__getattr__`` returns;
    lost on an object that holds a service (it may be one); unknown otherwise."""
    fallback = f"{owner}.__getattr__"
    if fallback in code.methods:
        function = code.methods[fallback]
        found = _returns(code, code.homes[fallback], owner, function)
        return Held(methods=frozenset({fallback})) | found
    return LOST if owner in code.bearers else UNKNOWN


def _class_called(code: Code, scope: Scope, func: ast.expr) -> ClassRef | None:
    """The class a call builds (``_class_named``), unless a local name shadows it."""
    if isinstance(func, ast.Name) and func.id in scope.names:
        return None
    return _class_named(code.library, scope.module, func)


def _function_called(code: Code, scope: Scope, func: ast.expr) -> tuple[str, Function] | None:
    """The module-level function a call runs (``_function_named``), unless a local name shadows
    it (``serialize_run = lambda ...``)."""
    if isinstance(func, ast.Name) and func.id in scope.names:
        return None
    return _function_named(code.library, scope.module, func)


def _returned(code: Code, scope: Scope, call: ast.Call) -> Held:
    """What a call may return: an object of the class it builds; what the methods it runs, or
    the function of a service module it runs, say they return. Anything else returns no service
    unless it is handed one."""
    built = _class_called(code, scope, call.func)
    if built is not None:
        return Held(frozenset({built[2]}))
    callee = _evaluate(code, scope, call.func)
    found = Held(named=callee.named, lost=callee.lost, wrapped=callee.wrapped)
    targets = _callees(code, scope, call)
    for body, function, offset in targets:
        found |= _result_of(code, scope, call, body, function, offset)
    if any(f"{owner}.__call__" not in code.methods for owner in callee.classes):
        found |= UNKNOWN  # an object called that the guard cannot read the call of
    if callee or targets:
        return found
    handed = [_evaluate(code, scope, value) for value in _argument_values(call)]
    if any(_holds_service(code, value) or value.wrapped for value in handed):
        return _lost_in(code, handed)  # a call the guard cannot read is handed a service
    return found  # handed no service, it returns none


def _result_of(
    code: Code, scope: Scope, call: ast.Call, body: Body, function: Function, offset: int
) -> Held:
    """What a function or method the guard reads returns when ``call`` hands it what it hands:
    its ``return`` expressions read with its parameters bound, whatever its annotation says; a
    stub's annotation. Past ``RETURN_DEPTH`` or in a recursion, its annotation, and lost when the
    call hands it a service."""
    key = body.name if body.is_method else f"{body.module}:{body.name}"
    arguments = _arguments(code, scope, call)
    if key in scope.stack or len(scope.stack) >= RETURN_DEPTH or _is_stub(function):
        declared = _annotation_value(code, body.module, function.returns)
        if _is_stub(function) or not arguments.bear(code):
            return declared
        return declared | LOST
    memo = (
        key,
        offset,
        tuple(_stripped(value) for value in arguments.positional),
        tuple(sorted((name, _stripped(value)) for name, value in arguments.keywords.items())),
        arguments.unpacked,
    )
    if memo in code.returns:
        return code.returns[memo]
    names = _bound(code, body.module, function, arguments, offset)
    first = _parameters(function)[:1]
    if body.is_method and offset == 1 and first:
        classmethod = _decorated(function, frozenset({"classmethod"}))
        names[first[0]] = UNKNOWN if classmethod else Held(frozenset({body.owner}))
    names = _locals(code, body.module, function, names)
    inner = Scope(body.module, names, scope.stack | {key})
    own = list(_own_nodes(function))
    if any(isinstance(node, ast.Yield | ast.YieldFrom) for node in own):
        # A generator: what it yields comes out of a container the guard cannot name.
        yielded = [
            _evaluate(code, inner, node.value)
            for node in own
            if isinstance(node, ast.Yield | ast.YieldFrom) and node.value is not None
        ]
        found = _lost_in(code, yielded) if any(map(_holds_any, yielded)) else NOTHING
    else:
        found = _union(
            _evaluate(code, inner, node.value)
            for node in own
            if isinstance(node, ast.Return) and node.value is not None
        )
    code.returns[memo] = found
    return found


def _annotation_value(code: Code, module: str, annotation: ast.expr | None) -> Held:
    """What a value with this annotation may be: an object of each class of a service module it
    names (one it cannot name for a protocol); nothing for an annotation that cannot stand for a
    service; unknown for any other, or none."""
    if annotation is None:
        return UNKNOWN
    names = _union_names(annotation)
    if names is None:
        return UNKNOWN if _service_typed(code, module, annotation) else NOTHING
    found = NOTHING
    for name in names:
        if _names_root(code.library, module, name):
            found |= Held(frozenset({ROOT_CLASS}))
            continue
        built = code.library.class_of(module, name)
        if built is not None:
            found |= Held(frozenset({built[2]}), named=not _is_protocol(built[1]))
        elif _service_typed(code, module, ast.Name(id=name)):
            found |= UNKNOWN
    return found


def _service_typed(code: Code, module: str, annotation: ast.expr) -> bool:
    """The annotation may stand for a service: it names a protocol of a service module, a class
    whose objects hold a service (``Code.bearers``), a type a service module defines or imports
    that is no class (an alias, followed to what it stands for), a callable, ``object`` or
    ``Any`` as the annotation or a part of its union. A class of a service module whose objects
    hold no service (a row, a form) is none, and so is ``object`` as the item of a container (a
    JSON value): a service put in a container is read where it is put (``Held.lost``)."""
    library = code.library
    pending = [(module, annotation)]
    seen: set[tuple[str, str, bool]] = set()
    while pending:
        home, node = pending.pop()
        for name, nested in _annotation_names(node, False):
            if (home, name, nested) in seen:
                continue
            seen.add((home, name, nested))
            if name == "Callable" or (name in OPEN_TYPES and not nested):
                return True
            found = library.class_of(home, name)
            if found is not None:
                if _is_protocol(found[1]) or found[2] in code.bearers:
                    return True
                continue
            names = library.names(home)
            origin = None if names is None else names.names.get(name)
            if origin is not None:
                alias = library.top_level(origin[0]).get(origin[1])
                if not isinstance(alias, ast.TypeAlias | ast.Assign):
                    return True  # a name of a service module the guard cannot tell the type of
                pending.append((origin[0], alias.value))
                continue
            alias = library.top_level(home).get(name)
            if isinstance(alias, ast.TypeAlias | ast.Assign):
                pending.append((home, alias.value))
    return False


def _locals(
    code: Code, module: str, function: Function, names: Mapping[str, Held]
) -> dict[str, Held]:
    """``names``, and every local name the body binds, each holding what any of its assignments
    may give it (read again until nothing changes; a name holds nothing before it is bound)."""
    bound = code.library.assignments(function)
    found = {name: NOTHING for name, _ in bound} | dict(names)
    changed = True
    while changed:
        changed = False
        scope = Scope(module, dict(found))
        for name, value in bound:
            joined = found[name] | (UNKNOWN if value is None else _evaluate(code, scope, value))
            if joined != found[name]:
                found[name] = joined
                changed = True
    return found


def _arguments(code: Code, scope: Scope, call: ast.Call) -> Arguments:
    positional: list[Held] = []
    unpacked = False
    for argument in call.args:
        if isinstance(argument, ast.Starred):
            unpacked = True
            break
        positional.append(_evaluate(code, scope, argument))
    keywords: dict[str, Held] = {}
    for keyword in call.keywords:
        if keyword.arg is None:
            unpacked = True
        else:
            keywords[keyword.arg] = _evaluate(code, scope, keyword.value)
    return Arguments(tuple(positional), keywords, unpacked)


def _bound(
    code: Code, module: str, function: Function, arguments: Arguments | None, offset: int
) -> dict[str, Held]:
    """What each parameter of ``function`` after the first ``offset`` holds when it is handed
    ``arguments``: the argument, else its default, else nothing (such a call fails); unknown where
    an unpacked argument may fill it. Without arguments (no call the guard reads), what its
    annotation says."""
    spec = function.args
    ordered = [*spec.posonlyargs, *spec.args]
    positional = ordered[offset:]
    every = [*positional, *spec.kwonlyargs]
    names: dict[str, Held] = {}
    if arguments is None:
        names = {
            argument.arg: _annotation_value(code, module, argument.annotation)
            for argument in every
        }
    else:
        defaults: dict[str, ast.expr] = {
            argument.arg: default
            for argument, default in zip(
                ordered[len(ordered) - len(spec.defaults) :], spec.defaults, strict=True
            )
        }
        defaults.update(
            (argument.arg, default)
            for argument, default in zip(spec.kwonlyargs, spec.kw_defaults, strict=True)
            if default is not None
        )
        # A call hands fewer arguments than there are parameters, or more to `*args`.
        given = dict(
            zip((argument.arg for argument in positional), arguments.positional, strict=False)
        )
        for argument in every:
            if argument.arg in given:
                names[argument.arg] = given[argument.arg]
            elif argument.arg in arguments.keywords:
                names[argument.arg] = arguments.keywords[argument.arg]
            elif arguments.unpacked:
                names[argument.arg] = UNKNOWN
            elif argument.arg in defaults:
                names[argument.arg] = _evaluate(code, Scope(module, {}), defaults[argument.arg])
            else:
                names[argument.arg] = NOTHING
    for rest in (spec.vararg, spec.kwarg):
        if rest is not None:
            names[rest.arg] = UNKNOWN
    return names


def _static_names(code: Code, module: str, function: Function, owner: str) -> dict[str, Held]:
    """What the parameters of a function hold: for a module-level function the service modules
    call and never take as a value, what those calls hand it; otherwise what the annotations
    say, ``self`` an object of the class that owns the method."""
    sites = None if owner else code.entries.get(f"{module}:{function.name}")
    if sites:
        names: dict[str, Held] = {}
        for arguments in sites:
            _merge(names, _bound(code, module, function, arguments, 0))
        return names
    names = _bound(code, module, function, None, 0)
    first = _parameters(function)[:1]
    if owner and first and not _is_static(function):
        names[first[0]] = (
            UNKNOWN
            if _decorated(function, frozenset({"classmethod"}))
            else Held(frozenset({owner}))
        )
    return names


def _returns(code: Code, module: str, owner: str, function: Function) -> Held:
    """What a property's body returns; what its annotation says when it returns nothing (a
    protocol's property)."""
    names = _static_names(code, module, function, owner)
    scope = Scope(module, _locals(code, module, function, names))
    returned = [
        node.value
        for node in ast.walk(function)
        if isinstance(node, ast.Return) and node.value is not None
    ]
    if not returned:
        return _annotation_value(code, module, function.returns)
    return _union(_evaluate(code, scope, value) for value in returned)


def _callees(code: Code, scope: Scope, call: ast.Call) -> list[tuple[Body, Function, int]]:
    """What ``call`` runs, when the guard can read it: each service method the called value may
    be bound to (``self.<method>``, ``self.<attribute>.<method>``, a method held as a value, a
    method named on its class or on ``type(x)``, an object's ``__call__``), or a module-level
    function of a service module (``_function_named``). With the body it would be read as before
    anything is handed to it, and the number of leading parameters the call does not fill (a
    method's ``self``)."""
    found: list[tuple[Body, Function, int]] = []
    func = call.func
    if _is_super_init(call):
        base = _super_init(code, scope)
        return [] if base is None else [(*base, 1)]
    built = _class_called(code, scope, func)
    if built is not None:
        # Building an object runs its `__init__`, handed what the call hands.
        init = f"{built[2]}.__init__"
        if init in code.methods:
            found.append((_method_body(code, init), code.methods[init], 1))
        return found
    unbound = frozenset[str]()
    if isinstance(func, ast.Attribute):
        unbound = _unbound_methods(code, scope, func)
    callee = _evaluate(code, scope, func)
    called = {f"{owner}.__call__" for owner in callee.classes} & code.methods.keys()
    for key in sorted((callee.methods - code.properties) | called):
        method = code.methods[key]
        # A method called on its class is handed its `self` as the first argument; a class
        # method is handed its class however it is called.
        classmethod = _decorated(method, frozenset({"classmethod"}))
        bound = (key not in unbound and not _is_static(method)) or classmethod
        found.append((_method_body(code, key), method, 1 if bound else 0))
    function = _function_called(code, scope, func)
    if function is not None:
        module, node = function
        found.append((Body("", "", module, node.name, False), node, 0))
    return found


def _super_init(code: Code, scope: Scope) -> tuple[Body, Function] | None:
    """The ``__init__`` that ``super().__init__(...)`` runs in the method the walk reads: the
    next one up the line of the class whose body defines that method."""
    if not scope.method:
        return None
    owner = scope.method.split(".", 1)[0]
    defining = code.defined.get(scope.method, scope.method).split(".", 1)[0]
    line = lineage(code.library, code.classes.get(owner, scope.module), owner)
    idents = [code.library.ident(home, node.name) for home, node, _ in line]
    start = idents.index(defining) + 1 if defining in idents else len(line)
    for home, node, _ in line[start:]:
        for item in node.body:
            if isinstance(item, Function) and item.name == "__init__":
                key = f"{code.library.ident(home, node.name)}.__init__"
                found = code.methods.get(key)
                return None if found is None else (Body(owner, "self", home, key, True), found)
    return None
