"""The values the reader builds and hands from one step to the next."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from tests.unit.worker_surface.held import Held, _bears
from tests.unit.worker_surface.library import Library
from tests.unit.worker_surface.syntax import Function

__all__ = [
    "UNCLEAR",
    "Arguments",
    "Body",
    "Bound",
    "Calls",
    "Code",
    "Reach",
    "Scope",
    "Walked",
    "_function_of",
    "_holds_service",
    "_is_service_object",
    "_method_body",
]


@dataclass(frozen=True, slots=True)
class Code:
    """The syntax the guard reads: the catalogue module, the composition root and the services."""

    functions: Mapping[str, Function]  # module-level functions of the catalogue module's files
    services: Mapping[str, str]  # `Services` attribute -> the class it is built from
    # "Class.method" of every class the composition root builds, of every service class one of
    # them holds (followed transitively through `members` and `held`), and of every class of a
    # service module that is built with a service
    methods: Mapping[str, Function]
    # class -> `self` attribute -> the service class its annotation (or the call that builds it)
    # names, as `__init__` or a dataclass field declares it
    members: Mapping[str, Mapping[str, str]]
    # "Class.method" -> the service module its body is in: the class's own, or a base class's
    homes: Mapping[str, str]
    library: Library  # the service modules, for the functions a method hands its `self` to
    # class -> attribute -> what the objects the composition root and the service modules build
    # store there (the arguments of each call that builds one, what `bind(...)` is handed, the
    # value a property returns); `ROOT_CLASS` holds the composition root's own attributes
    held: Mapping[str, Mapping[str, Held]]
    classes: Mapping[str, str]  # every class read -> the module that defines it
    protocols: frozenset[str]  # the classes read that are a `Protocol`
    properties: frozenset[str]  # "Class.method" of a property
    # "Class.attribute" of a member or property that may hold a service the guard cannot name,
    # and "Services:<target>" of a service the composition root hands to something it cannot read
    unnamed: frozenset[str]
    # the services (the classes the composition root builds and the service classes they declare
    # members of, followed) and every class read whose objects hold one in a member (`_bearers`)
    bearers: frozenset[str]
    # "module:function" -> the arguments of each call the service modules make of a module-level
    # function; None when the function is also taken as a value, so its annotations stand
    entries: Mapping[str, Sequence[Arguments] | None]
    # "Class.method" -> "Class.method" of the class whose body defines it (a base's, inherited)
    defined: Mapping[str, str]
    catalogue: tuple[str, ...]  # the catalogue's modules, the entry module first
    # what a call returns, by the callee and what the call hands it, for this build's `held`
    returns: dict[tuple[str, int, tuple[Held, ...], tuple[tuple[str, Held], ...], bool], Held]


@dataclass(frozen=True, slots=True)
class Reach:
    """What one handler does, read from its body and from the bodies it hands the actor to."""

    opening: frozenset[str]  # scopes checked by the opening `actor.require` statements
    checked: frozenset[str]  # every scope an `actor.require` in those bodies names
    methods: frozenset[str]  # every service method reached, as "Class.method"
    problems: tuple[str, ...]
    beside: tuple[Body, ...] = ()  # the functions beside a class the walk read for a service
    unread: tuple[str, ...] = ()  # where a service is handed to a call the guard cannot read
    dynamic: tuple[str, ...] = ()  # where a service is reached by a name computed at run time
    handed_off: tuple[str, ...] = ()  # where a held service goes to a call the guard cannot read
    decorated: tuple[str, ...] = ()  # a body read whose decorator the guard does not model


@dataclass(frozen=True, slots=True)
class Scope:
    """Where an expression is read: the service module, and what its names hold. A name the
    scope does not hold is the module's (``Library.top_value``)."""

    module: str
    names: Mapping[str, Held]
    # the functions whose returned value the reading is inside, so a recursion stops
    stack: frozenset[str] = frozenset[str]()
    method: str = ""  # "Class.method" of the method the walk reads, for `super()`


