"""The texts about ``/mcp`` say what ``app.api.mcp_protocol`` and ``app.api.mcp_legacy`` do.

The route module's docstring, the instructions a model is given, ``/llms/tools.md`` and
the shipped documents describe both revisions the endpoint speaks on its one address, 2026-07-28
and 2025-06-18, and none says that only one is spoken or that an older client is refused.
``/llms.txt`` has the llms.txt format and stays small: it says how any MCP client connects and
what to ask its person for, links the documents that hold the rest, and writes no address but
the one the installation states as its own. The
requests the documents tell a person to send are chosen and dispatched as the route chooses and
dispatches them, so a document cannot drift from the server. The refusals the documents quote are
the server's own, the sentences about clients are the ones that were checked, and the guide under
Settings builds the command the guide for coding agents gives.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import JsonValue

from app.api import mcp
from app.api.llms_documents import tools_md
from app.api.llms_texts import DOCUMENTS as LLMS_DOCUMENTS
from app.api.llms_texts import document_text, llms_txt
from app.api.mcp_connect import ENDPOINT_PLACEHOLDER, SCOPE_GROUPS, connect_block
from app.api.mcp_legacy import LEGACY_METHODS, LegacyToolCall, selects_legacy
from app.api.mcp_legacy import dispatch as dispatch_legacy
from app.api.mcp_protocol import (
    LEGACY_VERSION,
    METHODS,
    PROTOCOL_VERSION,
    Reply,
    dispatch,
    origin_refusal,
    tool_list,
)
from app.core.config import Settings, checked_public_url
from app.core.context import DECIDE_SCOPE, MEMBER_TOKEN_SCOPES, SCOPES, ActorContext
from app.services.agent_tools_fasttrack import (
    FASTTRACK_ACTION_RULE,
    FASTTRACK_DECIDE_ACTIONS,
    FASTTRACK_DECIDE_RULE,
    FASTTRACK_SHOWN_RULE,
)

PUBLIC_DOCS = Path(__file__).resolve().parents[3] / "public_docs"
FRONTEND = PUBLIC_DOCS.parent / "frontend" / "src"
WORKER = ActorContext(
    actor_id="agent-1", actor_type="agent", actor_name="worker", scopes=frozenset(SCOPES)
)
HEADERS = ("MCP-Protocol-Version", "Mcp-Method", "Mcp-Name")
META_KEYS = (
    "io.modelcontextprotocol/protocolVersion",
    "io.modelcontextprotocol/clientCapabilities",
)
CODES = ("-32602", "-32020", "-32022", "-32601")
DOCUMENTS = (
    "Agent_usage.md",
    "API.md",
    "Architecture.md",
    "Installation.md",
    "Onboarding.md",
    "Release_notes.md",
    "Security_defaults.md",
    "Troubleshooting.md",
)
# What the documents said while the server spoke one revision; none of it is true any more.
ONE_REVISION = re.compile(
    r"2026-07-28 alone|2026-07-28 and no other|speaks only|no older (one|revision)|"
    r"refuses a client of an older revision|older client is refused|cannot connect: it opens"
)
# The client facts that were checked, and claims about clients that were not.
TRIED = (
    "On 2026-11-26 Claude Code (the VS Code extension) and Codex each connected to a Tralala that "
    "spoke revision 2025-06-18 only, and called tools."
)
UNTRIED = "No client has been tried against the 2026-07-28 path."
NO_STREAM = (
    "A client of 2025-06-18 has no way to be asked a question without a stream, and Tralala opens "
    "none; ask_person gives such a client the link to a decision as text."
)
UNCHECKED_CLAIMS = re.compile(
    r"2\.1\.274|2\.1\.232|Cursor|GitHub Copilot|Gemini CLI|MCP_SDK_GENERATION|"
    r"MCP_PROTOCOL_NEGOTIATION"
)

BASH_BLOCK = re.compile(r"```bash\n(.*?)```", re.DOTALL)
TOML_BLOCK = re.compile(r"```toml\n(.*?)```", re.DOTALL)
HEADER_OPTION = re.compile(r'-H "([^":]+): ([^"]*)"')
BODY_OPTION = re.compile(r"-d '([^']*)'")


def _flat(text: str) -> str:
    """The text with its whitespace collapsed, so a rewrap changes nothing."""
    return " ".join(text.split())


def _between(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def _document(name: str) -> str:
    return (PUBLIC_DOCS / name).read_text(encoding="utf-8")


def _connect() -> str:
    """Section 2 of the guide for coding agents, as written."""
    return _between(_document("Agent_usage.md"), "\n## 2. Connect\n", "\n## 3. ")


def _mcp_endpoint() -> str:
    """The subsection of API.md that describes ``/mcp``."""
    return _between(_document("API.md"), "\n### The MCP endpoint\n", "\n### ")


def curl_requests(markdown: str) -> list[tuple[list[tuple[str, str]], JsonValue]]:
    """Every ``curl`` POST to ``/mcp`` in the text's Bash blocks: its header pairs and its body."""
    found: list[tuple[list[tuple[str, str]], JsonValue]] = []
    for block in BASH_BLOCK.findall(markdown):
        for command in block.replace("\\\n", " ").splitlines():
            if not command.strip().startswith("curl") or "/mcp" not in command:
                continue
            body = BODY_OPTION.search(command)
            assert body is not None, command
            message: JsonValue = json.loads(body.group(1))
            found.append((HEADER_OPTION.findall(command), message))
    return found


