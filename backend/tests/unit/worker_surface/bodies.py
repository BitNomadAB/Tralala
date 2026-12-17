"""What a function body says, read from its syntax alone."""

from __future__ import annotations

import ast
from collections.abc import Iterator

from tests.unit.worker_surface.syntax import Function

__all__ = [
    "CLOSURE",
    "_aliases",
    "_all_parameters",
    "_argument_values",
    "_assignments",
    "_bindings",
    "_body",
    "_calls",
    "_calls_a_base",
    "_class_of_expression",
    "_is_static",
    "_is_stub",
    "_is_super_init",
    "_literal",
    "_own_nodes",
    "_parameters",
    "_receiver",
    "_receivers",
    "_self_stores",
    "_service_call",
]


def _class_of_expression(node: ast.expr) -> ast.expr | None:
    """``x`` of ``type(x)`` or of ``x.__class__``."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "type"
        and len(node.args) == 1
        and not node.keywords
    ):
        return node.args[0]
    if isinstance(node, ast.Attribute) and node.attr == "__class__":
        return node.value
    return None


def _argument_values(call: ast.Call) -> list[ast.expr]:
    return [
        *(part.value if isinstance(part, ast.Starred) else part for part in call.args),
        *(keyword.value for keyword in call.keywords),
    ]


def _own_nodes(function: Function) -> Iterator[ast.AST]:
    """The nodes of a body, without those of the functions, lambdas and classes inside it."""
    pending: list[ast.AST] = list(function.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, Function | ast.Lambda | ast.ClassDef):
            pending += ast.iter_child_nodes(node)


def _is_stub(function: Function) -> bool:
    """A body that only declares (``...``, ``pass``, a docstring, a ``raise``)."""
    return all(
        isinstance(statement, ast.Pass | ast.Raise)
        or (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
        for statement in function.body
    )


def _assigned(target: ast.expr, value: ast.expr | None) -> list[tuple[str, ast.expr | None]]:
    """Each name a target binds, with the value it takes (None: one the guard cannot tell)."""
    if isinstance(target, ast.Name):
        return [(target.id, value)]
    if isinstance(target, ast.Starred):
        return _assigned(target.value, value)
    if not isinstance(target, ast.Tuple | ast.List):
        return []
    if (
        isinstance(value, ast.Tuple | ast.List)
        and len(value.elts) == len(target.elts)
        and not any(isinstance(part, ast.Starred) for part in (*value.elts, *target.elts))
    ):
        pairs = zip(target.elts, value.elts, strict=True)
        return [pair for part, given in pairs for pair in _assigned(part, given)]
    # Each name takes a part of the whole, which holds a service only if the whole does.
    return [pair for part in target.elts for pair in _assigned(part, value)]


def _assignments(function: Function) -> list[tuple[str, ast.expr | None]]:
    """Every local name the body binds (by an assignment, a loop, a ``with``), with the value."""
    found: list[tuple[str, ast.expr | None]] = []
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                found += _assigned(target, node.value)
        elif isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr):
            if node.value is not None:
                found += _assigned(node.target, node.value)
        elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
            if isinstance(node.iter, ast.Tuple | ast.List | ast.Set):
                found += [pair for part in node.iter.elts for pair in _assigned(node.target, part)]
            else:
                # An element of what is iterated: read as a subscript of it, which holds no
                # service when the iterable holds none.
                element = ast.Subscript(value=node.iter, slice=ast.Constant(value=0))
                found += _assigned(node.target, element)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            entered = ast.Call(
                func=ast.Attribute(value=node.context_expr, attr="__enter__"), args=[], keywords=[]
            )
            found += _assigned(node.optional_vars, entered)
        elif isinstance(node, ast.Match):
            found += _captured(node)
        if node is not function and isinstance(node, Function | ast.Lambda):
            found += _defaults(node.args)
            if isinstance(node, Function):
                found.append((node.name, _closure(node)))
    return found


def _captured(node: ast.Match) -> list[tuple[str, ast.expr | None]]:
    """The names a ``match`` binds: a whole-subject capture holds the subject, any other an item
    of it."""
    found: list[tuple[str, ast.expr | None]] = []
    element = ast.Subscript(value=node.subject, slice=ast.Constant(value=0))
    for case in node.cases:
        top = case.pattern
        while isinstance(top, ast.MatchAs) and top.name is not None:
            found.append((top.name, node.subject))
            if top.pattern is None:
                break
            top = top.pattern
        for part in ast.walk(case.pattern):
            name = None
            if isinstance(part, ast.MatchAs | ast.MatchStar):
                name = part.name
            elif isinstance(part, ast.MatchMapping):
                name = part.rest
            if name is not None and all(name != bound for bound, _ in found):
                found.append((name, element))
    return found


def _defaults(arguments: ast.arguments) -> list[tuple[str, ast.expr | None]]:
    """The parameters of a function or lambda written inside a body that have a default, with
    it (``lambda docs=self.documents: ...``)."""
    ordered = [*arguments.posonlyargs, *arguments.args]
    defaulted = ordered[len(ordered) - len(arguments.defaults) :]
    pairs = list(zip(defaulted, arguments.defaults, strict=True))
    pairs += [
        (argument, default)
        for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True)
        if default is not None
    ]
    return [(argument.arg, default) for argument, default in pairs]


CLOSURE = "<closure>"


def _closure(function: Function) -> ast.expr:
    """A function written inside a body, as a value: a closure over the names its body reads
    (``CLOSURE(name, *names)``, which ``_value_of`` reads)."""
    read: list[ast.expr] = [
        ast.Name(id=node.id)
        for node in ast.walk(function)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    ]
    named = ast.Constant(function.name)
    return ast.Call(func=ast.Name(id=CLOSURE), args=[named, *read], keywords=[])


def _self_stores(function: Function) -> list[tuple[str, ast.expr | None, ast.expr | None]]:
    """``self.<attribute> = <value>`` anywhere in a method: the attribute, the value (None where
    the guard cannot tell which part of it is stored) and the assignment's annotation."""
    first = _parameters(function)[:1]
    if not first or _is_static(function):
        return []
    found: list[tuple[str, ast.expr | None, ast.expr | None]] = []

    def store(target: ast.expr, value: ast.expr | None, annotation: ast.expr | None) -> None:
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == first[0]
        ):
            found.append((target.attr, value, annotation))
        elif isinstance(target, ast.Tuple | ast.List):
            values = value.elts if isinstance(value, ast.Tuple | ast.List) else None
            for index, part in enumerate(target.elts):
                matched = values is not None and len(values) == len(target.elts)
                store(part, values[index] if values is not None and matched else None, None)

    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                store(target, node.value, None)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            store(node.target, node.value, node.annotation)
        elif isinstance(node, ast.AugAssign):
            store(node.target, node.value, None)
    return found


