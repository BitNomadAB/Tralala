"""What a module and a class declare, read from their syntax alone."""

from __future__ import annotations

import ast
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass

__all__ = [
    "PROPERTIES",
    "Function",
    "ModuleNames",
    "_annotated",
    "_annotation_names",
    "_dataclass_decorator",
    "_decorated",
    "_fields",
    "_is_protocol",
    "_module_names",
    "_sibling_classes",
    "_target_names",
    "_top_level",
    "_union_names",
    "held_by",
    "module_functions",
]


Function = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True, slots=True)
class ModuleNames:
    """What one service module defines and what it imports from its siblings."""

    functions: Mapping[str, Function]  # its module-level functions
    names: Mapping[str, tuple[str, str]]  # local name -> (sibling module, the name there)
    modules: Mapping[str, str]  # local name -> the sibling module `from . import` binds to it


PROPERTIES = frozenset({"property", "cached_property"})


def _module_names(tree: ast.Module) -> ModuleNames:
    """The relative imports anywhere in the module (one inside a function included) and the
    functions at its top level."""
    names: dict[str, tuple[str, str]] = {}
    modules: dict[str, str] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ImportFrom) and node.level == 1):
            continue
        for alias in node.names:
            if node.module:
                names[alias.asname or alias.name] = (node.module, alias.name)
            else:
                modules[alias.asname or alias.name] = alias.name
    functions = {node.name: node for node in tree.body if isinstance(node, Function)}
    return ModuleNames(functions, names, modules)


