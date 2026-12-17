"""The transport under the endpoint client: it resolves a host once, checks every address and sends
the request to a checked address only."""

from __future__ import annotations

import logging
from collections.abc import Callable

import httpx

from .connections_addresses import (
    BLOCKED_HOSTNAMES,
    Resolver,
    address_refusal,
    literal_address,
    resolve_host,
)

logger = logging.getLogger("tralala.connections")


class ForbiddenAddressError(httpx.ConnectError):
    """A connection was about to be made to an address the endpoint rule refuses."""


class PinnedTransport(httpx.BaseTransport):
    """Resolve once, check every address, then send the request to a checked address only.

    A check made when the endpoint was saved, or a moment before connecting, leaves a window in
    which DNS can answer differently (DNS rebinding). Here the request's own host is resolved, every
    address is held to ``address_refusal`` (one refused address refuses the request) and the
    request is sent to a checked address itself, so the socket cannot reach anything else. The Host
    header keeps the name, and for https the ``sni_hostname`` request extension makes TLS send and
    verify the name, exactly as if the name had been connected to. Each host name gets its own
    connection pool, so a TLS connection opened for one name is never reused for another name that
    shares its address. Checked addresses are tried in resolver order, as
    ``socket.create_connection`` does. The check reads the host httpx itself connects to, so a URL
    that two parsers read differently cannot slip past it.
    """

    def __init__(
        self,
        *,
        allow_private: bool,
        resolve: Resolver = resolve_host,
        connect: Callable[[], httpx.BaseTransport] = httpx.HTTPTransport,
    ) -> None:
        self._allow_private = allow_private
        self._resolve = resolve
        self._connect = connect
        self._pools: dict[str, httpx.BaseTransport] = {}

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.raw_host.decode("ascii").lower()
        *fallbacks, last = self._checked_addresses(host, request)
        pool = self._pools.get(host)
        if pool is None:
            pool = self._pools[host] = self._connect()
        for address in fallbacks:
            try:
                return pool.handle_request(_pinned(request, host, address))
            except (httpx.ConnectError, httpx.ConnectTimeout):
                continue
        return pool.handle_request(_pinned(request, host, last))

    def close(self) -> None:
        for pool in self._pools.values():
            pool.close()
        self._pools.clear()

    def _checked_addresses(self, host: str, request: httpx.Request) -> list[str]:
        if host.rstrip(".") in BLOCKED_HOSTNAMES:
            raise _forbidden(host, [], request)
        if literal_address(host) is not None:
            addresses = [host]
        else:
            try:
                addresses = list(dict.fromkeys(self._resolve(host)))
            except OSError as exc:
                raise httpx.ConnectError(f"{host} does not resolve", request=request) from exc
            if not addresses:
                raise httpx.ConnectError(f"{host} does not resolve", request=request)
        refused = [
            address
            for address in addresses
            if address_refusal(address, allow_private=self._allow_private) is not None
        ]
        if refused:
            raise _forbidden(host, refused, request)
        return addresses


def _forbidden(host: str, addresses: list[str], request: httpx.Request) -> ForbiddenAddressError:
    # A saved endpoint passed the same rule, so this is usually a name that changed its answer.
    logger.warning("endpoint_address_refused", extra={"host": host, "addresses": addresses})
    return ForbiddenAddressError(f"{host} is not an allowed endpoint address", request=request)


def _pinned(request: httpx.Request, host: str, address: str) -> httpx.Request:
    """``request`` sent to ``address``, still naming ``host`` in Host and, for https, in TLS."""
    extensions = dict(request.extensions)
    if request.url.scheme == "https" and literal_address(host) is None:
        extensions["sni_hostname"] = host
    return httpx.Request(
        request.method,
        request.url.copy_with(host=address),
        headers=request.headers,
        stream=request.stream,
        extensions=extensions,
    )
