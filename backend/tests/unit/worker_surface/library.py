"""The service modules, each parsed once, and the classes and functions their names mean."""

from __future__ import annotations

import ast
import builtins
from collections.abc import Callable, Iterable, Mapping

from tests.unit.worker_surface.bodies import _assignments, _calls, _self_stores
from tests.unit.worker_surface.held import NOTHING, UNKNOWN, Held
from tests.unit.worker_surface.syntax import (
    Function,
    ModuleNames,
    _module_names,
    _sibling_classes,
    _top_level,
)

__all__ = [
    "ROOT_CLASS",
    "ROOT_MODULE",
    "ClassRef",
    "Library",
    "Line",
    "_class_named",
    "_collisions",
    "_function_named",
    "_module_closure",
    "_names_root",
    "_top_calls",
    "_top_classes",
    "_with_sources",
    "lineage",
]


BUILTIN_NAMES = frozenset(dir(builtins))


class Library:
    """The service modules, each read and parsed once, when it is first asked for."""

    def __init__(self, read_module: Callable[[str], str]) -> None:
        self._read = read_module
        self._trees: dict[str, ast.Module | None] = {}
        self._names: dict[str, ModuleNames | None] = {}
        self._siblings: dict[str, Mapping[str, str]] = {}
        self._top: dict[str, Mapping[str, ast.stmt]] = {}
        self._values: dict[tuple[str, str], Held] = {}
        self._lines: dict[tuple[str, str], list[Line]] = {}
        self._assigned: dict[Function, list[tuple[str, ast.expr | None]]] = {}
        self._stores: dict[Function, list[tuple[str, ast.expr | None, ast.expr | None]]] = {}
        self._taken: dict[tuple[str, Function], frozenset[str]] = {}
        self._top_taken: dict[str, frozenset[str]] = {}
        self._calls: dict[Function, list[ast.Call]] = {}
        self._classes: dict[tuple[str, str], ClassRef | None] = {}
        # class -> the module that defines it, for every class ``class_of`` found
        self.defined: dict[str, str] = {}
        # the names two or more modules of the services give a class of their own
        self.collisions: frozenset[str] = frozenset()

    def ident(self, module: str, name: str) -> str:
        """How the guard names the class ``name`` that ``module`` defines: by its name, or as
        ``name@module`` where another module of the services defines a class of that name."""
        return f"{name}@{module}" if name in self.collisions else name

    # What follows only reads syntax, so the library keeps it for the build it serves.

    def line(self, module: str, name: str) -> list[Line]:
        if (module, name) not in self._lines:
            self._lines[(module, name)] = _lineage(self, module, name)
        return self._lines[(module, name)]

    def assignments(self, function: Function) -> list[tuple[str, ast.expr | None]]:
        if function not in self._assigned:
            self._assigned[function] = _assignments(function)
        return self._assigned[function]

    def self_stores(
        self, function: Function
    ) -> list[tuple[str, ast.expr | None, ast.expr | None]]:
        if function not in self._stores:
            self._stores[function] = _self_stores(function)
        return self._stores[function]

    def calls(self, function: Function) -> list[ast.Call]:
        if function not in self._calls:
            self._calls[function] = list(_calls(function))
        return self._calls[function]

    def taken_at_top(self, module: str) -> frozenset[str]:
        """"module:function" of each module-level function the module takes as a value outside
        its functions (a table of functions, a class attribute), or wraps in a decorator."""
        if module not in self._top_taken:
            tree = self.tree(module)
            found: set[str] = set()
            for node in [] if tree is None else tree.body:
                if isinstance(node, Function) and node.decorator_list:
                    found.add(f"{module}:{node.name}")
                parts = node.body if isinstance(node, ast.ClassDef) else [node]
                for part in parts:
                    if not isinstance(part, Function):
                        found |= _names_taken(self, module, part)
            self._top_taken[module] = frozenset(found)
        return self._top_taken[module]

    def taken(self, module: str, function: Function) -> frozenset[str]:
        if (module, function) not in self._taken:
            self._taken[(module, function)] = frozenset(_names_taken(self, module, function))
        return self._taken[(module, function)]

    def tree(self, module: str) -> ast.Module | None:
        if module not in self._trees:
            try:
                self._trees[module] = ast.parse(self._read(module), f"{module}.py")
            except (KeyError, OSError):
                self._trees[module] = None  # not a service module the guard can read
        return self._trees[module]

    def names(self, module: str) -> ModuleNames | None:
        if module not in self._names:
            tree = self.tree(module)
            self._names[module] = None if tree is None else _module_names(tree)
        return self._names[module]

    def function(self, module: str, name: str) -> tuple[str, Function] | None:
        """The module-level function ``name`` means in ``module``, with the module that defines
        it: its own, or the one a sibling it is imported from defines, however often it was
        imported on. None for anything else."""
        seen: set[tuple[str, str]] = set()
        while (module, name) not in seen:
            seen.add((module, name))
            found = self.names(module)
            if found is None:
                return None
            function = found.functions.get(name)
            if function is not None:
                return module, function
            origin = found.names.get(name)
            if origin is None:
                return None
            module, name = origin
        return None

    def siblings(self, module: str) -> Mapping[str, str]:
        """Every name the module imports relatively, and its own classes (``_sibling_classes``)."""
        if module not in self._siblings:
            tree = self.tree(module)
            self._siblings[module] = {} if tree is None else _sibling_classes(tree, module)
        return self._siblings[module]

    def top_level(self, module: str) -> Mapping[str, ast.stmt]:
        """Each name the module binds at its top level (``TYPE_CHECKING`` imports included), with
        the statement that binds it."""
        if module not in self._top:
            tree = self.tree(module)
            self._top[module] = {} if tree is None else _top_level(tree.body)
        return self._top[module]

    def class_of(self, module: str, name: str) -> ClassRef | None:
        """The class of a service module ``name`` means in ``module``, with the module that defines
        it and the guard's name for it (``ident``): one of its own, or one it imports from a
        sibling, however often imported on."""
        if (module, name) not in self._classes:
            self._classes[(module, name)] = self._class_of(module, name)
        return self._classes[(module, name)]

    def _class_of(self, module: str, name: str) -> ClassRef | None:
        seen: set[tuple[str, str]] = set()
        while (module, name) not in seen:
            seen.add((module, name))
            tree = self.tree(module)
            if tree is None:
                return None
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and node.name == name:
                    ident = self.ident(module, name)
                    self.defined.setdefault(ident, module)
                    return module, node, ident
            names = self.names(module)
            origin = None if names is None else names.names.get(name)
            if origin is None:
                return None
            module, name = origin
        return None

    def top_value(self, module: str, name: str) -> Held:
        """What a name no function binds holds: a builtin, a function or a value of the module
        holds no service; a service class taken as a value, and a name the module does not bind,
        are something the guard cannot name."""
        if (module, name) not in self._values:
            statement = self.top_level(module).get(name)
            if statement is None:
                value = NOTHING if name in BUILTIN_NAMES else UNKNOWN
            elif isinstance(statement, Function):
                value = NOTHING
            elif isinstance(statement, ast.ClassDef | ast.Import | ast.ImportFrom):
                value = UNKNOWN if self.class_of(module, name) is not None else NOTHING
            else:
                classes = (
                    node
                    for node in ast.walk(statement)
                    if isinstance(node, ast.Name) and self.class_of(module, node.id) is not None
                )
                value = UNKNOWN if any(True for _ in classes) else NOTHING
            self._values[(module, name)] = value
        return self._values[(module, name)]


