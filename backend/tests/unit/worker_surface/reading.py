"""The classes the guard reads, settled with what their members hold."""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterable, Mapping, Sequence

from tests.unit.worker_surface.binding import bind_members
from tests.unit.worker_surface.evaluate import _service_typed
from tests.unit.worker_surface.held import Held, _bears, _described
from tests.unit.worker_surface.library import (
    ROOT_CLASS,
    ROOT_MODULE,
    Library,
    _class_named,
    _collisions,
    _function_named,
    _module_closure,
    _top_classes,
    _with_sources,
    lineage,
)
from tests.unit.worker_surface.model import Arguments, Code
from tests.unit.worker_surface.syntax import (
    PROPERTIES,
    Function,
    _annotated,
    _decorated,
    _fields,
    _is_protocol,
    held_by,
    module_functions,
)

__all__ = [
    "build_code",
]


def composition(source: str) -> tuple[dict[str, str], dict[str, str]]:
    """`Services` attribute -> class, and class -> the sibling module it is imported from."""
    tree = ast.parse(source, "<composition root>")
    imported: dict[str, str] = {}
    attributes: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
            for alias in node.names:
                imported[alias.asname or alias.name] = node.module
        if not (isinstance(node, ast.ClassDef) and node.name == ROOT_CLASS):
            continue
        for item in node.body:
            if not (isinstance(item, ast.FunctionDef) and item.name == "__init__"):
                continue
            for statement in ast.walk(item):
                if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
                    target, value = statement.targets[0], statement.value
                elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                    target, value = statement.target, statement.value
                else:
                    continue
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                    and isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                ):
                    attributes[target.attr] = value.func.id
    return attributes, imported


SETTLING_ROUNDS = 40


def _catalogue_sources(catalogue: Sequence[str] | Mapping[str, str]) -> dict[str, str]:
    """The catalogue's files by module name; files given without one are named in order."""
    if isinstance(catalogue, Mapping):
        return dict(catalogue)
    return {f"<catalogue{index}>": source for index, source in enumerate(catalogue)}


def build_code(
    catalogue: Sequence[str] | Mapping[str, str],
    root: str,
    read_module: Callable[[str], str],
) -> Code:
    """The catalogue's functions, the composition root, and every class of the service modules
    (the classes the root builds and the service classes they declare members of first: the
    services). A class has the methods it defines and the ones it inherits (``lineage``), the
    nearest definition of each. What each member holds is then read from the calls that build
    the objects and hand them values (``bind_members``), and the classes it names are read in
    turn, until neither changes. ``catalogue`` is the catalogue's files, by module name or in
    order, the entry module first."""
    sources = _catalogue_sources(catalogue)
    functions: dict[str, Function] = {}
    for source in sources.values():
        functions.update(module_functions(source))
    attributes, imported = composition(root)
    library = Library(_with_sources(read_module, {**sources, ROOT_MODULE: root}))
    modules = _module_closure(library, [ROOT_MODULE, *sources])
    library.collisions = _collisions(library, modules)
    services: dict[str, str] = {}
    for attribute, name in attributes.items():
        found = library.class_of(ROOT_MODULE, name) if name in imported else None
        services[attribute] = name if found is None else found[2]
    every = [(module, node) for module in modules for node in _top_classes(library, module)]
    held: Mapping[str, Mapping[str, Held]] = {}
    entries: Mapping[str, Sequence[Arguments] | None] = {}
    extra: dict[str, str] = {}
    for _ in range(SETTLING_ROUNDS):
        code = _read_classes(functions, services, library, extra, held, entries, tuple(sources))
        bound = bind_members(code, modules)
        more = {name: home for name, home in bound.carriers.items() if name not in code.classes}
        more.update(
            (name, module)
            for module, node in every
            if (name := library.ident(module, node.name)) not in code.classes
            and (module, name) != (ROOT_MODULE, ROOT_CLASS)
            and _worth_reading(code, module, node)
        )
        more.update(
            (base, home)
            for owner, module in code.classes.items()
            for home, node, _ in lineage(library, module, owner)[1:]
            if (base := library.ident(home, node.name)) not in code.classes
        )
        more.update(
            (name, library.defined[name])
            for values in bound.held.values()
            for value in values.values()
            for name in value.classes
            if name not in code.classes and name in library.defined
        )
        if bound.held == held and bound.entries == entries and not more:
            return code.__replace__(unnamed=_unnamed(code, bound.handovers))
        held, entries = bound.held, bound.entries
        extra.update(more)
    raise AssertionError("what the services hold did not settle")


