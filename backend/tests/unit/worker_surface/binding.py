"""What the objects the services build hold, read from every call that builds or stores one."""

from __future__ import annotations

import ast
from collections.abc import Iterator, Mapping, Sequence

from tests.unit.worker_surface.bodies import (
    _argument_values,
    _calls,
    _is_static,
    _is_super_init,
    _parameters,
)
from tests.unit.worker_surface.evaluate import (
    _annotation_value,
    _arguments,
    _bound,
    _class_called,
    _evaluate,
    _function_called,
    _locals,
    _returns,
    _static_names,
)
from tests.unit.worker_surface.held import NOTHING, UNKNOWN, Held, _described, _merge, _merge_held
from tests.unit.worker_surface.library import ROOT_CLASS, ROOT_MODULE, Line, _top_calls, lineage
from tests.unit.worker_surface.model import (
    UNCLEAR,
    Arguments,
    Bound,
    Calls,
    Code,
    Scope,
    _holds_service,
)
from tests.unit.worker_surface.syntax import (
    PROPERTIES,
    Function,
    _dataclass_decorator,
    _decorated,
    _fields,
    _target_names,
    _union_names,
)

__all__ = [
    "bind_members",
]


def _stores_of(
    code: Code, module: str, function: Function, owner: str, names: Mapping[str, Held]
) -> tuple[dict[str, Held], Scope]:
    """What a method stores in ``self`` when its parameters hold ``names``, and the scope it read
    the stores in."""
    first = _parameters(function)[:1]
    names = {**names, first[0]: Held(frozenset({owner}))}
    scope = Scope(module, _locals(code, module, function, names))
    stores: dict[str, Held] = {}
    for attribute, value, _ in code.library.self_stores(function):
        _merge(stores, {attribute: UNKNOWN if value is None else _evaluate(code, scope, value)})
    return stores, scope


def _built_stores(
    code: Code,
    owner: str,
    line: Sequence[Line],
    arguments: Arguments | None,
) -> dict[str, Held]:
    """What an object of ``owner`` stores when it is built with ``arguments``: the nearest
    ``__init__`` up its line, and each one an ``__init__`` hands on to (``super().__init__``), or
    a dataclass's fields."""
    for index, (home, node, _) in enumerate(line):
        init = next(
            (item for item in node.body if isinstance(item, Function) and item.name == "__init__"),
            None,
        )
        if init is not None:
            names = _bound(code, home, init, arguments, 1)
            stores, scope = _stores_of(code, home, init, owner, names)
            for call in _calls(init):
                if _is_super_init(call):
                    handed = _arguments(code, scope, call)
                    _merge(stores, _built_stores(code, owner, line[index + 1 :], handed))
            return stores
        if _dataclass_decorator(node) is not None:
            return _field_stores(code, line[index:], arguments)
    return {}


def _field_stores(
    code: Code,
    line: Sequence[Line],
    arguments: Arguments | None,
) -> dict[str, Held]:
    """What the fields of a dataclass (a base's first) hold when it is built with ``arguments``."""
    fields = [(home, field) for home, node, _ in reversed(line) for field in _fields(node)]
    order = [field.name for _, field in fields if not field.keyword_only]
    given = {} if arguments is None else dict(zip(order, arguments.positional, strict=False))
    stores: dict[str, Held] = {}
    for home, field in fields:
        if arguments is None:
            stores[field.name] = _annotation_value(code, home, field.annotation)
        elif field.name in given:
            stores[field.name] = given[field.name]
        elif field.name in arguments.keywords:
            stores[field.name] = arguments.keywords[field.name]
        elif arguments.unpacked:
            stores[field.name] = UNKNOWN
        elif field.default is not None:
            stores[field.name] = _evaluate(code, Scope(home, {}), field.default)
        else:
            stores[field.name] = NOTHING
    return stores


def _storing(code: Code) -> dict[str, Function]:
    """The methods other than ``__init__`` that store a parameter in ``self`` (``bind``)."""
    found: dict[str, Function] = {}
    for key, function in code.methods.items():
        parameters = set(_parameters(function)[1:]) | {a.arg for a in function.args.kwonlyargs}
        if key.endswith(".__init__") or not parameters:
            continue
        for _, value, _ in code.library.self_stores(function):
            if value is not None and any(
                isinstance(node, ast.Name) and node.id in parameters for node in ast.walk(value)
            ):
                found[key] = function
                break
    return found


def _every_function(code: Code, modules: Sequence[str]) -> Iterator[tuple[str, str, Function]]:
    """(module, class that owns it or "", function) for every method of a class read (inherited
    ones under the class that inherits them) and every other function of the modules."""
    for key, function in code.methods.items():
        yield code.homes[key], key.split(".", 1)[0], function
    for module in modules:
        tree = code.library.tree(module)
        for node in [] if tree is None else tree.body:
            if isinstance(node, Function):
                yield module, "", node
            elif isinstance(node, ast.ClassDef):
                owner = code.library.ident(module, node.name)
                if code.classes.get(owner) == module:
                    continue  # read: its methods are yielded above
                for item in node.body:
                    if isinstance(item, Function):
                        yield module, owner, item