# A class of a service module: the module that defines it, its syntax, the guard's name for it.
type ClassRef = tuple[str, ast.ClassDef, str]


# A class in a line of classes: the module that defines it, its syntax and the classes that
# module names (``_sibling_classes``).
type Line = tuple[str, ast.ClassDef, Mapping[str, str]]


def lineage(library: Library, module: str, class_name: str) -> list[Line]:
    """The class and its bases as ``_lineage`` reads them, once per build."""
    return library.line(module, class_name)


def _lineage(library: Library, module: str, class_name: str) -> list[Line]:
    """The class and the base classes the guard can read, nearest first (the class, then each
    base in the order it is named, a base's own bases before the next one): the module that
    defines each, its syntax and the classes that module names. A base that is not a class of a
    service module (``Protocol``, a class of another package) is left out."""
    found: list[Line] = []
    pending = [(module, class_name.split("@", 1)[0])]
    seen: set[tuple[str, str]] = set()
    while pending:
        current = pending.pop(0)
        if current in seen:
            continue
        seen.add(current)
        home, name = current
        tree = library.tree(home)
        if tree is None:
            continue
        siblings = library.siblings(home)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == name:
                found.append((home, node, siblings))
                pending[:0] = [
                    (siblings[base.id], base.id)
                    for base in node.bases
                    if isinstance(base, ast.Name) and base.id in siblings
                ]
    return found


