"""Clocks for the tests that build a service: a moment named by the text it is stored as."""

from __future__ import annotations

from datetime import datetime

from app.core.dates import Clock, iso_utc


def moment(text: str) -> datetime:
    """The moment ``text`` names. ``text`` must be exactly how a service stores that moment, so
    a test that asserts a stored timestamp sees the text it handed in."""
    found = datetime.fromisoformat(text)
    if iso_utc(found) != text:
        raise ValueError(f"{text!r} is not a stored timestamp")
    return found


def clock_at(text: str) -> Clock:
    """A clock that always gives the moment ``text`` names."""
    found = moment(text)
    return lambda: found