def _is_super_init(call: ast.Call) -> bool:
    func = call.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "__init__"
        and isinstance(func.value, ast.Call)
        and isinstance(func.value.func, ast.Name)
        and func.value.func.id == "super"
    )


def _parameters(function: Function) -> list[str]:
    return [argument.arg for argument in (*function.args.posonlyargs, *function.args.args)]


def _all_parameters(function: Function) -> set[str]:
    return {*_parameters(function), *(argument.arg for argument in function.args.kwonlyargs)}


def _body(function: Function) -> list[ast.stmt]:
    """The statements after the docstring."""
    body = function.body
    first = body[0] if body else None
    if (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        return body[1:]
    return body


def _literal(call: ast.Call) -> str | None:
    first = call.args[0] if len(call.args) == 1 else None
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def _calls(function: Function) -> Iterator[ast.Call]:
    return (node for node in ast.walk(function) if isinstance(node, ast.Call))


def _receiver(call: ast.Call, function: Function, name: str | None, offset: int) -> str | None:
    """The parameter of ``function`` that ``call`` passes the local ``name`` to."""
    if name is None:
        return None
    positional = _parameters(function)[offset:]
    for index, argument in enumerate(call.args):
        if isinstance(argument, ast.Name) and argument.id == name and index < len(positional):
            return positional[index]
    accepted = _all_parameters(function)
    for keyword in call.keywords:
        if (
            keyword.arg in accepted
            and isinstance(keyword.value, ast.Name)
            and keyword.value.id == name
        ):
            return keyword.arg
    return None


def _bindings(call: ast.Call, function: Function, offset: int) -> Iterator[tuple[ast.expr, str]]:
    """Each argument of ``call`` with the parameter of ``function`` that receives it, as far as
    the guard can tell: positional ones up to a starred argument, and the keywords it names."""
    positional = _parameters(function)[offset:]
    for index, argument in enumerate(call.args):
        if isinstance(argument, ast.Starred) or index >= len(positional):
            break
        yield argument, positional[index]
    accepted = _all_parameters(function)
    for keyword in call.keywords:
        if keyword.arg in accepted:
            yield keyword.value, keyword.arg


def _is_static(function: Function) -> bool:
    return any(
        isinstance(decorator, ast.Name) and decorator.id == "staticmethod"
        for decorator in function.decorator_list
    )


def _calls_a_base(call: ast.Call) -> bool:
    """``super().<method>(...)``: the body of a base class that the class replaced, which the
    guard holds under no name. ``super().__init__(...)`` is not one: what every ``__init__`` up
    the line stores is read when the class is (``build_code``)."""
    func = call.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr != "__init__"
        and isinstance(func.value, ast.Call)
        and isinstance(func.value.func, ast.Name)
        and func.value.func.id == "super"
    )


def _service_call(call: ast.Call, services: frozenset[str]) -> tuple[str, str] | None:
    """`services.<attribute>.<method>(...)` as (attribute, method)."""
    func = call.func
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Attribute)
        and isinstance(func.value.value, ast.Name)
        and func.value.value.id in services
    ):
        return func.value.attr, func.attr
    return None


def _aliases(function: Function, given: frozenset[str]) -> frozenset[str]:
    """``given`` and every local name a body gives one of them (``svc = services``)."""
    found = set(given)
    changed = bool(found)
    while changed:
        changed = False
        for name, value in _assignments(function):
            if isinstance(value, ast.Name) and value.id in found and name not in found:
                found.add(name)
                changed = True
    return frozenset(found)


def _receivers(
    call: ast.Call, function: Function, names: frozenset[str], offset: int
) -> frozenset[str]:
    """The parameters of ``function`` that ``call`` passes one of the local ``names`` to."""
    return frozenset(
        parameter
        for value, parameter in _bindings(call, function, offset)
        if isinstance(value, ast.Name) and value.id in names
    )