ROOT_MODULE = "__init__"  # the composition root, as the library reads it
ROOT_CLASS = "Services"


def _with_sources(
    read_module: Callable[[str], str], sources: Mapping[str, str]
) -> Callable[[str], str]:
    """The service modules, with the composition root and the catalogue's files read from the
    sources the guard was given."""

    def read(module: str) -> str:
        return sources[module] if module in sources else read_module(module)

    return read


def _module_closure(library: Library, starts: Iterable[str]) -> list[str]:
    """The composition root, the catalogue's files and every service module they reach through
    relative imports: the modules whose code the guard may read."""
    found: set[str] = set()
    pending = list(starts)
    while pending:
        module = pending.pop()
        names = library.names(module)
        if module in found or names is None:
            continue
        found.add(module)
        pending += [origin for origin, _ in names.names.values()]
        pending += list(names.modules.values())
    return sorted(found)


def _top_classes(library: Library, module: str) -> list[ast.ClassDef]:
    tree = library.tree(module)
    return [] if tree is None else [node for node in tree.body if isinstance(node, ast.ClassDef)]


def _collisions(library: Library, modules: Iterable[str]) -> frozenset[str]:
    """The class names two or more of the modules define at their top level."""
    homes: dict[str, set[str]] = {}
    for module in modules:
        for node in _top_classes(library, module):
            homes.setdefault(node.name, set()).add(module)
    return frozenset(name for name, found in homes.items() if len(found) > 1)


def _class_named(library: Library, module: str, func: ast.expr) -> ClassRef | None:
    """The class of a service module a call builds: ``Class(...)`` or ``module.Class(...)``."""
    if isinstance(func, ast.Name):
        return library.class_of(module, func.id)
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        names = library.names(module)
        sibling = None if names is None else names.modules.get(func.value.id)
        if sibling is not None:
            return library.class_of(sibling, func.attr)
    return None


def _function_named(library: Library, module: str, func: ast.expr) -> tuple[str, Function] | None:
    """The module-level function of a service module a call runs, named directly
    (``function(...)``, however it was imported) or through its module
    (``module.function(...)``), with the module that defines it."""
    if isinstance(func, ast.Name):
        return library.function(module, func.id)
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        names = library.names(module)
        sibling = None if names is None else names.modules.get(func.value.id)
        if sibling is not None:
            return library.function(sibling, func.attr)
    return None


def _names_root(library: Library, module: str, name: str) -> bool:
    """``name`` is the composition root's class there (``from . import Services``)."""
    names = library.names(module)
    imported = names is not None and names.modules.get(name) == ROOT_CLASS
    return name == ROOT_CLASS and (imported or module == ROOT_MODULE)


def _top_calls(library: Library, module: str) -> list[ast.Call]:
    """The calls in a module's statements outside its functions, its class bodies' included."""
    tree = library.tree(module)
    found: list[ast.Call] = []
    for node in [] if tree is None else tree.body:
        parts = node.body if isinstance(node, ast.ClassDef) else [node]
        for part in parts:
            if not isinstance(part, Function | ast.ClassDef):
                found += [call for call in ast.walk(part) if isinstance(call, ast.Call)]
    return found


def _names_taken(library: Library, module: str, node: ast.AST) -> set[str]:
    """"module:function" of each module-level function of a service module the code names other
    than to call it (a function passed on as a value may be called with anything)."""
    called = {id(call.func) for call in ast.walk(node) if isinstance(call, ast.Call)}
    found: set[str] = set()
    for part in ast.walk(node):
        if isinstance(part, ast.Name | ast.Attribute) and id(part) not in called:
            entry = _function_named(library, module, part)
            if entry is not None:
                found.add(f"{entry[0]}:{entry[1].name}")
    return found