def _holds_service(code: Code, value: Held) -> bool:
    """The value is, or may run, a service: an object of a class that bears one, a method bound
    to one (a property's getter is not a value), or something a service went into where the
    guard lost it."""
    return value.lost or _bears(code.bearers, Held(value.classes, value.methods - code.properties))


def _is_service_object(code: Code, value: Held) -> bool:
    """The value is an object of a class that bears a service, or something a service went into
    where the guard lost it. A bound method is not one: the walk reads it wherever it is named."""
    return value.lost or bool(value.classes & code.bearers)


@dataclass(frozen=True, slots=True)
class Arguments:
    """What a call hands over: its positional values in order, its keywords, and whether it
    unpacks something (``*parts``, ``**options``) the guard cannot bind to a parameter."""

    positional: tuple[Held, ...]
    keywords: Mapping[str, Held]
    unpacked: bool

    def bear(self, code: Code) -> bool:
        """Some argument is, or may run, a service (``_holds_service``)."""
        values = (*self.positional, *self.keywords.values())
        return any(_holds_service(code, value) for value in values)


UNCLEAR = Arguments((), {}, True)  # a call the guard cannot tell the arguments of


@dataclass(frozen=True, slots=True)
class Bound:
    """What ``bind_members`` read from the calls that build objects and hand them values."""

    held: Mapping[str, Mapping[str, Held]]  # class -> attribute -> what is stored there
    carriers: Mapping[str, str]  # a class built with a service -> the module that defines it
    handovers: frozenset[str]  # "Services:<target>" of a service the root hands to the unread
    entries: Mapping[str, Sequence[Arguments] | None]  # as `Code.entries`


@dataclass(frozen=True, slots=True)
class Calls:
    """The calls of the service modules that build an object or hand a method values to store."""

    built: Mapping[str, Sequence[Arguments]]  # class -> the arguments of each call that builds one
    called: Mapping[str, Sequence[Arguments]]  # "Class.method" that stores a parameter -> calls
    unclear: frozenset[str]  # a storing method's name called on what the guard cannot name
    carriers: Mapping[str, str]
    handovers: frozenset[str]
    entries: Mapping[str, Sequence[Arguments] | None]
    stores: Mapping[str, Mapping[str, Held]]  # class -> attribute -> what others store there


@dataclass(frozen=True, slots=True)
class Body:
    """A body the walk reads for a service: a method, or a module-level function, in which one
    name stands for an object of a service class."""

    owner: str  # the service class whose object the body holds
    host: str  # the name it holds it under: "self", or the parameter that received it
    module: str  # the service module the body is in
    name: str  # "Class.method" of a method, the function's own name otherwise
    is_method: bool


@dataclass(frozen=True, slots=True)
class Walked:
    """What a walk from some service methods arrived at."""

    methods: frozenset[str]  # every service method read, as "Class.method"
    beside: tuple[Body, ...]  # every function beside a class read for a service
    # "<body>:<line>" of a service handed to a call the guard cannot read, or of a `super()` call
    unread: tuple[str, ...]
    # "<body>:<line>" of a reach into a service by a name computed at run time (`getattr`)
    dynamic: tuple[str, ...] = ()
    # "<body>: <callee>(<argument>)" of a held service object, or a thing a service went into,
    # handed to a call the guard cannot read; "<body>: <callee>(...)" of a call of a thing a
    # service object went into
    handed_off: tuple[str, ...] = ()
    # "<body> (@<decorator>)" of a body read whose decorator the guard does not model
    decorated: tuple[str, ...] = ()


def _method_body(code: Code, key: str, host: str = "self") -> Body:
    return Body(key.split(".", 1)[0], host, code.homes.get(key, ""), key, True)


def _function_of(code: Code, body: Body) -> Function | None:
    if body.is_method:
        return code.methods.get(body.name)
    names = code.library.names(body.module)
    return None if names is None else names.functions.get(body.name)
