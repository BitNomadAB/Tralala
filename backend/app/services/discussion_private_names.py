"""Naming the participants of a private thread as a worker writes them: by name or by id.

A worker that opens a private thread (the worker tool ``open_private_thread``) names each
participant by its kind and a reference: a local agent by its agent id or its name, a key by the
actor id its calls carry or its name (the name the key was issued under, which its messages and a
thread's members show), a person by their actor id or their display name. Only enabled entries of
the kind count, as ``discussion_private_threads.resolve_member`` reads them.

A reference that is the id of an entry names that entry. Otherwise it is matched against the
names as a route's names are (``discussion_routes``): case and spacing aside. One match is the
participant; none is ``422 participant_unknown`` and more than one ``422 participant_ambiguous``.
Both refusals name the field, the kind and the reference as it was written, and nothing the
registry holds, so a refusal never lists another key's name or id.

The registry is read through its repository Protocols; the match is a pure function of the
entries, so a unit test decides it without a database.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from ..core.errors import ValidationFailure
from ..repositories.registry import RegistryRepositories
from .discussion_privacy import ParticipantKind
from .discussion_private_threads import PARTICIPANT_UNKNOWN, Member

PARTICIPANT_AMBIGUOUS: Final = "participant_ambiguous"
"""The refusal of a name that more than one enabled entry of its kind bears."""

ACTOR_TYPES: Final[dict[ParticipantKind, str]] = {"key": "agent", "person": "user"}
"""The registry's actor type of a key's actor and of a person."""


@dataclass(frozen=True, slots=True)
class Candidate:
    """An enabled entry a reference may name: its id and its name."""

    id: str
    name: str


def fold(text: str) -> str:
    """A name as it is matched: its words single-spaced, case folded."""
    return " ".join(text.split()).casefold()


def matching(reference: str, candidates: Sequence[Candidate]) -> list[Candidate]:
    """The entries ``reference`` names: the one whose id it is, else every one whose name it is,
    case and spacing aside."""
    by_id = [candidate for candidate in candidates if candidate.id == reference]
    if by_id:
        return by_id
    folded = fold(reference)
    if not folded:
        return []
    return [candidate for candidate in candidates if fold(candidate.name) == folded]


def candidates(registry: RegistryRepositories, kind: ParticipantKind) -> list[Candidate]:
    """Every enabled entry of the kind: the local agents, the keys' actors or the people."""
    rows: Iterable[tuple[str, str]]
    if kind == "agent":
        rows = (
            (row.id, row.name) for row in registry.agents.listing(contains=None, enabled=True)
        )
    else:
        rows = ((row.id, row.name) for row in registry.actors.enabled_of_type(ACTOR_TYPES[kind]))
    return [Candidate(id=entry_id, name=name) for entry_id, name in rows]


def _refusal(kind: ParticipantKind, reference: str, *, ambiguous: bool) -> ValidationFailure:
    details: dict[str, object] = {"field": "participants", "kind": kind, "name": reference}
    if ambiguous:
        return ValidationFailure(
            f"More than one enabled {kind} bears this name; name the participant by its id",
            code=PARTICIPANT_AMBIGUOUS,
            details=details,
        )
    return ValidationFailure(
        "A participant must be an enabled local agent, key or person, named by its name or its id",
        code=PARTICIPANT_UNKNOWN,
        details=details,
    )


def resolve_named(
    registry: RegistryRepositories, kind: ParticipantKind, reference: str
) -> Member:
    """The participant ``reference`` names among the enabled entries of ``kind``; ``422
    participant_unknown`` when it names none, ``422 participant_ambiguous`` when it names more
    than one."""
    found = matching(reference, candidates(registry, kind))
    if not found:
        raise _refusal(kind, reference, ambiguous=False)
    if len(found) > 1:
        raise _refusal(kind, reference, ambiguous=True)
    (entry,) = found
    return Member(kind=kind, participant_id=entry.id, name=entry.name)


__all__ = [
    "ACTOR_TYPES",
    "PARTICIPANT_AMBIGUOUS",
    "Candidate",
    "candidates",
    "fold",
    "matching",
    "resolve_named",
]
