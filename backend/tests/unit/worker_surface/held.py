"""What a value may be, as far as the guard can name it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

__all__ = [
    "LOST",
    "NOTHING",
    "UNKNOWN",
    "WRAPPED",
    "Held",
    "_bears",
    "_described",
    "_holds_any",
    "_merge",
    "_merge_held",
    "_stripped",
    "_union",
]


@dataclass(frozen=True, slots=True)
class Held:
    """What a value may be, as far as the guard can name it: an object of one of ``classes``, or
    one of ``methods`` ("Class.method") bound to an object of its class. ``named`` is False when it
    may also be something the guard cannot name."""

    classes: frozenset[str] = frozenset[str]()
    methods: frozenset[str] = frozenset[str]()
    named: bool = True
    # a service object went into it where the guard lost it (a call it cannot read, a
    # container, a closure): whatever it is, it may hand that service on
    lost: bool = False
    # where the part the guard cannot name comes from, as "module:expression"
    origins: frozenset[str] = frozenset[str]()
    # a method bound to a service went into it where the guard lost it (`partial(x.method)`): it
    # may run that method wherever it is called, which the walk reads where the method is named
    wrapped: bool = False

    def __or__(self, other: Held) -> Held:
        return Held(
            self.classes | other.classes,
            self.methods | other.methods,
            self.named and other.named,
            self.lost or other.lost,
            self.origins | other.origins,
            self.wrapped or other.wrapped,
        )

    def __bool__(self) -> bool:
        return bool(self.classes) or bool(self.methods)


NOTHING = Held()  # a value that holds no service
UNKNOWN = Held(named=False)  # a value the guard cannot name
LOST = Held(named=False, lost=True)  # a value a service object went into, lost to the guard
WRAPPED = Held(named=False, wrapped=True)  # a value a bound service method went into


def _union(values: Iterable[Held]) -> Held:
    found = NOTHING
    for value in values:
        found |= value
    return found


def _bears(bearers: Iterable[str], value: Held) -> bool:
    """The value is an object of a class in ``bearers`` or a method bound to one."""
    names = set(bearers)
    return bool(value.classes & names) or any(
        key.split(".", 1)[0] in names for key in value.methods
    )


def _stripped(value: Held) -> Held:
    return Held(value.classes, value.methods, value.named, value.lost, wrapped=value.wrapped)


def _holds_any(value: Held) -> bool:
    return bool(value) or value.lost or value.wrapped


def _merge(into: dict[str, Held], more: Mapping[str, Held]) -> None:
    for name, value in more.items():
        into[name] = into[name] | value if name in into else value


def _merge_held(into: dict[str, dict[str, Held]], more: Mapping[str, Mapping[str, Held]]) -> None:
    for owner, values in more.items():
        _merge(into.setdefault(owner, {}), values)


def _described(value: Held | None) -> str:
    """What a value holds, for a key: where the part the guard cannot name comes from, else
    the classes and methods it names."""
    if value is None:
        return "nothing stored"
    return ", ".join(sorted(value.origins) or sorted(value.classes | value.methods)) or "nothing"