def _top_level(statements: Sequence[ast.stmt]) -> dict[str, ast.stmt]:
    found: dict[str, ast.stmt] = {}
    for node in statements:
        if isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                found[(alias.asname or alias.name).split(".", 1)[0]] = node
        elif isinstance(node, Function | ast.ClassDef):
            found[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                found.update(dict.fromkeys(_target_names(target), node))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found[node.target.id] = node
        elif isinstance(node, ast.TypeAlias):
            found[node.name.id] = node
        elif isinstance(node, ast.If):
            found.update(_top_level([*node.body, *node.orelse]))
        elif isinstance(node, ast.Try):
            handled = [statement for handler in node.handlers for statement in handler.body]
            found.update(_top_level([*node.body, *handled, *node.orelse, *node.finalbody]))
    return found


def _target_names(target: ast.expr) -> list[str]:
    return [node.id for node in ast.walk(target) if isinstance(node, ast.Name)]


def module_functions(source: str, filename: str = "<catalogue>") -> dict[str, Function]:
    tree = ast.parse(source, filename)
    return {node.name: node for node in tree.body if isinstance(node, Function)}


def _sibling_classes(tree: ast.Module, module: str) -> dict[str, str]:
    """class -> sibling service module, for every name a module imports relatively (the
    ``TYPE_CHECKING`` imports included) and every class it defines."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
            for alias in node.names:
                found[alias.asname or alias.name] = node.module
    found.update({node.name: module for node in tree.body if isinstance(node, ast.ClassDef)})
    return found


def _names_type(annotation: ast.expr, name: str) -> bool:
    """``name`` or ``<module>.name``, subscripted or not."""
    target = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    return (isinstance(target, ast.Name) and target.id == name) or (
        isinstance(target, ast.Attribute) and target.attr == name
    )


def _union_names(annotation: ast.expr) -> tuple[str, ...] | None:
    """The names a union of plain names is made of: ``T``, ``T | None``, ``Optional[T]``,
    ``Union[A, B]``, each part of it possibly quoted. None for any other annotation."""
    if isinstance(annotation, ast.Name):
        return (annotation.id,)
    if isinstance(annotation, ast.Constant):
        if annotation.value is None:
            return ()
        if not isinstance(annotation.value, str):
            return None
        try:
            return _union_names(ast.parse(annotation.value, mode="eval").body)
        except SyntaxError:
            return None
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        left, right = _union_names(annotation.left), _union_names(annotation.right)
        return None if left is None or right is None else (*left, *right)
    if isinstance(annotation, ast.Subscript) and (
        _names_type(annotation.value, "Optional") or _names_type(annotation.value, "Union")
    ):
        inner = annotation.slice
        elements = inner.elts if isinstance(inner, ast.Tuple) else [inner]
        parts = [_union_names(part) for part in elements]
        if any(part is None for part in parts):
            return None
        return tuple(name for part in parts if part is not None for name in part)
    return None


def _annotated(annotation: ast.expr | None) -> str | None:
    """The class an annotation names: ``T``, or the ``T`` of ``T | None`` or ``Optional[T]``,
    quoted or not."""
    names = None if annotation is None else _union_names(annotation)
    return names[0] if names else None


def held_by(init: Function) -> dict[str, str]:
    """``self`` attribute -> class, as ``__init__`` stores it: a parameter by its annotation, an
    annotated attribute by its annotation, or an object built there by its class."""
    annotated = {
        argument.arg: name
        for argument in (*init.args.posonlyargs, *init.args.args, *init.args.kwonlyargs)
        if (name := _annotated(argument.annotation)) is not None
    }
    held: dict[str, str] = {}
    for statement in ast.walk(init):
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value, annotation = statement.targets[0], statement.value, None
        elif isinstance(statement, ast.AnnAssign):
            target, value, annotation = statement.target, statement.value, statement.annotation
        else:
            continue
        if not (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
        ):
            continue
        name = _annotated(annotation)
        if name is None and isinstance(value, ast.Name):
            name = annotated.get(value.id)
        if name is None and isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
            name = value.func.id
        if name is not None:
            held[target.attr] = name
    return held


def _is_protocol(node: ast.ClassDef) -> bool:
    """The class names ``Protocol`` among its own bases (a class that subclasses a protocol is
    not one)."""
    return any(_names_type(base, "Protocol") for base in node.bases)


def _dataclass_decorator(node: ast.ClassDef) -> ast.expr | None:
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if _names_type(target, "dataclass"):
            return decorator
    return None


@dataclass(frozen=True, slots=True)
class Field:
    """A dataclass field: a parameter of the class's ``__init__`` that is stored as it is."""

    name: str
    annotation: ast.expr
    default: ast.expr | None
    keyword_only: bool


def _fields(node: ast.ClassDef) -> list[Field]:
    """The fields a dataclass declares itself, in order; none for any other class."""
    decorator = _dataclass_decorator(node)
    if decorator is None:
        return []
    keyword_only = isinstance(decorator, ast.Call) and any(
        keyword.arg == "kw_only"
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
        for keyword in decorator.keywords
    )
    found: list[Field] = []
    for item in node.body:
        if not (isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)):
            continue
        if _names_type(item.annotation, "KW_ONLY"):
            keyword_only = True
        elif not _names_type(item.annotation, "ClassVar"):
            found.append(Field(item.target.id, item.annotation, item.value, keyword_only))
    return found


def _decorated(function: Function, names: frozenset[str]) -> bool:
    return any(
        _names_type(decorator, name) for decorator in function.decorator_list for name in names
    )


# Subscripted names whose arguments are the annotation itself, not the items of a container.
WRAPPING_TYPES = frozenset(
    {"Optional", "Union", "Annotated", "ClassVar", "Final", "Required", "NotRequired", "ReadOnly"}
)


def _annotation_names(node: ast.expr, nested: bool) -> Iterator[tuple[str, bool]]:
    """Each name an annotation is made of, and whether it stands inside a container's arguments
    (``list[T]``, ``dict[str, T]``) rather than for the value itself."""
    if isinstance(node, ast.Name):
        yield node.id, nested
    elif isinstance(node, ast.Attribute):
        yield node.attr, nested
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            yield from _annotation_names(ast.parse(node.value, mode="eval").body, nested)
        except SyntaxError:
            return
    elif isinstance(node, ast.BinOp):
        yield from _annotation_names(node.left, nested)
        yield from _annotation_names(node.right, nested)
    elif isinstance(node, ast.Subscript):
        yield from _annotation_names(node.value, nested)
        inner = nested or not any(_names_type(node.value, name) for name in WRAPPING_TYPES)
        parts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        for part in parts:
            yield from _annotation_names(part, inner)
    else:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                yield from _annotation_names(child, True)
