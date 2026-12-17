"""An agent as the API answers with it, and as an autocomplete, a worker's list of agents to ask
and its list of people to assign need it: never the sealed key or the override text."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypedDict

from ..db.generated.registry import AgentsRow, RoleTemplatesRow
from ..repositories.registry import RegistryRepositories


class AgentEntry(TypedDict):
    """An agent as the API returns it: never the sealed key or the override text."""

    id: str
    name: str
    description: str
    role_template_id: str | None
    connection_type: str
    base_url: str
    model: str | None
    api_key_hint: str | None
    temperature: float | None
    max_output_tokens: int | None
    timeout_seconds: int
    enabled: bool
    last_test_status: str | None
    last_test_message: str | None
    last_tested_at: str | None
    supports_json_schema: bool
    supports_tools: bool
    created_at: str
    updated_at: str
    role_template_name: str | None
    role_template_scope: str
    role_template_updated_at: str | None
    has_role_override: bool
    has_api_key: bool


class DirectoryEntry(TypedDict):
    """An enabled agent as an autocomplete needs it: no endpoint, model or credential hint."""

    id: str
    name: str
    role_template_id: str | None
    role_template_name: str | None
    role_template_scope: str


class AskableAgent(TypedDict):
    id: str
    name: str
    role_template_name: str | None


class AssignablePerson(TypedDict):
    """A person a Ticket may be given to: who, never their role (which would name the
    installation's administrators to every key that reads a board)."""

    id: str
    name: str
    type: str


def agent_entry(row: AgentsRow, roles: Mapping[str, RoleTemplatesRow]) -> AgentEntry:
    role = roles.get(row.role_template_id or "")
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "role_template_id": row.role_template_id,
        "connection_type": row.connection_type,
        "base_url": row.base_url,
        "model": row.model,
        "api_key_hint": row.api_key_hint,
        "temperature": row.temperature,
        "max_output_tokens": row.max_output_tokens,
        "timeout_seconds": row.timeout_seconds,
        "enabled": bool(row.enabled),
        "last_test_status": row.last_test_status,
        "last_test_message": row.last_test_message,
        "last_tested_at": row.last_tested_at,
        "supports_json_schema": bool(row.supports_json_schema),
        "supports_tools": bool(row.supports_tools),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "role_template_name": role.name if role else None,
        "role_template_scope": (role.scope if role else "") or "board",
        "role_template_updated_at": role.updated_at if role else None,
        "has_role_override": bool(row.role_prompt_override),
        "has_api_key": bool(row.api_key_ciphertext),
    }


def role_map(repos: RegistryRepositories) -> dict[str, RoleTemplatesRow]:
    return {row.id: row for row in repos.role_templates.all()}
