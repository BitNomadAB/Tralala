"""The administration of accounts: the list of people with the agent access they hold, enabling an
account again and revoking what a disabled one issued."""

from __future__ import annotations

from typing import TypedDict

from ..core.context import ActorContext
from ..core.errors import Conflict
from ..repositories.accounts import User
from ..repositories.errors import ConstraintViolationError
from ..repositories.registry import RegistryRepositories, RegistryUnitOfWork


class UserEntry(TypedDict):
    """A person in the administration list, with the agent access they hold."""

    id: str
    name: str
    created_at: str
    disabled_at: str | None
    role: str
    updated_at: str
    disabled: bool
    agent_access_count: int
    agent_access_last_used_at: str | None


class CreatedUser(TypedDict):
    id: str
    name: str
    role: str
    created_at: str
    disabled: bool


class UpdatedUser(TypedDict):
    id: str
    name: str
    role: str
    created_at: str
    disabled: bool
    agent_access_count: int
    agent_access_last_used_at: str | None


def list_users(store: RegistryUnitOfWork, actor: ActorContext) -> list[UserEntry]:
    """Accounts with how many live agent accesses each one holds."""
    actor.require("users:admin")
    with store.reader() as repos:
        counts = repos.credentials.owner_counts()
        users = repos.users.all()
    entries: list[UserEntry] = []
    for user in users:
        owned = counts.get(user.actor.id)
        entries.append(
            {
                "id": user.actor.id,
                "name": user.actor.name,
                "created_at": user.actor.created_at,
                "disabled_at": user.actor.disabled_at,
                "role": user.credentials.role,
                "updated_at": user.credentials.updated_at,
                "disabled": user.actor.disabled_at is not None,
                "agent_access_count": owned.live if owned is not None else 0,
                "agent_access_last_used_at": (
                    owned.last_used_at if owned is not None else None
                ),
            }
        )
    return entries


def enable_user(repos: RegistryRepositories, user: User) -> None:
    """Enable the account, unless its user name went to another enabled account meanwhile:
    two enabled accounts of one name would make sign-in a matter of which row comes first."""
    try:
        repos.actors.enable(user.actor.id)
    except ConstraintViolationError as exc:
        raise Conflict(
            "Another enabled user has this name. Disable that account first.",
            code="user_name_taken",
            details={"name": user.actor.name},
        ) from exc


def revoke_issued_by(repos: RegistryRepositories, owner_id: str, *, now: str) -> None:
    """Revoke every live token the person owns and disable the agent actors behind them."""
    agents = repos.credentials.live_actor_ids(owner_id)
    repos.credentials.revoke_by_owner(owner_id, now=now)
    for agent_id in agents:
        repos.actors.disable(agent_id, now=now)