def _route(pairs: Iterable[tuple[str, str]], message: JsonValue) -> Reply:
    """What the route answers before a handler runs: it chooses the revision and dispatches."""
    pairs = list(pairs)
    if selects_legacy(pairs, message):
        step = dispatch_legacy(pairs, message, WORKER, mcp.SERVER)
        assert not isinstance(step, LegacyToolCall), step
        return step
    reply = dispatch(pairs, message, WORKER, mcp.SERVER)
    assert isinstance(reply, Reply), reply
    return reply


def _decoded(reply: Reply) -> JsonValue:
    """The body exactly as the route sends it, read back as JSON."""
    response = mcp.send(reply)
    value: JsonValue = json.loads(bytes(response.body))
    return value


def _unsupported_message() -> str:
    """The message of -32022, as a client of either revision gets it for a version not spoken."""
    reply = _route(
        [("MCP-Protocol-Version", "2025-11-25")],
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert reply.status == 400
    answer = _decoded(reply)
    assert isinstance(answer, dict)
    error = answer["error"]
    assert isinstance(error, dict)
    assert error["code"] == -32022
    message = error["message"]
    assert isinstance(message, str)
    return message


# --- the texts the server gives ------------------------------------------------------------------


def test_the_route_module_describes_both_revisions() -> None:
    docstring = _flat(mcp.__doc__ or "")
    for part in (PROTOCOL_VERSION, LEGACY_VERSION, *HEADERS, *META_KEYS, *METHODS):
        assert part in docstring, part
    for method in LEGACY_METHODS:
        assert f"``{method}``" in docstring, method
    for part in ("two MCP revisions on the one address", "400 with -32022", "404, -32601", "405"):
        assert part in docstring, part
    assert "No session id is minted" in docstring


def test_the_instructions_name_no_handshake() -> None:
    """``server/discover`` and ``initialize`` hand a model the same instructions; they say how to
    work, not how to connect, so nothing in them names a handshake or a revision."""
    assert not re.search(r"initiali[sz]e|handshake|\bping\b", mcp.INSTRUCTIONS, re.IGNORECASE)
    assert PROTOCOL_VERSION not in mcp.INSTRUCTIONS
    assert LEGACY_VERSION not in mcp.INSTRUCTIONS


def test_the_tools_document_tells_an_agent_both_revisions_their_headers_and_their_methods(
    settings: Settings,
) -> None:
    tools = _flat(_between(tools_md(settings), "\n## The MCP endpoint\n", "\n### "))
    assert (
        f"in two MCP revisions on the one address, {PROTOCOL_VERSION} and {LEGACY_VERSION}" in tools
    )
    for part in (*HEADERS, *META_KEYS, *METHODS, *LEGACY_METHODS, *CODES):
        assert f"`{part}" in tools, part
    assert "with no session and no stream in either" in tools
    assert f"`MCP-Protocol-Version: {LEGACY_VERSION}` and no `_meta` version" in tools
    assert ONE_REVISION.search(tools) is None


# --- /llms.txt: the short entry, in the llms.txt format ------------------------------------------

JSON_BLOCK = re.compile(r"```json\n(.*?)```", re.DOTALL)
ADDRESS = re.compile(r"https?://")
LINK_ENTRY = re.compile(r"^- \[([^\]]+)\]\((/[^)\s]*)\): \S.*$")
ENTRY_LIMIT = 6000
"""The most characters ``/llms.txt`` may hold without ``public_url``: it is read before anything."""


def _stated(settings: Settings, address: str) -> Settings:
    """The settings with ``public_url`` as ``Settings`` stores the operator's address."""
    return settings.model_copy(update={"public_url": checked_public_url(address)})


def _block(entry: str, heading: str) -> str:
    """The H3 block ``heading`` of ``/llms.txt``, as written."""
    return _between(entry, f"\n### {heading}\n", "\n#")


def _example_url(block: str) -> JsonValue:
    """The ``url`` of the one JSON example the block shows a client."""
    (found,) = JSON_BLOCK.findall(block)
    example: JsonValue = json.loads(found)
    assert isinstance(example, dict)
    servers = example["mcpServers"]
    assert isinstance(servers, dict)
    server = servers["tralala"]
    assert isinstance(server, dict)
    assert server["type"] == "http"
    assert server["headers"] == {"Authorization": "Bearer <key>"}
    return server["url"]


def _outside_fences(text: str) -> list[str]:
    """The lines of ``text`` that are not inside a fenced code block."""
    lines: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced:
            lines.append(line)
    return lines


@pytest.mark.parametrize("address", [None, "https://tralala.example.com"])
def test_llms_txt_has_the_format_of_an_llms_txt_file(
    settings: Settings, address: str | None
) -> None:
    """One H1, then a blockquote; detail under H3; the only H2 is ``## Documents``, and after it
    come one lead-in paragraph and entries ``- [name](url): notes`` with relative urls."""
    entry = llms_txt(settings if address is None else _stated(settings, address))
    lines = _outside_fences(entry)
    assert lines[0] == "# Tralala" and lines[1] == ""
    assert lines[2].startswith("> ")
    assert [line for line in lines if line.startswith("# ")] == ["# Tralala"]
    assert [line for line in lines if line.startswith("## ")] == ["## Documents"]
    assert [line for line in lines if line.startswith("### ")] == [
        "### Connect",
        "### What to ask your person for",
        "### Check the connection",
    ]
    after = entry.split("\n## Documents\n", 1)[1].strip().split("\n\n")
    lead_in, listing = after
    assert not lead_in.startswith(("-", "#", ">"))
    paths = [document.path for document in LLMS_DOCUMENTS]
    linked: list[str] = []
    for line in listing.splitlines():
        found = LINK_ENTRY.match(line)
        assert found is not None, line
        linked.append(found.group(2))
    assert linked == paths


def test_llms_txt_stays_small_and_writes_no_address_of_its_own(settings: Settings) -> None:
    assert settings.public_url is None
    entry = llms_txt(settings)
    assert len(entry) <= ENTRY_LIMIT, len(entry)
    assert ADDRESS.search(entry) is None


def test_each_linked_document_is_served_by_its_literal_path_and_opens_with_an_h1(
    settings: Settings,
) -> None:
    served = {
        route.path: route.methods
        for route in mcp.router.routes
        if isinstance(route, APIRoute) and route.path.startswith("/llms")
    }
    assert served == {
        "/llms.txt": {"GET"},
        **{document.path: {"GET"} for document in LLMS_DOCUMENTS},
    }
    for document in LLMS_DOCUMENTS:
        text = document_text(document.path, settings)
        assert text == document.render(settings)
        first, _, second, *_ = text.splitlines()
        assert first == f"# {document.name}", first
        assert "`/llms.txt`" in second
        assert ADDRESS.search(text) is None, document.path
        assert re.search(r"section \d", text) is None, document.path
    with pytest.raises(KeyError):
        document_text("/llms/../config.md", settings)


def test_without_a_public_address_the_endpoint_is_a_rule_in_words(settings: Settings) -> None:
    assert settings.public_url is None
    block = _block(llms_txt(settings), "Connect")
    flat = _flat(block)
    assert (
        "Endpoint: the address you fetched this file from, with `/mcp` in place of `/llms.txt`."
        in flat
    )
    assert "so no address is written here." in flat
    assert _example_url(block) == ENDPOINT_PLACEHOLDER == "<endpoint>"
    assert ADDRESS.search(block) is None


def test_a_stated_public_address_is_the_endpoint_and_the_url_of_the_example(
    settings: Settings,
) -> None:
    # The operator's address as ``Settings`` stores it: a trailing slash is gone before /mcp.
    stated = _stated(settings, "https://tralala.example.com/")
    assert stated.public_url == "https://tralala.example.com"
    block = _block(llms_txt(stated), "Connect")
    flat = _flat(block)
    assert (
        "Endpoint: `https://tralala.example.com/mcp`, the address this installation states as "
        "its own. If you reached this file at another address, use that one: the endpoint is "
        "always the address of this file with `/mcp` in place of `/llms.txt`."
    ) in flat
    assert _example_url(block) == "https://tralala.example.com/mcp"
    assert "//mcp" not in block and ENDPOINT_PLACEHOLDER not in block
    assert connect_block(stated.public_url) == connect_block("https://tralala.example.com/")


@pytest.mark.parametrize("public_url", [None, "https://tralala.example.com"])
def test_the_connect_block_names_the_transport_the_header_and_no_oauth(
    public_url: str | None,
) -> None:
    flat = _flat("\n".join(connect_block(public_url)))
    assert flat.startswith("### Connect Three values connect any MCP client")
    assert f"It speaks MCP {PROTOCOL_VERSION} and {LEGACY_VERSION} on that one address" in flat
    assert "Transport: Streamable HTTP." in flat
    assert "Header: `Authorization: Bearer <key>` on every request." in flat
    assert "There is no OAuth and no sign-in flow for a client" in flat
    assert "turn it off for this one" in flat
    assert "Where the three values go is your client's own." in flat
    assert "`http`, `streamable-http` or `remote`" in flat


def test_the_entry_tells_the_client_what_to_ask_its_person_for(settings: Settings) -> None:
    ask = _flat(_block(llms_txt(settings), "What to ask your person for"))
    for part in (
        "tell your person exactly this, in their language:",
        '1. "Sign in to Tralala, open Settings and press New access key.',
        "it is shown once.",
        "All available permissions start selected.",
        "Deselect all",
        "Select all",
        "Never paste the key into chat.",
        "Tell me whether I may add Tralala to this client's configuration myself",
        "Ask for nothing else: no password, no user name, no session cookie.",
        "never show it back in full.",
    ):
        assert part in ask, part
    for purpose, scopes in SCOPE_GROUPS:
        assert f"- {purpose}: " + ", ".join(f"`{scope}`" for scope in scopes) in ask, purpose
    named = {scope for _, scopes in SCOPE_GROUPS for scope in scopes}
    # Every scope named is one a member may grant, and every such scope a client works with is
    # named: the right to decide in the editor is a person's own choice, and the history no tool
    # reads.
    assert named <= set(MEMBER_TOKEN_SCOPES)
    assert set(MEMBER_TOKEN_SCOPES) - named == {DECIDE_SCOPE, "history:read"}


@pytest.mark.parametrize("address", [None, "https://tralala.example.com"])
def test_the_entry_keeps_the_key_in_the_clients_configuration_and_changes_nothing_else(
    settings: Settings, address: str | None
) -> None:
    """A client that had the address and a key put the key in its configuration and then, on its
    own, into environment variables too. The entry takes only the MCP way into account, the key as
    the header's value in the client's own configuration outside every repository, names no
    environment variable, tells the client to change nothing else and to leave a key in place."""
    entry = llms_txt(settings if address is None else _stated(settings, address))
    assert re.search(r"environment\s+variable", entry, re.IGNORECASE) is None
    connect = _flat(_block(entry, "Connect"))
    for part in (
        "The key goes into your client's own configuration for this server, as the value of the "
        "`Authorization` header, in a file outside every repository",
        "Keep it out of every file of a repository.",
        "Change nothing else on your person's machine: adding this server to your client's "
        "configuration, when your person said you may, is the whole of it.",
    ):
        assert part in connect, part
    ask = _flat(_block(entry, "What to ask your person for"))
    assert (
        "Once the key is in place and the connection works, leave it where it is: do not move "
        "it, copy it or store it a second time."
    ) in ask


def test_decision_guidance_matches_the_worker_catalogue(settings: Settings) -> None:
    entry = llms_txt(settings)
    workflow = document_text("/llms/workflow.md", settings)
    tools = document_text("/llms/tools.md", settings)
    rest = document_text("/llms/rest.md", settings)
    for surface in (entry, workflow, tools, mcp.INSTRUCTIONS):
        for keyword in (
            "board.workflow_mode",
            "loop.execution_policy",
            "fasttrack_decide",
            "Strict",
            "record_poc_decision",
            "report_missing",
        ):
            assert keyword in surface
        assert "No token can close a Loop" not in surface
        assert "Only a signed-in person closes a Loop" not in surface
    for surface in (workflow, tools, mcp.INSTRUCTIONS):
        assert "loops:decide" in surface
        assert "TRALALA_EDITOR_DECISIONS" in surface
        assert "explicitly asked for or approved" in surface
        assert "accept_open_poc_decisions" in surface
        assert "formal QA" in surface
    for action in FASTTRACK_DECIDE_ACTIONS:
        assert f"`{action}`" in tools.split("## The tools")[0]
    for surface in (entry, rest, tools, mcp.INSTRUCTIONS):
        assert "tools/list" in surface and "Permissions" in surface
    assert "`PATCH /api/v1/credentials/{credential_id}/scopes`" in rest
    assert "`scope_version`" in rest and "`editable_scopes`" in rest
    assert "No MCP tool edits a key" in rest
    assert "Review QA" in workflow and "fasttrack_verified" in workflow


def test_every_text_with_the_fasttrack_rules_says_a_decision_names_what_was_shown(
    settings: Settings,
) -> None:
    """Where an agent reads the Fasttrack rules before its first call (the server's instructions,
    the workflow and the part of the tools document above the tools), it reads that every
    decision names what the person was shown, between the rule and the actions."""
    decide, shown, action = (
        _flat(rule) for rule in (FASTTRACK_DECIDE_RULE, FASTTRACK_SHOWN_RULE, FASTTRACK_ACTION_RULE)
    )
    surfaces = {
        "instructions": _flat(mcp.INSTRUCTIONS),
        "workflow": _flat(document_text("/llms/workflow.md", settings)),
        "tools": _flat(document_text("/llms/tools.md", settings).split("## The tools")[0]),
    }
    for name, surface in surfaces.items():
        assert decide in surface and shown in surface and action in surface, name
        assert surface.index(decide) < surface.index(shown) < surface.index(action), name
    for named in (
        "revisions",
        "version",
        "card_versions",
        "decision_ids",
        "unfinished_ids",
        "outside the plan",
        "stop",
        "409",
    ):
        assert named in shown, named
    assert "a close is final" in action


def test_the_entry_says_how_to_check_the_connection(settings: Settings) -> None:
    check = _flat(_block(llms_txt(settings), "Check the connection"))
    assert check.startswith("Call the tool `whoami`")
    assert "Tell your person those three things once you are connected." in check
    for refusal in ("`401`", "`403`", "`400` with `-32022`", "`405`"):
        assert refusal in check, refusal
    assert "its `Link` header names this file" in check


# --- what the documents tell a person ------------------------------------------------------------


@pytest.mark.parametrize("document", ["Agent_usage.md", "Installation.md"])
def test_the_requests_the_documents_show_are_answered(document: str) -> None:
    """Each ``curl`` to ``/mcp`` a person copies from these pages gets 200 and the tool list, in
    the revision the route chooses for it."""
    requests = curl_requests(_document(document))
    assert requests, f"{document} shows no request to /mcp"
    tools: JsonValue = json.loads(json.dumps(tool_list(WORKER)))
    for pairs, message in requests:
        reply = _route(pairs, message)
        answer = _decoded(reply)
        assert reply.status == 200, answer
        assert isinstance(answer, dict)
        result = answer["result"]
        assert isinstance(result, dict)
        assert result["tools"] == tools
        assert ("resultType" in result) is not selects_legacy(pairs, message)


def test_the_guide_asks_in_each_revision() -> None:
    requests = curl_requests(_connect())
    assert sorted(selects_legacy(pairs, message) for pairs, message in requests) == [False, True]


def test_the_guide_says_how_the_revisions_are_told_apart_and_what_was_tried() -> None:
    clients = _flat(_between(_connect(), "### Which clients can connect", "\n### "))
    assert (
        f"A client connects if it speaks MCP {PROTOCOL_VERSION} or {LEGACY_VERSION}." in clients
    )
    assert f"Tralala answers it with {LEGACY_VERSION}, whatever version the client asked for" in (
        clients
    )
    for sentence in (TRIED, UNTRIED, NO_STREAM):
        assert sentence in clients, sentence
    connect = _flat(_connect())
    assert "claude mcp add --transport http tralala" in connect
    assert '--header "Authorization: Bearer trl_..."' in connect


def test_the_guide_connects_codex_as_its_documentation_says() -> None:
    codex = _between(_connect(), "### Connect Codex\n", "\n### ")
    (block,) = TOML_BLOCK.findall(codex)
    assert block.splitlines() == [
        "[mcp_servers.tralala]",
        'url = "https://tralala.example.com/mcp"',
        'bearer_token_env_var = "TRALALA_TOKEN"',
    ]
    text = _flat(codex)
    assert "`~/.codex/config.toml`" in text
    assert "`codex mcp add tralala --url https://tralala.example.com/mcp`" in text
    assert "Codex sends it in the `Authorization` header" in text
    said = "This is what Codex's own documentation said on 2026-11-26. It names no MCP revision"
    assert said in text
    assert '"returned during initialization"' in text


def test_the_guide_connects_any_client_with_the_three_values_llms_txt_gives() -> None:
    """The client-neutral subsection comes before the first client's own, gives the same three
    values and the same JSON shape as ``/llms.txt``, and says that ``/llms.txt`` tells a client."""
    connect = _connect()
    assert connect.index("### Connect any MCP client\n") < connect.index("### Connect Claude Code")
    neutral = _between(connect, "### Connect any MCP client\n", "\n### ")
    text = _flat(neutral)
    for part in (
        "**Endpoint:** the address of `/mcp` from the table above.",
        "**Transport:** Streamable HTTP",
        "**Header:** `Authorization: Bearer trl_...` on every request",
        "There is no OAuth and no sign-in flow for a client",
        "Where the three values go is the client's own.",
        "giving an AI client the address and the key is enough for it to read how to connect",
        "The key belongs in the client's own configuration for Tralala, as the value of the "
        "`Authorization` header, in a file outside any repository",
    ):
        assert part in text, part
    assert re.search(r"environment\s+variable", neutral, re.IGNORECASE) is None
    (block,) = JSON_BLOCK.findall(neutral)
    example: JsonValue = json.loads(block)
    assert example == {
        "mcpServers": {
            "tralala": {
                "type": "http",
                "url": "https://tralala.example.com/mcp",
                "headers": {"Authorization": "Bearer trl_..."},
            }
        }
    }


CLIENT_PRODUCTS = re.compile(r"Claude|Codex|Cursor|Copilot|Gemini|Cline|Windsurf|VS ?Code")
"""Client products by name: the texts a client reads at the installation's address are for any
client, so they name none of them."""


def test_llms_txt_and_its_documents_name_no_client_product(settings: Settings) -> None:
    texts = {"/llms.txt": llms_txt(settings)}
    texts |= {document.path: document.render(settings) for document in LLMS_DOCUMENTS}
    for path, text in texts.items():
        assert CLIENT_PRODUCTS.search(text) is None, (path, CLIENT_PRODUCTS.search(text))


@pytest.mark.parametrize("document", [*DOCUMENTS, "../README.md"])
def test_no_document_says_one_revision_alone_or_an_unchecked_client_claim(document: str) -> None:
    text = _flat(_document(document))
    assert ONE_REVISION.search(text) is None, ONE_REVISION.search(text)
    assert UNCHECKED_CLAIMS.search(text) is None, UNCHECKED_CLAIMS.search(text)


def test_the_release_notes_state_only_the_checked_client_facts() -> None:
    text = _flat(_document("Release_notes.md"))
    assert TRIED.removesuffix(".") in text
    assert "no client has been tried against the 2026-07-28 path" in text


def test_api_md_lists_both_revisions_their_methods_the_headers_and_every_refusal() -> None:
    endpoint = _flat(_mcp_endpoint())
    for part in (*METHODS, *LEGACY_METHODS, *HEADERS, *META_KEYS, *CODES, "-32600", "-32700"):
        assert f"`{part}" in endpoint, part
    for status in ("`403`", "`405`", "`404`", "`202`"):
        assert status in endpoint, status
    for heading in (f"#### Revision {PROTOCOL_VERSION}", f"#### Revision {LEGACY_VERSION}"):
        assert heading in _mcp_endpoint(), heading
    assert f'"{_unsupported_message()}"' in endpoint


@pytest.mark.parametrize("document", DOCUMENTS)
def test_the_documents_name_both_revisions_mcp_speaks(document: str) -> None:
    text = _document(document)
    assert PROTOCOL_VERSION in text
    assert LEGACY_VERSION in text


def test_troubleshooting_quotes_the_refusal_of_a_version_not_spoken() -> None:
    text = _document("Troubleshooting.md")
    section = _flat(_between(text, "\n## Coding agents and `/mcp`\n", "\n## "))
    assert "answers `400` with `-32022`" in section
    assert f'"{_unsupported_message()}"' in section
    assert "An `initialize` itself is never refused" in section
    assert "(Agent_usage.md#when-it-does-not-connect)" in section


def test_initialize_is_answered_whatever_version_it_asks_for() -> None:
    """What the documents say of ``initialize``: never a refusal, always 2025-06-18."""
    for requested in ("2025-06-18", "2025-11-25", "1900-01-01"):
        message: JsonValue = {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {"protocolVersion": requested, "capabilities": {}, "clientInfo": {}},
        }
        reply = _route([], message)
        answer = _decoded(reply)
        assert reply.status == 200
        assert isinstance(answer, dict)
        result = answer["result"]
        assert isinstance(result, dict)
        assert result["protocolVersion"] == LEGACY_VERSION
        assert result["instructions"] == mcp.INSTRUCTIONS


def _quoted(reply: Reply | None) -> str:
    """A refusal's message as the documents quote it: each quoted value and each listed scope
    stands as ``…``."""
    assert isinstance(reply, Reply)
    answer = _decoded(reply)
    assert isinstance(answer, dict)
    error = answer["error"]
    assert isinstance(error, dict)
    message = error["message"]
    assert isinstance(message, str)
    return re.sub(r"(?<=scope: )\S+$", "…", re.sub(r"'[^']*'", "'…'", message))


def test_the_refusals_the_documents_quote_are_the_ones_mcp_sends() -> None:
    """An untrusted ``Origin`` is 403 and a request without one passes; a missing scope is a
    -32602 error with HTTP 200, not a 403, in either revision. The documents quote both."""
    untrusted = origin_refusal("https://elsewhere.example", frozenset())
    assert untrusted is not None and untrusted.status == 403
    assert origin_refusal(None, frozenset()) is None
    reader = ActorContext(
        actor_id="agent-2", actor_type="agent", actor_name="reader", scopes=frozenset()
    )
    pairs = [(HEADERS[0], PROTOCOL_VERSION), (HEADERS[1], "tools/call"), (HEADERS[2], "whoami")]
    meta: JsonValue = {META_KEYS[0]: PROTOCOL_VERSION, META_KEYS[1]: {}}
    call: JsonValue = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "whoami", "arguments": {}, "_meta": meta},
    }
    scoped = dispatch(pairs, call, reader, mcp.SERVER)
    assert isinstance(scoped, Reply) and scoped.status == 200
    legacy_call: JsonValue = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "whoami", "arguments": {}},
    }
    legacy = dispatch_legacy([(HEADERS[0], LEGACY_VERSION)], legacy_call, reader, mcp.SERVER)
    assert isinstance(legacy, Reply) and legacy.status == 200
    assert _quoted(legacy) == _quoted(scoped)
    for document in ("Security_defaults.md", "Troubleshooting.md"):
        text = _flat(_document(document))
        assert _quoted(untrusted) in text, document
        assert _quoted(scoped) in text, document
        for setting in ("TRALALA_PUBLIC_URL", "TRALALA_CORS_ORIGINS"):
            assert setting in text, (document, setting)


def test_the_settings_guide_builds_the_documented_command_for_both_revisions() -> None:
    """The guide under Settings gives the command section 2 gives, with the address and the key
    as its arguments, and names both revisions ``/mcp`` speaks."""
    source = (FRONTEND / "lib" / "agentAccess.ts").read_text(encoding="utf-8")
    assert f'export const MCP_REVISION = "{PROTOCOL_VERSION}";' in source
    assert f'export const MCP_LEGACY_REVISION = "{LEGACY_VERSION}";' in source
    (documented,) = [
        line.strip()
        for block in BASH_BLOCK.findall(_connect())
        for line in block.splitlines()
        if line.strip().startswith("claude mcp add ")
    ]
    template = documented.replace("http://127.0.0.1:8000", "${origin}").replace(
        "trl_...", "${token}"
    )
    assert f"`{template}`" in source
