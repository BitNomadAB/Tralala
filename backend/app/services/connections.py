"""The client for agent endpoints and the connection probes that use it.

Self-hosted deployments legitimately point at ``http://localhost:8080`` (llama.cpp, vLLM), so
private targets are allowed when explicitly enabled. Cloud metadata and link-local targets are
always rejected, redirects are never followed, and URLs carrying credentials are refused.

The address rule follows the OWASP SSRF prevention cheat sheet: a literal address and every address
a host name resolves to are classified by one function (``address_refusal``, in
``connections_addresses``), and a single refused address refuses the endpoint. The rule is applied
when an endpoint is saved (``validate_endpoint``, in ``connections_validation`` and imported here)
and again when a connection is made (``PinnedTransport``, in ``connections_pinned``), which connects
to the address it checked and to nothing else, so a name that answers differently later (DNS
rebinding) reaches nothing the rule refuses. Every call to an agent endpoint goes through
``endpoint_client``.
"""

from __future__ import annotations

import ssl
import time
from collections.abc import Callable
from functools import partial
from typing import TypedDict
from urllib.parse import urlsplit

import httpcore
import httpx
from pydantic import JsonValue

from .connections_addresses import Resolver, literal_address, resolve_host
from .connections_pinned import ForbiddenAddressError, PinnedTransport
from .connections_validation import validate_endpoint as validate_endpoint
from .endpoint_deadline import Deadline, DeadlineTransport
from .runtime_tools import ToolDefinition, answer_message, read_tool_calls, tool_definitions


class EndpointProbe(TypedDict):
    """What a probe of an endpoint's model list or agent card found."""

    ok: bool
    status: str
    message: str
    latency_ms: int
    models: list[str]


class CompletionProbe(TypedDict):
    """What the smallest real chat completion found.

    ``supports_json_schema`` is true when the model answered a call that asked for a JSON schema
    as the answer's format (``response_format``), false when it did not or was not reached.
    ``supports_tools`` is true when the model answered a call that offered one tool with a call to
    it (``probe_tool_call``), false when it did not or was not reached.
    """

    ok: bool
    status: str
    message: str
    latency_ms: int
    supports_json_schema: bool
    supports_tools: bool


# What a connection test adds when it could not connect for a reason the operator can fix: the
# address is the backend container itself, or https was used against an endpoint without TLS.
CONTAINER_HINT = (
    "From the Tralala container, 127.0.0.1 is the container itself. Use host.docker.internal for a "
    "model on the same machine, or the machine's LAN address for another one. If the test still "
    "cannot connect, open the model server one step at a time: on Linux let it listen on the "
    "Docker bridge address (usually 172.17.0.1), and only if nothing narrower works on all "
    "interfaces (0.0.0.0), which opens the model to every network the machine is on."
)
PLAIN_HTTP_HINT = (
    "The endpoint answered without TLS: it speaks plain HTTP, so use http:// instead of https://."
)


def _is_loopback(host: str) -> bool:
    if host == "localhost" or host.endswith(".localhost"):
        return True
    address = literal_address(host)
    return address is not None and address.is_loopback


def _tls_mismatch(exc: BaseException) -> bool:
    """A TLS handshake that failed for another reason than an untrusted certificate."""
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, ssl.SSLError):
            return not isinstance(seen, ssl.SSLCertVerificationError)
        seen = seen.__cause__ or seen.__context__
    text = str(exc)
    return "[SSL" in text and "CERTIFICATE_VERIFY_FAILED" not in text


def unreachable(message: str, url: str, exc: Exception) -> str:
    """``message`` naming the failure, plus what to change when the cause is a known deployment
    mistake. A refused address keeps its own reason."""
    named = f"{message} ({type(exc).__name__})"
    if isinstance(exc, ForbiddenAddressError) or not isinstance(exc, httpx.ConnectError):
        return named
    parts = urlsplit(url)
    if parts.scheme == "https" and _tls_mismatch(exc):
        return f"{named}. {PLAIN_HTTP_HINT}"
    if _is_loopback(parts.hostname or ""):
        return f"{named}. {CONTAINER_HINT}"
    return named


