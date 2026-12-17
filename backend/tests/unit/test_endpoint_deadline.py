"""One agent call's time is a total: the agent's timeout, counted from the call's start.

The gateway's real client, the pinned transport, httpx's transport and its connection pool all
run here; only the wire under them is a stand-in (``Wire``), which hands out the bytes a model
server sends and moves the clock the call reads by what each of them took. Nothing is looked up,
no socket is opened and no test waits, sleeps or starts a thread: the same script always gives the
same result.
"""

# The pure part of a request path is often a private member; these tests read it on purpose
# (AGENTS.md, Verification contract), so private access is allowed in this file.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import inspect
import json
import re
import ssl
import time
from collections import deque
from collections.abc import Callable, Iterable

import httpcore
import httpx
import pytest

from app.core.config import Settings
from app.db.generated.registry import AgentsRow
from app.services import connections, runtime
from app.services.endpoint_deadline import (
    Deadline,
    DeadlineBackend,
    DeadlineStream,
    DeadlineTransport,
)
from tests.unit.fakes.registry import agent_row as registry_agent_row

TIMED_OUT: runtime.Completion = {
    "ok": False,
    "error": "No answer within 10 s (the agent's timeout setting)",
    "text": "",
    "tool_calls": [],
}

COMPLETION = json.dumps({"choices": [{"message": {"content": "AGREE"}}]}).encode()
TASK = json.dumps(
    {"jsonrpc": "2.0", "id": "1", "result": {"artifacts": [{"parts": [{"text": "AGREE"}]}]}}
).encode()
REFUSES_THE_FORMAT = json.dumps(
    {"error": {"message": "'response_format' is not supported", "param": "response_format"}}
).encode()
SCHEMA: runtime.ResponseSchema = {"name": "answer", "schema": {"type": "object"}}


def _answer(body: bytes, status: str = "200 OK") -> bytes:
    head = f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}"
    return head.encode("ascii") + b"\r\n\r\n" + body