def _worth_reading(code: Code, module: str, node: ast.ClassDef) -> bool:
    """A class of a service module the guard reads although no service builds or holds it: one
    up whose line stands a class it read (it inherits a service's methods), or one whose methods
    build a class or run a module-level function of a service module (they may build a service
    there). Any other class holds no service and builds none: its methods reach a service only
    when one is handed to them, which the walk reports as handed to a call it cannot read."""
    for home, base, _ in lineage(code.library, module, node.name)[1:]:
        if code.library.ident(home, base.name) in code.classes:
            return True
    for item in node.body:
        if not isinstance(item, Function):
            continue
        for call in code.library.calls(item):
            if _class_named(code.library, module, call.func) is not None:
                return True
            if _function_named(code.library, module, call.func) is not None:
                return True
    return False


def _read_classes(
    functions: Mapping[str, Function],
    services: Mapping[str, str],
    library: Library,
    extra: Mapping[str, str],
    held: Mapping[str, Mapping[str, Held]],
    entries: Mapping[str, Sequence[Arguments] | None],
    catalogue: tuple[str, ...],
) -> Code:
    """Every class the composition root builds and every service class one of them declares a
    member of (the services), then every class in ``extra`` and the classes those declare, with
    its methods, inherited ones included."""
    where = {name: library.defined[name] for name in services.values() if name in library.defined}
    where.update(extra)
    methods: dict[str, Function] = {}
    members: dict[str, Mapping[str, str]] = {}
    homes: dict[str, str] = {}
    defined: dict[str, str] = {}
    classes: dict[str, str] = {}
    protocols: set[str] = set()
    properties: set[str] = set()
    read: set[str] = set()
    found = (where, read, methods, members, homes, defined, classes, protocols, properties)
    _read_each_class(library, sorted(set(services.values())), *found)
    _read_each_class(library, sorted(extra), *found)
    core = set(services.values()) & classes.keys()
    return Code(
        functions,
        services,
        methods,
        members,
        homes,
        library,
        held,
        classes,
        frozenset(protocols),
        frozenset(properties),
        frozenset[str](),
        _bearers(core, members, held, classes, protocols),
        entries,
        defined,
        catalogue,
        {},
    )


def _bearers(
    services: Iterable[str],
    members: Mapping[str, Mapping[str, str]],
    held: Mapping[str, Mapping[str, Held]],
    classes: Iterable[str],
    protocols: Iterable[str],
) -> frozenset[str]:
    """The classes whose objects are or hold a service: the classes the composition root builds,
    a protocol one of these declares a member of (it stands for a service), and every class read
    whose objects hold one of these, or a method bound to one, in a member (followed until no
    class joins). A class a service only holds a value of (a row, a form) is none."""
    found = set(services)
    interfaces = set(protocols)
    changed = True
    while changed:
        changed = False
        for owner in sorted(set(classes) - found):
            declared = members.get(owner, {}).values()
            stored = held.get(owner, {}).values()
            stands_for = owner in interfaces and any(
                owner in members.get(bearer, {}).values() for bearer in found
            )
            if (
                stands_for
                or any(name in found for name in declared)
                or any(_bears(found, value) for value in stored)
            ):
                found.add(owner)
                changed = True
    return frozenset(found)


