"""The section of ``/llms.txt`` that says how an AI client connects, as a pure function.

It names the three values every MCP client needs (the endpoint, the transport, the header), says
that there is no OAuth, and shows the configuration shape many clients share while saying that the
file and the field names are each client's own. An installation may run anywhere (a person's own
machine, an internal network, a name of its own), so the only address it ever writes is the one
the operator stated in ``public_url``; without it the endpoint is a rule in words and the JSON
holds a placeholder. The request's Host header is never used.
"""

from __future__ import annotations

from .mcp_protocol import LEGACY_VERSION, PROTOCOL_VERSION

ENDPOINT_PLACEHOLDER = "<endpoint>"
"""What the JSON example holds as its ``url`` when the installation states no address."""


def _endpoint(public_url: str | None) -> tuple[list[str], str]:
    """The endpoint as the bullet's lines say it, and the value the JSON example gives ``url``."""
    if public_url is None:
        sentence = [
            "- Endpoint: the address you fetched this file from, with `/mcp` in place of",
            "  `/llms.txt`. An installation runs where its owner put it (their own machine, an",
            "  internal network, a name of their own), so no address is written here.",
        ]
        return sentence, ENDPOINT_PLACEHOLDER
    # ``checked_public_url`` already took the trailing slash away; stripping again costs nothing
    # and keeps ``/mcp`` from ever following a second slash.
    endpoint = f"{public_url.rstrip('/')}/mcp"
    sentence = [
        f"- Endpoint: `{endpoint}`, the address this installation states as its own. If you",
        "  reached this file at another address, use that one: the endpoint is always the",
        "  address of this file with `/mcp` in place of `/llms.txt`.",
    ]
    return sentence, endpoint


def connect_section(public_url: str | None) -> list[str]:
    """``## Connect``: the lines that open ``/llms.txt`` after its introduction."""
    endpoint, url = _endpoint(public_url)
    return [
        "## Connect",
        "",
        "An AI client reaches Tralala through MCP (the Model Context Protocol). Three values",
        "connect any MCP client, and they are the same for every client:",
        "",
        *endpoint,
        "- Transport: Streamable HTTP. Each request is one HTTP POST with one JSON-RPC 2.0",
        "  message and gets one JSON answer; the server opens no event stream and keeps no",
        f"  session. It speaks MCP {PROTOCOL_VERSION} and {LEGACY_VERSION} on that one address,",
        "  so a client of either connects.",
        "- Header: `Authorization: Bearer <key>` on every request.",
        "",
        "The key: a signed-in person creates it in Tralala under Settings -> New access key, and",
        "it is shown once. You cannot create one and nothing at this address gives one out: ask",
        "your person for it. Keep it out of every file of a repository; where your client can",
        "read a header's value from an environment variable, use that.",
        "",
        "There is no OAuth and no sign-in flow for a client: the key in the header is the whole",
        "authentication. If your client offers an OAuth sign-in for a remote server, turn it off",
        "for this one.",
        "",
        "Where the three values go is your client's own. MCP does not standardise a client's",
        "configuration, so the file and the field names differ between clients: read your",
        "client's own documentation for a remote (HTTP) MCP server with a custom header, and do",
        "not guess a format. The shape many clients share is this one, with the transport named",
        "`http`, `streamable-http` or `remote` depending on the client:",
        "",
        "```json",
        "{",
        '  "mcpServers": {',
        '    "tralala": {',
        '      "type": "http",',
        f'      "url": "{url}",',
        '      "headers": { "Authorization": "Bearer <key>" }',
        "    }",
        "  }",
        "}",
        "```",
        "",
        "Check the connection by calling the tool `whoami`: it answers with the key's name and",
        "what the key may do. When it does not connect: `401` means that no key was sent or that",
        "the key is wrong, expired or revoked, and its `Link` header names this file; `403` means",
        "the request carried an `Origin` header this installation does not trust (a client that",
        "is not a browser sends none); `400` with `-32022` means the client named an MCP version",
        "other than the two above. A `GET` to the endpoint answers `405`, which is as intended.",
        "",
    ]


__all__ = ["ENDPOINT_PLACEHOLDER", "connect_section"]