def _pieces(data: bytes, count: int) -> list[bytes]:
    size = -(-len(data) // count)
    return [data[start : start + size] for start in range(0, len(data), size)]


class Clock:
    """The time a call reads: it moves only when the wire says something took time."""

    def __init__(self) -> None:
        self.now = 5000.0

    def __call__(self) -> float:
        return self.now


class Wire(httpcore.NetworkBackend):
    """A model server at the other end of a wire nobody opens.

    ``sends`` scripts what arrives and how long after the read that waits for it began. A wait the
    caller limited to less than that passes the limited time and times out, as a socket does.
    """

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.addresses = ["192.168.1.20"]
        self.lookup_seconds = 0.0
        self.connect_seconds: dict[str, float] = {}
        self.refusing: set[str] = set()
        self.handshake_seconds = 0.0
        self.send_seconds = 0.0
        self.takes: int | None = None
        self.arriving: deque[tuple[float, bytes]] = deque()
        self.waits: list[tuple[str, float | None]] = []
        self.connected: list[tuple[str, int]] = []
        self.secured: list[tuple[str | None, ssl.SSLContext]] = []
        self.written: list[bytes] = []
        self.closed = 0

    def sends(self, seconds: float, *pieces: bytes) -> None:
        self.arriving.extend((seconds, piece) for piece in pieces)

    def given(self, step: str) -> list[float | None]:
        """The time every wait of one kind (connect, handshake, read, write) was given."""
        return [timeout for kind, timeout in self.waits if kind == step]

    def sent(self) -> list[bytes]:
        """The method of every request whose first line was written."""
        return re.findall(rb"(GET|POST) \S+ HTTP/1\.1\r\n", b"".join(self.written))

    def lookup(self, _host: str) -> list[str]:
        """The name lookup, which nothing limits: it takes the time it takes."""
        self.clock.now += self.lookup_seconds
        return self.addresses

    def spend(self, step: str, seconds: float, timeout: float | None) -> bool:
        """Pass the time one wait takes, or the time it was limited to; say if that was enough."""
        self.waits.append((step, timeout))
        in_time = timeout is None or seconds <= timeout
        self.clock.now += seconds if timeout is None else min(seconds, timeout)
        return in_time

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        # The pool asks for nothing special about the socket: no bound address, no options.
        assert local_address is None
        assert socket_options is None
        if not self.spend("connect", self.connect_seconds.get(host, 0), timeout):
            raise httpcore.ConnectTimeout("connect")
        if host in self.refusing:
            raise httpcore.ConnectError("refused")
        self.connected.append((host, port))
        return WireStream(self)


class WireSocket:
    """The socket of a stand-in connection: a send takes ``Wire.takes`` bytes and no more."""

    def __init__(self, wire: Wire) -> None:
        self.wire = wire
        self.timeout: float | None = None

    def settimeout(self, value: float | None, /) -> None:
        self.timeout = value

    def send(self, data: bytes, /) -> int:
        if not self.wire.spend("write", self.wire.send_seconds, self.timeout):
            raise TimeoutError("timed out")
        taken = data[: self.wire.takes]
        self.wire.written.append(taken)
        return len(taken)


class WireStream(httpcore.NetworkStream):
    """A stand-in connection. It has no ``write`` of its own: a request reaches its socket."""

    def __init__(self, wire: Wire) -> None:
        self.wire = wire
        self.socket = WireSocket(wire)

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if not self.wire.arriving:
            return b""
        seconds, piece = self.wire.arriving[0]
        assert len(piece) <= max_bytes
        if not self.wire.spend("read", seconds, timeout):
            raise httpcore.ReadTimeout("read")
        self.wire.arriving.popleft()
        return piece

    def close(self) -> None:
        self.wire.closed += 1

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        if not self.wire.spend("handshake", self.wire.handshake_seconds, timeout):
            raise httpcore.ConnectTimeout("handshake")
        self.wire.secured.append((server_hostname, ssl_context))
        return self

    def get_extra_info(self, info: str) -> object:
        return self.socket if info == "socket" else None


@pytest.fixture()
def clock() -> Clock:
    return Clock()


@pytest.fixture()
def wire(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> Wire:
    """The gateway's own client, with the stand-in wire under the deadline it was given."""
    stand_in = Wire(clock)
    real_client = connections.endpoint_client

    def client(*, timeout: float, allow_private: bool, deadline: Deadline) -> httpx.Client:
        return real_client(
            timeout=timeout,
            allow_private=allow_private,
            deadline=deadline,
            resolve=stand_in.lookup,
            network=stand_in,
        )

    monkeypatch.setattr(connections, "endpoint_client", client)
    return stand_in


def _agent(
    connection_type: str = "openai_compatible",
    *,
    base_url: str = "http://llm.example.com/v1/",
    model: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    timeout_seconds: int = 10,
    api_key_ciphertext: str | None = None,
    supports_json_schema: int = 0,
    supports_tools: int = 0,
) -> AgentsRow:
    return registry_agent_row(
        "agent-1",
        name="Planner",
        connection_type=connection_type,
        base_url=base_url,
        model=model,
        timeout_seconds=timeout_seconds,
        api_key_ciphertext=api_key_ciphertext,
        supports_json_schema=bool(supports_json_schema),
        supports_tools=bool(supports_tools),
    ).__replace__(temperature=temperature, max_output_tokens=max_output_tokens)


def _ask(settings: Settings, agent: AgentsRow, clock: Clock) -> runtime.Completion:
    return runtime.call_completion(
        settings, agent, system_prompt="s", messages=[], response_schema=SCHEMA, monotonic=clock
    )


# --- What used to stretch a call ------------------------------------------------------------------


def test_an_answer_sent_in_small_pieces_is_cut_when_the_agents_time_is_out(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    """Each piece comes well within the timeout, so no single wait runs out; together they would
    take four times the agent's ten seconds. The call ends at ten, in the middle of a wait."""
    head, body = _answer(COMPLETION).split(b"\r\n\r\n")
    wire.sends(0, head + b"\r\n\r\n")
    wire.sends(4, *_pieces(body, 10))
    started = clock.now
    assert _ask(settings, _agent(), clock) == TIMED_OUT
    assert clock.now - started == 10
    assert wire.given("read") == [10, 10, 6, 2]
    assert wire.closed == 1


def test_an_a2a_answer_sent_in_small_pieces_is_cut_the_same_way(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    wire.sends(1, _answer(b"{}", "404 Not Found"))
    wire.sends(4, *_pieces(_answer(TASK), 10))
    started = clock.now
    assert _ask(settings, _agent("a2a"), clock) == TIMED_OUT
    assert clock.now - started == 10
    assert wire.sent() == [b"GET", b"POST"]


def test_headers_sent_a_few_bytes_at_a_time_are_cut(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    """httpx reads an answer's status line and headers as one step with a wait for every read of
    it, which no hook on a request or an answer can see into; the wire can."""
    wire.sends(4, *_pieces(_answer(COMPLETION), 40))
    started = clock.now
    assert _ask(settings, _agent(), clock) == TIMED_OUT
    assert clock.now - started == 10


def test_a_server_that_keeps_saying_it_is_working_is_cut(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    wire.sends(4, *[b"HTTP/1.1 102 Processing\r\n\r\n"] * 10)
    wire.sends(4, _answer(COMPLETION))
    started = clock.now
    assert _ask(settings, _agent(), clock) == TIMED_OUT
    assert clock.now - started == 10


def test_connecting_and_the_handshake_share_the_time(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    wire.connect_seconds["192.168.1.20"] = 6
    wire.handshake_seconds = 6
    wire.sends(0, _answer(COMPLETION))
    started = clock.now
    agent = _agent(base_url="https://llm.example.com/v1/")
    assert _ask(settings, agent, clock) == TIMED_OUT
    assert clock.now - started == 10
    assert (wire.given("connect"), wire.given("handshake")) == ([10], [4])
    assert wire.sent() == []


def test_a_second_address_gets_what_the_first_left(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    """A name with two checked addresses: the first never answers and uses the call's time up, so
    the second is not connected to for another ten seconds, or at all."""
    wire.addresses = ["192.168.1.20", "192.168.1.21"]
    wire.connect_seconds["192.168.1.20"] = 300
    wire.sends(0, _answer(COMPLETION))
    started = clock.now
    assert _ask(settings, _agent(), clock) == TIMED_OUT
    assert clock.now - started == 10
    assert wire.given("connect") == [10]
    assert wire.connected == []


def test_a_first_address_that_refuses_leaves_the_rest_of_the_time_to_the_second(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    wire.addresses = ["192.168.1.20", "192.168.1.21"]
    wire.connect_seconds["192.168.1.20"] = 3
    wire.refusing.add("192.168.1.20")
    wire.sends(0, _answer(COMPLETION))
    result = _ask(settings, _agent(), clock)
    assert (result["ok"], result["text"]) == (True, "AGREE")
    assert wire.given("connect") == [10, 7]
    assert wire.connected == [("192.168.1.21", 80)]


def test_a_server_that_takes_a_request_a_little_at_a_time_is_cut(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    """A socket takes what fits and the rest is sent again, each time with a wait. Every one of
    those waits is the deadline's, not the first one's over and over."""
    wire.takes = 16
    wire.send_seconds = 4
    wire.sends(0, _answer(COMPLETION))
    started = clock.now
    assert _ask(settings, _agent(), clock) == TIMED_OUT
    assert clock.now - started == 10
    assert wire.given("write") == [10, 6, 2]
    assert (wire.given("read"), wire.closed) == ([], 1)


def test_a_name_lookup_counts_against_the_time(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    wire.lookup_seconds = 7
    wire.sends(0, _answer(COMPLETION))
    result = _ask(settings, _agent(), clock)
    assert (result["ok"], result["text"]) == (True, "AGREE")
    assert wire.given("connect") == [3]


def test_a_name_lookup_is_not_cut_short_and_nothing_is_waited_for_after_it(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    """The lookup is the operating system's and runs to its own end, which is the one thing the
    deadline cannot shorten. The call then ends without a single wait on the wire."""
    wire.lookup_seconds = 300
    wire.sends(0, _answer(COMPLETION))
    started = clock.now
    assert _ask(settings, _agent(), clock) == TIMED_OUT
    assert clock.now - started == 300
    assert wire.waits == []


def test_a_second_request_of_the_call_waits_only_for_what_is_left(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    """A provider that refuses the schema is asked again inside the same call, and that request
    gets what the refusal left of the ten seconds, not ten more."""
    wire.sends(6, _answer(REFUSES_THE_FORMAT, "400 Bad Request"))
    wire.sends(3, _answer(COMPLETION))
    started = clock.now
    result = _ask(settings, _agent(supports_json_schema=True), clock)
    assert (result["ok"], result["text"]) == (True, "AGREE")
    assert clock.now - started == 9
    assert wire.sent() == [b"POST", b"POST"]
    assert wire.given("read") == [10, 4]


def test_a_card_that_never_answers_uses_the_calls_time_up(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    """An A2A card that fails is given up on, and the message goes to the base URL. A card that
    was waited for until the call's time was out leaves none for the message: it is never sent."""
    wire.sends(300, _answer(b'{"url": "http://llm.example.com/rpc"}'))
    started = clock.now
    assert _ask(settings, _agent("a2a"), clock) == TIMED_OUT
    assert clock.now - started == 10
    assert wire.sent() == [b"GET"]


# --- What a call within its time still does -------------------------------------------------------


@pytest.mark.parametrize("connection_type", ["openai_compatible", "a2a"])
def test_an_answer_in_pieces_within_the_time_is_read_whole(
    settings: Settings, wire: Wire, clock: Clock, connection_type: str
) -> None:
    if connection_type == "a2a":
        wire.sends(1, _answer(b"{}", "404 Not Found"))
    wire.sends(2, *_pieces(_answer(TASK if connection_type == "a2a" else COMPLETION), 4))
    result = _ask(settings, _agent(connection_type), clock)
    assert (result["ok"], result["text"]) == (True, "AGREE")
    assert not wire.arriving


def test_an_https_call_is_secured_under_the_name_it_was_asked_for(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    """The pinned transport connects to the checked address and names the host to TLS, and the
    certificate is verified against that name; the deadline's wire passes all of it on."""
    wire.connect_seconds["192.168.1.20"] = 1
    wire.handshake_seconds = 1
    wire.sends(1, _answer(COMPLETION))
    result = _ask(settings, _agent(base_url="https://llm.example.com/v1/"), clock)
    assert (result["ok"], result["text"]) == (True, "AGREE")
    assert wire.connected == [("192.168.1.20", 443)]
    [(name, context)] = wire.secured
    assert name == "llm.example.com"
    assert (context.verify_mode, context.check_hostname) == (ssl.CERT_REQUIRED, True)
    assert (wire.given("connect"), wire.given("handshake")) == ([10], [9])
    assert wire.given("read") == [8]


def test_a_refused_address_is_still_never_connected_to(
    settings: Settings, wire: Wire, clock: Clock
) -> None:
    wire.addresses = ["192.168.1.20", "169.254.169.254"]
    wire.sends(0, _answer(COMPLETION))
    result = _ask(settings, _agent(), clock)
    assert (result["ok"], result["error"]) == (False, "ForbiddenAddressError")
    assert wire.waits == []


# --- The parts ------------------------------------------------------------------------------------


@pytest.mark.parametrize("call", [runtime.call_completion, runtime.call_a2a])
def test_a_call_reads_the_monotonic_clock_unless_told_otherwise(
    call: Callable[..., runtime.Completion],
) -> None:
    assert inspect.signature(call).parameters["monotonic"].default is time.monotonic
    assert inspect.signature(Deadline).parameters["monotonic"].default is time.monotonic


def test_the_transport_holds_a_real_network_under_the_deadline() -> None:
    """What a call connects through outside the tests: httpx's transport, whose pool reaches the
    operating system's sockets only through the deadline."""
    deadline = Deadline(10, Clock())
    transport = DeadlineTransport(deadline)
    backend = transport._pool._network_backend
    assert isinstance(transport, httpx.HTTPTransport)
    assert isinstance(backend, DeadlineBackend)
    assert backend._deadline is deadline
    assert isinstance(backend._network, httpcore.SyncBackend)
    transport.close()


def test_a_client_without_a_deadline_connects_as_before() -> None:
    """The connection probes take no deadline: they keep httpx's transport as it is."""
    with connections.endpoint_client(timeout=5, allow_private=True) as client:
        transport = client._transport
        assert isinstance(transport, connections.PinnedTransport)
        assert transport._connect is httpx.HTTPTransport


def test_a_wait_gets_what_is_left_when_that_is_less() -> None:
    clock = Clock()
    deadline = Deadline(10, clock)
    assert deadline.wait(30, httpcore.ReadTimeout) == 10
    assert deadline.wait(4, httpcore.ReadTimeout) == 4
    assert deadline.wait(None, httpcore.ReadTimeout) == 10
    clock.now += 7.5
    assert deadline.wait(30, httpcore.ReadTimeout) == 2.5
    assert deadline.wait(None, httpcore.ReadTimeout) == 2.5
    assert deadline.wait(1, httpcore.ReadTimeout) == 1


@pytest.mark.parametrize("late", [0.0, 0.001, 300.0])
@pytest.mark.parametrize(
    "out_of_time", [httpcore.ConnectTimeout, httpcore.ReadTimeout, httpcore.WriteTimeout]
)
def test_no_wait_starts_once_the_time_is_out(
    late: float, out_of_time: type[httpcore.TimeoutException]
) -> None:
    clock = Clock()
    deadline = Deadline(10, clock)
    clock.now += 10 + late
    with pytest.raises(out_of_time):
        deadline.wait(30, out_of_time)


def test_every_wait_on_a_connection_is_held_and_nothing_else_is_changed() -> None:
    clock = Clock()
    wire = Wire(clock)
    wire.sends(0, b"answer")
    backend = DeadlineBackend(Deadline(10, clock), wire)
    stream = backend.connect_tcp("192.168.1.20", 443, timeout=30)
    assert isinstance(stream, DeadlineStream)
    secured = stream.start_tls(ssl.create_default_context(), "llm.example.com", 30)
    assert isinstance(secured, DeadlineStream)
    secured.write(b"POST / HTTP/1.1\r\n\r\n", 30)
    secured.write(b"", 30)
    assert secured.read(1024, 30) == b"answer"
    assert wire.waits == [("connect", 10), ("handshake", 10), ("write", 10), ("read", 10)]
    assert wire.written == [b"POST / HTTP/1.1\r\n\r\n"]
    assert isinstance(secured.get_extra_info("socket"), WireSocket)
    assert secured.get_extra_info("ssl_object") is None
    secured.close()
    assert wire.closed == 1


def test_a_handshake_that_never_starts_closes_its_connection() -> None:
    """The time ran out as the connection opened: the handshake is not begun, and the open
    connection is closed, as it is when a handshake fails."""
    clock = Clock()
    wire = Wire(clock)
    stream = DeadlineBackend(Deadline(10, clock), wire).connect_tcp("192.168.1.20", 443)
    clock.now += 10
    with pytest.raises(httpcore.ConnectTimeout):
        stream.start_tls(ssl.create_default_context(), "llm.example.com", 30)
    assert wire.given("handshake") == []
    assert wire.closed == 1


class Failing:
    """A socket whose send fails."""

    def __init__(self, failure: OSError) -> None:
        self.failure = failure

    def settimeout(self, value: float | None, /) -> None:
        assert value is not None

    def send(self, data: bytes, /) -> int:
        assert data
        raise self.failure


class Bare(httpcore.NetworkStream):
    """A connection with a ``write`` of its own, showing ``socket`` (or nothing) as its socket."""

    def __init__(self, socket: object = None) -> None:
        self.socket = socket
        self.wrote: list[tuple[bytes, float | None]] = []

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.wrote.append((buffer, timeout))

    def get_extra_info(self, info: str) -> object:
        return self.socket if info == "socket" else None


@pytest.mark.parametrize(
    ("failure", "raised"),
    [
        (TimeoutError("timed out"), httpcore.WriteTimeout),
        (ConnectionResetError("reset"), httpcore.WriteError),
    ],
)
def test_a_send_that_fails_is_the_error_the_transport_expects(
    failure: OSError, raised: type[Exception]
) -> None:
    stream = DeadlineStream(Bare(Failing(failure)), Deadline(10, Clock()))
    with pytest.raises(raised):
        stream.write(b"request", 30)


def test_a_connection_that_shows_no_socket_is_written_to_as_a_whole() -> None:
    clock = Clock()
    inner = Bare()
    stream = DeadlineStream(inner, Deadline(10, clock))
    stream.write(b"request", 30)
    assert inner.wrote == [(b"request", 10)]
    clock.now += 10
    with pytest.raises(httpcore.WriteTimeout):
        stream.write(b"request", 30)
    assert len(inner.wrote) == 1
