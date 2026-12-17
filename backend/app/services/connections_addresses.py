"""The address rule for agent endpoints: resolving a host name and judging every address it resolves
to by one function (``address_refusal``)."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Sequence
from typing import Literal

# Every address a host name resolves to, in preference order; raises ``OSError`` when it does not.
type Resolver = Callable[[str], Sequence[str]]
type Refusal = Literal["forbidden", "private"]
type Address = ipaddress.IPv4Address | ipaddress.IPv6Address

# Cloud metadata services by name; METADATA_ADDRESSES catches every spelling of their addresses.
BLOCKED_HOSTNAMES = frozenset({"metadata.google.internal", "metadata.goog", "instance-data"})
METADATA_ADDRESSES = frozenset(
    {ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("fd00:ec2::254")}
)


def resolve_host(host: str) -> list[str]:
    """The system resolver's addresses for ``host``, in its order and without repeats."""
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def literal_address(host: str) -> Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def address_refusal(value: str, *, allow_private: bool) -> Refusal | None:
    """Why a connection to the address ``value`` is refused, or ``None`` when it may be made.

    ``forbidden`` is never reachable: cloud metadata, link-local, multicast, unspecified and
    reserved addresses, and text that is not an address. ``private`` is reachable only when private
    endpoints are allowed: loopback (``127.0.0.0/8`` and ``::1`` alike), the private ranges and
    every other address that is not globally routable. An IPv4-mapped IPv6 address is judged as the
    IPv4 address it carries.
    """
    address = literal_address(value)
    if address is None:
        return "forbidden"
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_loopback:
        # Ahead of the reserved check: Python files ``::1`` under the reserved ``::/8``.
        return None if allow_private else "private"
    if (
        address in METADATA_ADDRESSES
        or address.is_link_local
        or address.is_multicast
        or address.is_unspecified
        or address.is_reserved
    ):
        return "forbidden"
    if address.is_global or allow_private:
        return None
    return "private"
