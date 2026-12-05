"""``/llms.txt`` and the documents it links to, as pure functions of the settings.

``/llms.txt`` follows the llms.txt format: one H1, a blockquote that says what Tralala is and what
the file is for, detail blocks under H3 headings, and one H2 section, ``## Documents``, that lists
the documents a client reads when it needs more, each as ``- [name](url): notes``. The entry is
small enough to read before anything else: how to connect, what to ask the person for and how to
check the connection. The detail sits behind the links (``llms_documents``).

The documents are a fixed set of names (:data:`DOCUMENTS`); each is a rendered string, never a
file, and a route serves each by its literal path, so no path is ever built from a request. Links
are relative to the entry's own address, and nothing here writes an address unless the operator
stated one in ``public_url``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..core.config import Settings
from .llms_documents import rest_md, tools_md, workflow_md
from .mcp_connect import ask_person_block, check_block, connect_block


@dataclass(frozen=True, slots=True)
class LlmsDocument:
    """One document ``/llms.txt`` links to: where it is served, its name, what it holds."""

    path: str
    name: str
    notes: str
    render: Callable[[Settings], str]


DOCUMENTS: tuple[LlmsDocument, ...] = (
    LlmsDocument(
        "/llms/workflow.md",
        "Working in Tralala",
        "Boards, Loops and Tickets, how work is planned and done, and the rules that never "
        "change. Read it before your first change.",
        workflow_md,
    ),
    LlmsDocument(
        "/llms/tools.md",
        "Tools",
        "every MCP tool with its scopes and arguments, and how the two MCP revisions are spoken.",
        tools_md,
    ),
    LlmsDocument(
        "/llms/rest.md",
        "REST API",
        "the same operations over REST: authentication, the envelope, the routes and the limits.",
        rest_md,
    ),
)


def llms_txt(settings: Settings) -> str:
    """``/llms.txt``: how to connect, what to ask your person for, and the documents."""
    documents = [
        f"- [{document.name}]({document.path}): {document.notes}" for document in DOCUMENTS
    ]
    lines = [
        "# Tralala",
        "",
        "> Tralala is a self-hosted service for planning and tracking work in Boards, Loops and",
        "> Tickets. An AI client connects to it through MCP with a key that a signed-in person",
        "> creates. This file says how to connect and what to ask your person for; the documents",
        "> linked at the end say how to work once you are connected.",
        "",
        *connect_block(settings.public_url),
        *ask_person_block(),
        *check_block(),
        "## Documents",
        "",
        "A connected MCP client already has the server's instructions and every tool's",
        "description from the protocol itself; read these when you need more.",
        "",
        *documents,
        "",
    ]
    return "\n".join(lines)


def document_text(path: str, settings: Settings) -> str:
    """The document served at ``path``, one of :data:`DOCUMENTS`; a ``KeyError`` for any other."""
    for document in DOCUMENTS:
        if document.path == path:
            return document.render(settings)
    raise KeyError(path)


__all__ = ["DOCUMENTS", "LlmsDocument", "document_text", "llms_txt"]