def endpoint_client(
    *,
    timeout: float,
    allow_private: bool,
    deadline: Deadline | None = None,
    resolve: Resolver = resolve_host,
    connect: Callable[[], httpx.BaseTransport] | None = None,
    network: httpcore.NetworkBackend | None = None,
) -> httpx.Client:
    """The HTTP client for an agent endpoint: every connection pinned and checked, no redirects.

    Proxy environment variables do not apply to it: the address rule has to see the address that is
    connected to, and behind a proxy the proxy would choose it.

    ``timeout`` is what httpx gives each wait of a request. With a ``deadline`` the client lives
    for one agent call, and every wait on the wire also gets at most what is left of that call's
    time (``endpoint_deadline``); ``network`` is the wire under it, which only a test replaces.
    The deadline is held by the transport this builds, so it is not taken together with a
    ``connect`` of the caller's own, which would leave it unheld without a word.
    """
    if deadline is None:
        if network is not None:
            raise ValueError("a network is the wire under a deadline: give the deadline too")
        connect = connect or httpx.HTTPTransport
    elif connect is not None:
        raise ValueError("a deadline is held by the transport built here: give no connect")
    else:
        connect = partial(DeadlineTransport, deadline, network)
    return httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        transport=PinnedTransport(allow_private=allow_private, resolve=resolve, connect=connect),
    )


def _request(
    url: str, *, headers: dict[str, str], timeout: float, allow_private: bool
) -> tuple[int, JsonValue]:
    with endpoint_client(timeout=timeout, allow_private=allow_private) as client:
        response = client.get(url, headers=headers)
    payload: JsonValue
    try:
        payload = response.json()
    except ValueError:
        payload = None
    return response.status_code, payload


def probe_openai_compatible(
    base_url: str, *, api_key: str | None, timeout: float, allow_private: bool
) -> EndpointProbe:
    """Probe ``GET {base}/models``; the endpoint list is the cheapest liveness signal."""
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    started = time.monotonic()
    try:
        status, payload = _request(
            f"{base_url}/models", headers=headers, timeout=timeout, allow_private=allow_private
        )
    except Exception as exc:  # noqa: BLE001 - network failures are reported, not raised
        return {
            "ok": False,
            "status": "unreachable",
            "message": unreachable("Could not reach the endpoint", base_url, exc),
            "latency_ms": int((time.monotonic() - started) * 1000),
            "models": [],
        }
    latency = int((time.monotonic() - started) * 1000)
    if status in (401, 403):
        return {
            "ok": False,
            "status": "unauthorized",
            "message": f"Endpoint rejected the credentials (HTTP {status})",
            "latency_ms": latency,
            "models": [],
        }
    if status >= 400:
        return {
            "ok": False,
            "status": f"http_{status}",
            "message": f"Endpoint answered HTTP {status}",
            "latency_ms": latency,
            "models": [],
        }
    models: list[str] = []
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            models.extend(
                model
                for entry in data
                if isinstance(entry, dict) and isinstance(model := entry.get("id"), str)
            )
    return {
        "ok": True,
        "status": "connected",
        "message": f"Connected; {len(models)} model(s) reported",
        "latency_ms": latency,
        "models": models[:50],
    }


# The trial call's answer format: the smallest schema a provider that takes one has to honour.
PROBE_RESPONSE_FORMAT: dict[str, object] = {
    "type": "json_schema",
    "json_schema": {
        "name": "connection_test",
        "schema": {
            "type": "object",
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
            "additionalProperties": False,
        },
    },
}


def probe_completion(
    base_url: str, *, model: str, api_key: str | None, timeout: float, allow_private: bool
) -> CompletionProbe:
    """Send the smallest real chat completion, to prove the model call actually works.

    Listing models shows the endpoint answers; it says nothing about whether the model name exists
    or whether the parameters Tralala sends are accepted. That gap is exactly a green test next to a
    generation that fails with ``HTTP 400``, so the answer is one brief request. Sampling,
    thinking and output length use the provider's defaults: a small output cap can exhaust
    a reasoning model before it answers. The caller's timeout still bounds each request.
    The provider's own sentence is carried through when it refuses.

    The call also asks for a JSON schema as the answer's format (``response_format``): a model that
    answers it takes one (``supports_json_schema``), and a generation then sends the purpose's
    schema. A provider that refuses that request (any 4xx) is asked once more without it, so the
    test still says whether the model call itself works; only the plain call's answer decides that.
    Once it does, one more call finds out whether the model calls tools (``probe_tool_call``).
    """
    from .runtime import completion_content, provider_error

    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    plain = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Answer with the single word: ok"},
            {"role": "user", "content": "ping"},
        ],
    }
    url = f"{base_url}/chat/completions"
    supports_json_schema = True
    started = time.monotonic()
    try:
        with endpoint_client(timeout=timeout, allow_private=allow_private) as client:
            schema_call = {**plain, "response_format": PROBE_RESPONSE_FORMAT}
            response = client.post(url, headers=headers, json=schema_call)
            if 400 <= response.status_code < 500:
                supports_json_schema = False
                response = client.post(url, headers=headers, json=plain)
    except httpx.TimeoutException:
        return {
            "ok": False,
            "status": "timeout",
            "message": (
                f"The model did not answer within {timeout:g} s, the connection test's own limit; "
                "a generation waits as long as the agent's timeout allows"
            ),
            "latency_ms": int((time.monotonic() - started) * 1000),
            "supports_json_schema": False,
            "supports_tools": False,
        }
    except Exception as exc:  # noqa: BLE001 - network failures are reported, not raised
        return {
            "ok": False,
            "status": "unreachable",
            "message": unreachable("The model call did not reach the endpoint", base_url, exc),
            "latency_ms": int((time.monotonic() - started) * 1000),
            "supports_json_schema": False,
            "supports_tools": False,
        }
    latency = int((time.monotonic() - started) * 1000)
    if response.status_code >= 400:
        return {
            "ok": False,
            "status": f"http_{response.status_code}",
            "message": f"The model call was refused: {provider_error(response)}",
            "latency_ms": latency,
            "supports_json_schema": False,
            "supports_tools": False,
        }
    try:
        answer = completion_content(response.json())
    except (ValueError, KeyError, IndexError, TypeError):
        return {
            "ok": False,
            "status": "malformed_response",
            "message": "The model call answered, but not with a chat completion",
            "latency_ms": latency,
            "supports_json_schema": False,
            "supports_tools": False,
        }
    preview = " ".join(str(answer or "").split())[:60]
    supports_tools = probe_tool_call(
        url, headers=headers, model=model, timeout=timeout, allow_private=allow_private
    )
    return {
        "ok": True,
        "status": "completed",
        "message": f"Model {model} answered" + (f": {preview}" if preview else ""),
        "latency_ms": latency,
        "supports_json_schema": supports_json_schema,
        "supports_tools": supports_tools,
    }