def _declares_services(code: Code, module: str, node: ast.ClassDef) -> bool:
    """The class's ``__init__`` or fields take an object of a service by its annotation."""
    annotations = [field.annotation for field in _fields(node)]
    for item in node.body:
        if isinstance(item, Function) and item.name == "__init__":
            annotations += [
                argument.annotation
                for argument in (*item.args.args, *item.args.kwonlyargs)
                if argument.annotation is not None
            ]
    return any(
        found[2] in code.bearers
        for annotation in annotations
        for name in (_union_names(annotation) or ())
        if (found := code.library.class_of(module, name)) is not None
    )


def read_calls(code: Code, modules: Sequence[str]) -> Calls:
    """Every call in the modules that builds an object of a service module or runs a method
    that stores a parameter, with what it hands over; and in the composition root's
    ``__init__``, every service handed to something the guard does not read."""
    storing = _storing(code)
    stored_names = {key.rsplit(".", 1)[1] for key in storing}
    built: dict[str, list[Arguments]] = {}
    called: dict[str, list[Arguments]] = {}
    unclear: set[str] = set()
    carriers: dict[str, str] = {}
    handovers: set[str] = set()
    entries: dict[str, list[Arguments]] = {}
    taken: set[str] = set()
    stores: dict[str, dict[str, Held]] = {}
    places: list[tuple[Scope, list[ast.Call]]] = []
    for module in modules:
        taken |= code.library.taken_at_top(module)
        # The calls a module makes outside its functions (`STANDARD = AnswerForm(...)`).
        places.append((Scope(module, {}), _top_calls(code.library, module)))
    for module, owner, function in _every_function(code, modules):
        names = _static_names(code, module, function, owner)
        scope = Scope(module, _locals(code, module, function, names))
        taken |= code.library.taken(module, function)
        places.append((scope, code.library.calls(function)))
        _merge_held(stores, _foreign_stores(code, scope, function, owner))
        handovers |= _global_stores(code, scope, function)
        if owner == ROOT_CLASS and function.name == "__init__":
            handovers |= _root_handovers(code, scope, function)
    for scope, calls in places:
        module = scope.module
        for call in calls:
            entry = _function_called(code, scope, call.func)
            if entry is not None:
                key = f"{entry[0]}:{entry[1].name}"
                entries.setdefault(key, []).append(_arguments(code, scope, call))
            target = _class_called(code, scope, call.func)
            if target is not None:
                home, node, name = target
                arguments = _arguments(code, scope, call)
                built.setdefault(name, []).append(arguments)
                if name not in code.classes and (
                    arguments.bear(code) or _declares_services(code, home, node)
                ):
                    carriers[name] = home
            elif isinstance(call.func, ast.Attribute) and call.func.attr in stored_names:
                receiver = _evaluate(code, scope, call.func.value)
                if not receiver.named:
                    unclear.add(call.func.attr)
                for name in receiver.classes:
                    key = f"{name}.{call.func.attr}"
                    if key in storing:
                        called.setdefault(key, []).append(_arguments(code, scope, call))
    every: dict[str, Sequence[Arguments] | None] = {
        key: None if key in taken else tuple(calls) for key, calls in entries.items()
    }
    every.update(dict.fromkeys(taken))
    return Calls(built, called, frozenset(unclear), carriers, frozenset(handovers), every, stores)


def _global_stores(code: Code, scope: Scope, function: Function) -> set[str]:
    """A service, or what one went into, stored in a module global (``global _DOCS``), as
    "global module.name <- what is stored": any code may take it from there."""
    names = {
        name for node in ast.walk(function) if isinstance(node, ast.Global) for name in node.names
    }
    found: set[str] = set()
    for name, value in code.library.assignments(function):
        if name not in names or value is None:
            continue
        stored = _evaluate(code, scope, value)
        if _holds_service(code, stored) or stored.lost or stored.wrapped:
            found.add(f"global {scope.module}.{name} <- {_described(stored)}")
    return found


def _foreign_stores(
    code: Code, scope: Scope, function: Function, owner: str
) -> dict[str, dict[str, Held]]:
    """``<object>.<attribute> = <value>`` where the object is one of a class read and is not the
    method's own ``self`` (``self.links.x = ...``, the root's ``self.a.b = self.c``): class ->
    attribute -> what is stored there."""
    first = _parameters(function)[:1] if owner and not _is_static(function) else []
    found: dict[str, dict[str, Held]] = {}
    for node in ast.walk(function):
        pairs: list[tuple[ast.expr, ast.expr]] = []
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign | ast.AugAssign) and node.value is not None:
            pairs = [(node.target, node.value)]
        for target, value in pairs:
            if not isinstance(target, ast.Attribute) or (
                isinstance(target.value, ast.Name) and target.value.id in first
            ):
                continue
            for name in _evaluate(code, scope, target.value).classes & code.classes.keys():
                _merge(found.setdefault(name, {}), {target.attr: _evaluate(code, scope, value)})
    return found


