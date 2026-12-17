"""One agent call's time: the agent's timeout as a total, counted from the call's start.

httpx holds each wait of a request to its timeout separately: connecting, the TLS handshake,
every piece of a request the socket takes, and every read of the answer's headers and of its
body. A model server or a proxy that keeps sending a little (a header byte, a ``102 Processing``,
a piece of the answer), or that takes a request a little at a time, starts the wait over each
time, so one call could last far longer than the agent's ``timeout_seconds``, and the ceilings
built on it (a discussion round, a generation's budget) grew with it.

A ``Deadline`` is taken when the call's client opens, after the call was admitted to its model
server, and ``connections.endpoint_client`` then connects through ``DeadlineTransport``. That is
httpx's own transport with one thing changed: the wire under it is a ``DeadlineBackend``, which
gives every wait on a socket (a connect, a handshake, a read, each send) at most what is left of
the call's time, and none once the time is out. So the waits of a call end when its time does,
however many requests the call sends, however many addresses it tries and however many pieces
the answer comes in. A wait that the deadline ended is a timeout like any other, and the gateway
reports it as the agent's timeout (``runtime.timeout_error``).

Everything between the start and the end counts against the time, the name lookups included, but
only a wait on a socket can be cut short. A name lookup (one for every request of the call) is
the operating system's and runs to its own end, also when the time is already out; the wait that
follows it then never starts.

The backend gets the address the pinned transport already checked and never chooses one, so the
address rule, the pinning and the handling of redirects are what they were.
"""

from __future__ import annotations

import ssl
import time
from collections.abc import Callable, Iterable
from typing import Protocol, runtime_checkable

import httpcore
import httpx

OUT_OF_TIME = "the agent call's time is out"
"""The message of a timeout the deadline raised; the gateway reports the agent's setting."""


class Deadline:
    """What is left of ``seconds``, counted on ``monotonic`` from when this was made."""

    def __init__(self, seconds: float, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self._ends = monotonic() + seconds

    def wait(self, timeout: float | None, out_of_time: type[httpcore.TimeoutException]) -> float:
        """How long one wait may last: ``timeout``, or what is left when that is less.

        Raises ``out_of_time`` instead when nothing is left, so the wait never starts.
        """
        left = self._ends - self._monotonic()
        if left <= 0:
            raise out_of_time(OUT_OF_TIME)
        return left if timeout is None else min(timeout, left)


@runtime_checkable
class Sending(Protocol):
    """The part of a socket a write needs: a wait to set, and a send that takes what fits."""

    def settimeout(self, value: float | None, /) -> None: ...

    def send(self, data: bytes, /) -> int: ...


class DeadlineStream(httpcore.NetworkStream):
    """A connection whose every read, send and handshake is held to the call's deadline."""

    def __init__(self, stream: httpcore.NetworkStream, deadline: Deadline) -> None:
        self._stream = stream
        self._deadline = deadline

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._stream.read(max_bytes, self._deadline.wait(timeout, httpcore.ReadTimeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        """Send ``buffer``, each piece the socket takes with a wait of its own from the deadline.

        The stream's own ``write`` gives every such piece the wait it was called with, so a server
        that takes a request a little at a time would be given that wait over and over. The
        socket is therefore written to here, with the errors the stream's ``write`` raises. A
        stream that shows no socket is written to as a whole, as one wait.

        The socket a stream shows has to be the layer that stream writes through. It is for
        httpcore's plain and TLS streams, the only ones a pool without a proxy makes; a TLS
        stream inside a proxy's TLS tunnel shows the outer socket and must never be held here.
        """
        sock = self._stream.get_extra_info("socket")
        if not isinstance(sock, Sending):
            self._stream.write(buffer, self._deadline.wait(timeout, httpcore.WriteTimeout))
            return
        try:
            while buffer:
                sock.settimeout(self._deadline.wait(timeout, httpcore.WriteTimeout))
                buffer = buffer[sock.send(buffer) :]
        except TimeoutError as exc:
            raise httpcore.WriteTimeout(str(exc)) from exc
        except OSError as exc:
            raise httpcore.WriteError(str(exc)) from exc

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        try:
            limit = self._deadline.wait(timeout, httpcore.ConnectTimeout)
        except httpcore.ConnectTimeout:
            # A handshake that fails closes its socket; so does one that never started.
            self._stream.close()
            raise
        return DeadlineStream(
            self._stream.start_tls(ssl_context, server_hostname, limit), self._deadline
        )

    def get_extra_info(self, info: str) -> object:
        return self._stream.get_extra_info(info)


class DeadlineBackend(httpcore.NetworkBackend):
    """``network``, with every connect and every wait on a connection held to ``deadline``."""

    def __init__(self, deadline: Deadline, network: httpcore.NetworkBackend) -> None:
        self._deadline = deadline
        self._network = network

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        stream = self._network.connect_tcp(
            host,
            port,
            timeout=self._deadline.wait(timeout, httpcore.ConnectTimeout),
            local_address=local_address,
            socket_options=socket_options,
        )
        return DeadlineStream(stream, self._deadline)


class DeadlineTransport(httpx.HTTPTransport):
    """httpx's transport for one agent call, connecting through a ``DeadlineBackend``.

    ``httpx.HTTPTransport`` takes no network backend, so this builds the connection pool as that
    class does by default (the default TLS settings, HTTP/1.1, no proxy, no retries) with the
    backend in place, and leaves everything else to it: how a request is handed to the pool and
    how the pool's errors become httpx's. The pool keeps its own limits and never expires a
    kept connection, where httpx sets larger limits and five seconds; neither matters to a
    client that lives for one call. ``network`` is the wire itself, which only a test replaces.

    It is only ever the transport under ``connections.PinnedTransport``, which hands it a checked
    address: used on its own it would connect wherever a URL says.
    """

    def __init__(self, deadline: Deadline, network: httpcore.NetworkBackend | None = None) -> None:
        # Not ``super().__init__()``: it would build a second pool and load the CA bundle twice.
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(),
            network_backend=DeadlineBackend(deadline, network or httpcore.SyncBackend()),
        )
