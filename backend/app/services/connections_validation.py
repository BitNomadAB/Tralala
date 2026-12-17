"""Checking an endpoint when it is saved: its form (scheme, credentials, host) and every address its
host resolves to."""

from __future__ import annotations

from collections.abc import Sequence
from urllib.parse import urlsplit

from ..core.errors import ValidationFailure
from .connections_addresses import (
    BLOCKED_HOSTNAMES,
    Refusal,
    Resolver,
    address_refusal,
    literal_address,
    resolve_host,
)

ALLOWED_SCHEMES = frozenset({"http", "https"})


def _refused(refusal: Refusal, host: str, *, literal: bool) -> ValidationFailure:
    if refusal == "private":
        return ValidationFailure("Private network endpoints are disabled", details={"host": host})
    what = "address" if literal else "host"
    return ValidationFailure(f"Endpoint {what} is not allowed", details={"host": host})


def validate_endpoint(url: str, *, allow_private: bool, resolve: Resolver = resolve_host) -> str:
    """The endpoint URL without its trailing slash, or a ``ValidationFailure`` naming the host.

    A host name is resolved and every address it resolves to is held to ``address_refusal``. A name
    that does not resolve yet is accepted: the endpoint may be saved before its server is up, and
    ``PinnedTransport`` checks the connection itself when it is made.
    """
    candidate = (url or "").strip()
    if not candidate:
        raise ValidationFailure("Endpoint URL is required")
    parts = urlsplit(candidate)
    if parts.scheme not in ALLOWED_SCHEMES:
        raise ValidationFailure(
            "Endpoint must use http or https",
            details={"allowed": sorted(ALLOWED_SCHEMES)},
        )
    if parts.username or parts.password:
        raise ValidationFailure("Endpoint must not embed credentials")
    hostname = (parts.hostname or "").lower()
    if not hostname:
        raise ValidationFailure("Endpoint must include a host")
    if hostname.rstrip(".") in BLOCKED_HOSTNAMES:
        raise ValidationFailure("Endpoint host is not allowed", details={"host": hostname})
    if literal_address(hostname) is not None:
        refusal = address_refusal(hostname, allow_private=allow_private)
        if refusal is not None:
            raise _refused(refusal, hostname, literal=True)
        return candidate.rstrip("/")
    try:
        addresses: Sequence[str] = resolve(hostname)
    except OSError:
        addresses = ()
    refusals = {address_refusal(address, allow_private=allow_private) for address in addresses}
    if "forbidden" in refusals:
        raise _refused("forbidden", hostname, literal=False)
    if "private" in refusals:
        raise _refused("private", hostname, literal=False)
    return candidate.rstrip("/")
