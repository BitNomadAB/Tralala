"""Timestamp parsing shared by request schemas and filters.

Due dates are stored as ISO 8601 UTC strings. Accepting free text silently breaks overdue
queries and due-date ordering, so invalid values are rejected at the boundary.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from .errors import ValidationFailure

type Clock = Callable[[], datetime]
"""What every service is handed as its clock: a function that gives the current moment, aware.
Where the moment is stored, ``iso_utc`` turns it into text."""


def utc_moment() -> datetime:
    """The current moment, aware, in UTC: the services' default clock."""
    return datetime.now(UTC)


def utcnow() -> str:
    """ISO 8601 UTC timestamp with second precision, e.g. 2026-10-30T12:00:00Z."""
    return iso_utc(utc_moment())


def iso_utc(moment: datetime) -> str:
    """An aware moment as ``utcnow`` writes it: UTC, whole seconds (truncated), a ``Z`` suffix;
    the one way a clock's moment becomes stored text."""
    return moment.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def is_date(text: str) -> bool:
    """Whether ``text`` is a date alone (``2026-12-03``): its day's first moment."""
    return len(text) == 10 and text[4] == "-"


def parse_moment(value: str | None) -> datetime | None:
    """An ISO 8601 date or timestamp as an aware UTC moment, at the precision given; None when
    empty. A date alone is its day's first moment and a moment without an offset is UTC. Raise
    ValueError for anything else."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    candidate = f"{text}T00:00:00+00:00" if is_date(text) else text
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError("must be an ISO 8601 date or timestamp") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def normalize_timestamp(value: str | None) -> str | None:
    """Return a normalized UTC timestamp, or raise ValueError for invalid input."""
    moment = parse_moment(value)
    return None if moment is None else iso_utc(moment)


def parse_moment_filter(name: str, value: str | None) -> datetime | None:
    """A filter's moment as :func:`parse_moment` reads it; anything else is a structured 422 that
    names the parameter."""
    try:
        return parse_moment(value)
    except ValueError as exc:
        raise ValidationFailure(
            f"{name} must be an ISO 8601 date or timestamp",
            details={name: value},
        ) from exc


def parse_due_filter(value: str | None) -> str | None:
    """Filter variant that reports a structured 422 instead of a validation error."""
    moment = parse_moment_filter("due_before", value)
    return None if moment is None else iso_utc(moment)
