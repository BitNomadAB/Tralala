"""The parts of ``/llms.txt`` that say how an AI client connects, as pure functions.

``connect_block`` names the three values every MCP client needs (the endpoint, the transport, the
header), says that the key goes into the client's own configuration as the header's value outside
every repository and that the client changes nothing else on its person's machine, says that there
is no OAuth, and shows the configuration shape many clients share while saying that the file and
the field names are each client's own. ``ask_person_block`` gives the client the words to tell its
person what the person has to do, and ``check_block`` how to check the connection and what each
refusal means. An installation may run anywhere (a person's own machine,
an internal network, a name of its own), so the only address these texts ever write is the one the
operator stated in ``public_url``; without it the endpoint is a rule in words and the JSON holds a
placeholder. The request's Host header is never used.
"""

from __future__ import annotations

from .mcp_protocol import LEGACY_VERSION, PROTOCOL_VERSION

ENDPOINT_PLACEHOLDER = "<endpoint>"
"""What the JSON example holds as its ``url`` when the installation states no address."""

SCOPE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("to read the boards, the Loops and the Tickets", ("boards:read", "loops:read", "cards:read")),
    ("to work on Tickets", ("cards:write", "comments:write")),
    ("to start Loops and write an analysis or a RoadMap", ("loops:write", "loops:generate")),
    ("to ask and answer in discussions", ("discussions:read", "discussions:write")),
)
"""What a client tells its person to tick, grouped as the guide under Settings groups them; every
scope is one a member may grant (``MEMBER_TOKEN_SCOPES``, which a unit test holds them to)."""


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


def connect_block(public_url: str | None) -> list[str]:
    """``### Connect``: the three values, the key, no OAuth, and where the values go."""
    endpoint, url = _endpoint(public_url)
    return [
        "### Connect",
        "",
        "Three values connect any MCP client, and they are the same for every client:",
        "",
        *endpoint,
        "- Transport: Streamable HTTP. Each request is one HTTP POST with one JSON-RPC 2.0",
        "  message and gets one JSON answer; the server opens no event stream and keeps no",
        f"  session. It speaks MCP {PROTOCOL_VERSION} and {LEGACY_VERSION} on that one",
        "  address, so a client of either connects.",
        "- Header: `Authorization: Bearer <key>` on every request.",
        "",
        "A signed-in person creates a key under Settings -> New access key. It is shown once.",
        "The key goes into your client's own configuration for this server,",
        "as the value of the `Authorization` header, in a file outside every repository (a",
        "client's settings for the whole user account are such a place). Keep it out of every",
        "file of a repository. Change nothing else on your person's machine: adding this server",
        "to your client's configuration, when your person said you may, is the whole of it.",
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
    ]


def ask_person_block() -> list[str]:
    """``### What to ask your person for``: the words a client gives its person, and the scopes."""
    scopes = [
        f"- {purpose}: {', '.join(f'`{scope}`' for scope in names)}"
        for purpose, names in SCOPE_GROUPS
    ]
    return [
        "### What to ask your person for",
        "",
        "You cannot connect on your own: the key is a person's to give. When you have no key,",
        "or the one you have answers `401`, tell your person exactly this, in their language:",
        "",
        '1. "Sign in to Tralala, open Settings and press New access key. Name the key after',
        '   this machine. All available permissions start selected. Review them and keep only',
        '   what this work needs. Use Deselect all to start over or Select all to restore them.',
        '   Confirm Decide in the editor only if you trust the holder to act in your name."',
        '2. "Copy the key when it appears, as it is shown once. Enter it in the trusted client',
        '   configuration outside the repository. Never paste the key into chat."',
        '3. "Tell me whether I may add Tralala to this client\'s configuration myself, or add it',
        '   yourself with the three values above."',
        "",
        "The scopes, so that you can say which to tick:",
        "",
        *scopes,
        "",
        "Ask for nothing else: no password, no user name, no session cookie. Never write the key",
        "into a file of a repository, a Ticket, a comment or a log, and never show it back in",
        "full. Once the key is in place and the connection works, leave it where it is: do not",
        "move it, copy it or store it a second time.",
        "",
    ]


def check_block() -> list[str]:
    """``### Check the connection``: ``whoami``, what to tell the person, and each refusal."""
    return [
        "### Check the connection",
        "",
        "Call the tool `whoami`: it answers with the key's name, when it expires and what the",
        "key may do. Tell your person those three things once you are connected. When it does",
        "not connect: `401` means that no key was sent or that the key is wrong, expired or",
        "revoked, and its `Link` header names this file; `403` means the request carried an",
        "`Origin` header this installation does not trust (a client that is not a browser sends",
        "none); `400` with `-32022` means the client named an MCP version other than the two",
        "above. A `GET` to the endpoint answers `405`, which is as intended.",
        "",
        "An administrator can edit an active key in Settings under Permissions. Changes apply",
        "on the next request. Refresh `tools/list` and call `whoami` (needs `boards:read`).",
        "Reconnect if the list is stale. Only the owner can grant `loops:decide`.",
        "",
        "Check `read_loop` for `board.workflow_mode`, `loop.execution_policy`, stops and work",
        "instructions. Use `fasttrack_decide` only on Fasttrack with editor decisions enabled,",
        "the required scopes and explicit approval from your person. On Strict use `ask_person`.",
        "Record reversible choices with `record_poc_decision` and missing inputs with",
        "`report_missing`. Keep working and check `list_poc_decisions` for replies.",
        "Only a listed stop warrants `set_ticket_wait`. Formal QA and key edits stay in Tralala.",
        "",
    ]


__all__ = [
    "ENDPOINT_PLACEHOLDER",
    "SCOPE_GROUPS",
    "ask_person_block",
    "check_block",
    "connect_block",
]
