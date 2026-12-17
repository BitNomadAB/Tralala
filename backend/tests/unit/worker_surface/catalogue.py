"""The real worker catalogue and the files the guard reads the services from."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from app.core.context import SCOPES, ActorContext
from app.services import agent_tools
from app.services.agent_tools import AgentTool, tool_catalog

__all__ = [
    "AGENTS_MD",
    "BACKEND_ROOT",
    "CATALOGUE",
    "CATALOGUE_FILES",
    "CATALOGUE_MODULE",
    "COMPOSITION_ROOT",
    "EVERY_SCOPE",
    "UNIT_ROOT",
    "Entry",
    "handler_name",
    "read_service_module",
]


UNIT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = UNIT_ROOT.parents[1]
SERVICES_ROOT = BACKEND_ROOT / "app" / "services"
CATALOGUE_FILES = tuple(
    SERVICES_ROOT / name
    for name in (
        "agent_tools.py",
        "agent_tools_attachments.py",
        "agent_tools_discussions.py",
        "agent_tools_board_discussions.py",
        "agent_tools_decisions.py",
        "agent_tools_documents.py",
        "agent_tools_fasttrack.py",
        "agent_tools_identity.py",
        "agent_tools_listing.py",
        "agent_tools_loops.py",
        "agent_tools_notes.py",
        "agent_tools_read.py",
        "agent_tools_reference.py",
        "agent_tools_write.py",
        "agent_tools_plan.py",
        "agent_tools_poc_decisions.py",
        "agent_tools_private_threads.py",
        "agent_tools_tickets.py",
        "agent_tools_work.py",
    )
)
COMPOSITION_ROOT = SERVICES_ROOT / "__init__.py"
AGENTS_MD = BACKEND_ROOT.parent / "AGENTS.md"
CATALOGUE_MODULE = agent_tools.__name__


@dataclass(frozen=True, slots=True)
class Entry:
    """One catalogue entry as plain data."""

    name: str
    scopes: tuple[str, ...]
    description: str
    input_schema: Mapping[str, object]
    handler: str  # the handler's name in the catalogue module; empty when it is not one


def handler_name(tool: AgentTool) -> str:
    """The handler's name when it is a module-level function of the catalogue module, else ""."""
    name: str = getattr(tool.handler, "__name__", "")
    if vars(agent_tools).get(name) is tool.handler:
        return name
    return ""


def entries(catalogue: Mapping[str, AgentTool]) -> list[Entry]:
    return [
        Entry(tool.name, tool.scopes, tool.description, tool.input_schema, handler_name(tool))
        for tool in catalogue.values()
    ]


def read_service_module(module: str) -> str:
    return (SERVICES_ROOT / f"{module}.py").read_text(encoding="utf-8")


EVERY_SCOPE = ActorContext(
    actor_id="agent-1", actor_type="agent", actor_name="worker", scopes=frozenset(SCOPES)
)
CATALOGUE = entries(tool_catalog())