def _read_each_class(
    library: Library,
    pending: list[str],
    where: dict[str, str],
    read: set[str],
    methods: dict[str, Function],
    members: dict[str, Mapping[str, str]],
    homes: dict[str, str],
    defined: dict[str, str],
    classes: dict[str, str],
    protocols: set[str],
    properties: set[str],
) -> None:
    """Read each class in ``pending`` and each service class one of them declares a member of."""
    while pending:
        class_name = pending.pop(0)
        module = where.get(class_name)
        if class_name in read or module is None:
            continue  # built from elsewhere (storage, repositories); reach() reports a call to it
        read.add(class_name)
        line = lineage(library, module, class_name)
        if line:
            classes[class_name] = line[0][0]
            if _is_protocol(line[0][1]):
                protocols.add(class_name)
        stored: dict[str, str] | None = None
        for home, node, siblings in line:
            # Every `__init__` up the line may store a service (`super().__init__(...)` runs the
            # next one), and so may a dataclass's fields; the nearest class to store an attribute
            # names it.
            inits = [
                item
                for item in node.body
                if isinstance(item, Function) and item.name == "__init__"
            ]
            declared = [pair for item in inits for pair in held_by(item).items()]
            fields = _fields(node)
            declared += [
                (field.name, name)
                for field in fields
                if (name := _annotated(field.annotation)) is not None
            ]
            if _is_protocol(node):
                # What an object that meets the protocol holds, as the protocol declares it.
                declared += [
                    (item.target.id, name)
                    for item in node.body
                    if isinstance(item, ast.AnnAssign)
                    and isinstance(item.target, ast.Name)
                    and (name := _annotated(item.annotation)) is not None
                ]
                stored = {} if stored is None else stored
            if fields or inits:
                stored = {} if stored is None else stored
            for attribute, held_class in declared:
                held_ref = library.class_of(home, held_class) if held_class in siblings else None
                if stored is not None and held_ref is not None and attribute not in stored:
                    stored[attribute] = held_ref[2]
                    where.setdefault(held_ref[2], held_ref[0])
                    pending.append(held_ref[2])
            owner = library.ident(home, node.name)
            for item in node.body:
                if not isinstance(item, Function):
                    continue
                key = f"{class_name}.{item.name}"
                if key in methods:
                    continue  # a nearer class defines it
                methods[key] = item
                homes[key] = home
                defined[key] = f"{owner}.{item.name}"
                if _decorated(item, PROPERTIES):
                    properties.add(key)
        if stored is not None:
            members[class_name] = stored


def _declarations(code: Code, owner: str) -> dict[str, tuple[str, ast.expr | None]]:
    """Each attribute an object of the class stores or a property of it returns, with the module
    and the annotation it is declared with, if any: the assignment's own, that of the parameter
    it stores, a field's, a property's return."""
    found: dict[str, tuple[str, ast.expr | None]] = {}

    def note(attribute: str, home: str, annotation: ast.expr | None) -> None:
        if attribute not in found or found[attribute][1] is None:
            found[attribute] = (home, annotation)

    seen: set[str] = set()
    for home, node, _ in lineage(code.library, code.classes[owner], owner):
        for field in _fields(node):
            note(field.name, home, field.annotation)
        for item in node.body:
            if not isinstance(item, Function) or (item.name in seen and item.name != "__init__"):
                continue
            seen.add(item.name)
            if _decorated(item, PROPERTIES):
                note(item.name, home, item.returns)
                continue
            parameters = {
                argument.arg: argument.annotation
                for argument in (*item.args.posonlyargs, *item.args.args, *item.args.kwonlyargs)
            }
            for attribute, value, annotation in code.library.self_stores(item):
                if annotation is None and isinstance(value, ast.Name):
                    annotation = parameters.get(value.id)
                note(attribute, home, annotation)
    return found


def _unnamed(code: Code, handovers: Iterable[str]) -> frozenset[str]:
    """Each attribute of a class read that may hold a service and holds what the guard cannot
    name, as "Class.attribute <- what is stored there", and each hand-over of the root. An
    attribute may hold a service when its annotation may stand for one, when it has none, and,
    whatever its annotation, when a service or a method bound to one went into what it holds."""
    found = set(handovers)
    for owner, module in code.classes.items():
        if owner in code.protocols:
            continue  # a protocol declares what an object that meets it holds; it stores nothing
        declarations = _declarations(code, owner)
        # An attribute only other objects store holds what they store, with no annotation.
        for attribute in code.held.get(owner, {}).keys() - declarations.keys():
            declarations[attribute] = (module, None)
        for attribute, (home, annotation) in declarations.items():
            value = code.held.get(owner, {}).get(attribute)
            if value is not None and (value.lost or value.wrapped):
                found.add(f"{owner}.{attribute} <- {_described(value)}")
                continue
            if annotation is not None and not _service_typed(code, home, annotation):
                continue
            declared = code.members.get(owner, {}).get(attribute)
            if declared in code.classes and declared not in code.protocols:
                continue  # an object of the class it names (pyright holds the annotations)
            if value is None or not value.named:
                found.add(f"{owner}.{attribute} <- {_described(value)}")
    return frozenset(found)
