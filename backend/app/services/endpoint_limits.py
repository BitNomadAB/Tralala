"""How many calls go to one model server at a time (``TRALALA_AGENTS_ENDPOINT_CONCURRENCY``).

Most installations point every agent at one local model, and the generation runs, the discussion
runs, the mention jobs and the inline discussion rounds can all call it at once. A server with fewer
slots queues the calls, and each queued call spends its own timeout waiting. So every agent call
(``runtime.call_completion`` and ``runtime.call_a2a``) first takes a slot on its model server and
waits here, before its client opens, while the server's slots are taken: its timeout starts only
once it is admitted.

A model server is the scheme, host and port of the agent's base URL (``endpoint_key``): agents that
reach one server through different paths share its slots, and a hosted provider counts once for
every agent on it. The limit is read from the settings on every call; 0 admits every call.

The admission rule is ``EndpointSlots``, a pure count; ``EndpointLimiter`` holds it under a
condition, which the unit tests never have to wait on. It is process-local, as AGENTS.md rule 8
allows: one backend process serves a data directory.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from threading import Condition
from urllib.parse import urlsplit

DEFAULT_PORTS = {"http": 80, "https": 443}


def endpoint_key(base_url: str) -> str:
    """The model server ``base_url`` names: its scheme, host and port, in lower case."""
    text = base_url.strip()
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return text.rstrip("/").lower()
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if not host:
        return text.rstrip("/").lower()
    return f"{scheme}://{host}:{port or DEFAULT_PORTS.get(scheme, 0)}"


class EndpointSlots:
    """The calls in flight per model server, and whether one more is admitted."""

    def __init__(self) -> None:
        self._in_use: dict[str, int] = {}

    def admit(self, key: str, limit: int) -> bool:
        """Take a slot on ``key`` when fewer than ``limit`` are taken (any number for a limit of 0
        or less); whether it was taken."""
        taken = self._in_use.get(key, 0)
        if limit > 0 and taken >= limit:
            return False
        self._in_use[key] = taken + 1
        return True

    def release(self, key: str) -> None:
        """Give one slot on ``key`` back."""
        taken = self._in_use.get(key, 0) - 1
        if taken > 0:
            self._in_use[key] = taken
        else:
            self._in_use.pop(key, None)

    def in_use(self, key: str) -> int:
        return self._in_use.get(key, 0)


class EndpointLimiter:
    """``EndpointSlots`` shared by every thread that calls an agent: a call over the limit waits
    for a slot to be given back."""

    def __init__(self) -> None:
        self._slots = EndpointSlots()
        self._changed = Condition()

    @contextmanager
    def slot(self, base_url: str, limit: int) -> Generator[None]:
        """Hold a slot on ``base_url``'s model server for the duration of the block."""
        key = endpoint_key(base_url)
        with self._changed:
            while not self._slots.admit(key, limit):
                self._changed.wait()
        try:
            yield
        finally:
            with self._changed:
                self._slots.release(key)
                self._changed.notify_all()

    def in_use(self, base_url: str) -> int:
        """The calls in flight on ``base_url``'s model server."""
        with self._changed:
            return self._slots.in_use(endpoint_key(base_url))


LIMITER = EndpointLimiter()
"""The process's limiter, which every agent call goes through."""