def _reads_call(code: Code, scope: Scope, call: ast.Call) -> bool:
    """The guard reads what the call runs: a class it read, a service method, or a function of a
    service module."""
    built = _class_called(code, scope, call.func)
    if built is not None:
        return built[2] in code.classes
    return bool(_evaluate(code, scope, call.func).methods) or (
        _function_called(code, scope, call.func) is not None
    )


def _root_handovers(code: Code, scope: Scope, function: Function) -> set[str]:
    """Where the composition root hands a service, or a method bound to one, to an object or a
    call the guard does not read, which may call it later."""
    found: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and not _reads_call(code, scope, node):
            for value in _argument_values(node):
                handed = _evaluate(code, scope, value)
                if _holds_service(code, handed) or handed.wrapped:
                    found.add(f"{ROOT_CLASS}:{ast.unparse(node.func)} <- {_described(handed)}")
        stores: list[tuple[ast.expr, ast.expr]] = []
        if isinstance(node, ast.Assign):
            stores = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign | ast.AugAssign) and node.value is not None:
            stores = [(node.target, node.value)]
        for target, value in stores:
            if not isinstance(target, ast.Attribute) or (
                isinstance(target.value, ast.Name) and target.value.id == "self"
            ):
                continue
            if _evaluate(code, scope, target.value).classes & code.classes.keys():
                continue  # an object of a class read holds it (`_foreign_stores`)
            stored = _evaluate(code, scope, value)
            if _holds_service(code, stored) or stored.wrapped:
                found.add(f"{ROOT_CLASS}:{ast.unparse(target)} <- {_described(stored)}")
    return found


def bind_members(code: Code, modules: Sequence[str]) -> Bound:
    """What each class read (and the composition root) holds in each attribute: what the calls
    that build its objects hand its ``__init__`` (or its fields), what the calls of a method that
    stores a parameter hand that method (``bind(...)``), what any other method stores, and what
    a property returns. A class that no call the guard reads builds stores what the annotations
    of its ``__init__`` say."""
    calls = read_calls(code, modules)
    held: dict[str, dict[str, Held]] = {}
    below = _subclasses(code)
    for owner, module in [*code.classes.items(), (ROOT_CLASS, ROOT_MODULE)]:
        line = lineage(code.library, module, owner)
        stores: dict[str, Held] = {}
        # A base no call builds is only ever one of its subclasses (`_subclasses`, below).
        built = calls.built.get(owner) or ([] if below.get(owner) else [None])
        for arguments in built:
            _merge(stores, _built_stores(code, owner, line, arguments))
        _merge(stores, calls.stores.get(owner, {}))
        _merge(stores, _class_attributes(code, line))
        seen = {"__init__"}
        for home, node, _ in line:
            for item in node.body:
                if not isinstance(item, Function) or item.name in seen:
                    continue
                seen.add(item.name)
                key = f"{owner}.{item.name}"
                if _decorated(item, PROPERTIES):
                    _merge(stores, {item.name: _returns(code, home, owner, item)})
                    continue
                entries: list[Arguments | None] = [*calls.called.get(key, ())] or [None]
                if item.name in calls.unclear and key in calls.called:
                    entries.append(UNCLEAR)
                if not code.library.self_stores(item):
                    continue
                for arguments in entries:
                    names = _bound(code, home, item, arguments, 1)
                    _merge(stores, _stores_of(code, home, item, owner, names)[0])
        if stores:
            held[owner] = stores
    for base, subclasses in below.items():
        if base in calls.built:
            continue
        for subclass in subclasses:
            _merge(held.setdefault(base, {}), held.get(subclass, {}))
    return Bound(held, calls.carriers, calls.handovers, calls.entries)


def _class_attributes(code: Code, line: Sequence[Line]) -> dict[str, Held]:
    """What a class body binds outside its methods (``_parse = staticmethod(parse)``), read in
    its module; a dataclass's fields are its objects' and are read where it is built."""
    found: dict[str, Held] = {}
    for home, node, _ in line:
        fields = {field.name for field in _fields(node)}
        for item in node.body:
            if isinstance(item, ast.Assign):
                names = [name for target in item.targets for name in _target_names(target)]
                value: ast.expr | None = item.value
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                names, value = [item.target.id], item.value
            else:
                continue
            for name in names:
                if name not in fields and name not in found:
                    read = NOTHING if value is None else _evaluate(code, Scope(home, {}), value)
                    found[name] = read
    return found


def _subclasses(code: Code) -> dict[str, set[str]]:
    """Each class read -> the classes read that have it up their line."""
    found: dict[str, set[str]] = {}
    for owner, module in code.classes.items():
        for home, node, _ in lineage(code.library, module, owner)[1:]:
            found.setdefault(code.library.ident(home, node.name), set()).add(owner)
    return found