# The connection test's dummy tool: the smallest call a model that takes tools can make.
PROBE_TOOL: ToolDefinition = {
    "name": "report_ok",
    "description": "Report that the connection test reached you.",
    "parameters": {"type": "object", "properties": {}},
}


def probe_tool_call(
    url: str, *, headers: dict[str, str], model: str, timeout: float, allow_private: bool
) -> bool:
    """Whether the model answers a call that offers one tool with a call to that tool.

    A generation run lets a model that calls tools read the repository itself
    (``agents.supports_tools``). The test offers the dummy ``report_ok`` and asks for a call to it;
    only an answer that calls it counts. A refusal, a text answer, no answer within ``timeout`` or
    anything else unexpected is false and never fails the test: the agent then works without tools.
    """
    payload: dict[str, JsonValue] = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Call the report_ok tool. Do not answer with text."},
            {"role": "user", "content": "ping"},
        ],
        "tools": tool_definitions([PROBE_TOOL]),
        "tool_choice": "auto",
    }
    try:
        with endpoint_client(timeout=timeout, allow_private=allow_private) as client:
            response = client.post(url, headers=headers, json=payload)
        if response.status_code >= 400:
            return False
        calls = read_tool_calls(answer_message(response.json()))
    except Exception:  # noqa: BLE001 - a test that cannot tell says no
        return False
    return any(call["name"] == PROBE_TOOL["name"] for call in calls)


def probe_a2a(
    base_url: str, *, api_key: str | None, timeout: float, allow_private: bool
) -> EndpointProbe:
    """Fetch the agent card. A JSON body with a name is treated as a valid A2A agent."""
    url = base_url if base_url.endswith(".json") else f"{base_url}/.well-known/agent.json"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    started = time.monotonic()
    try:
        status, payload = _request(
            url, headers=headers, timeout=timeout, allow_private=allow_private
        )
    except Exception as exc:  # noqa: BLE001 - network failures are reported, not raised
        return {
            "ok": False,
            "status": "unreachable",
            "message": unreachable("Could not reach the agent card", url, exc),
            "latency_ms": int((time.monotonic() - started) * 1000),
            "models": [],
        }
    latency = int((time.monotonic() - started) * 1000)
    if status in (401, 403):
        return {
            "ok": False,
            "status": "unauthorized",
            "message": f"Agent card requires authorization (HTTP {status})",
            "latency_ms": latency,
            "models": [],
        }
    if status >= 400 or not isinstance(payload, dict) or not payload.get("name"):
        return {
            "ok": False,
            "status": f"http_{status}",
            "message": "Response is not an A2A agent card",
            "latency_ms": latency,
            "models": [],
        }
    skills = payload.get("skills")
    names = [
        name
        for entry in skills
        if isinstance(entry, dict) and isinstance(name := entry.get("name"), str)
    ] if isinstance(skills, list) else []
    return {
        "ok": True,
        "status": "connected",
        "message": f"Agent card found for {payload.get('name')}",
        "latency_ms": latency,
        "models": names[:50],
    }
