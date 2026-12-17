"""Authenticating a presented key, asking later whether what let it in still stands, and the key as
its own holder sees it."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, TypedDict

from ..core.context import ActorContext, scopes_for_role
from ..core.errors import Unauthorized
from ..core.security import hash_token
from ..repositories.registry import RegistryUnitOfWork
from .auth_tokens_scopes import stored_scopes


class Stamp(Protocol):
    """Now, or ``seconds`` from now, as the registry stores time (``AuthService._stamp``)."""

    def __call__(self, seconds: int = 0) -> str: ...


class KeyIdentity(TypedDict):
    """The key a request authenticated with, as its own holder may see it: never the token, never
    its hash, and nothing about any other key."""

    id: str
    name: str
    issued_by: str | None
    created_at: str
    expires_at: str | None
    days_left: int | None
    expires_soon: bool
    last_used_at: str | None


EXPIRES_SOON_DAYS = 7
"""A key with fewer whole days left than this is reported as expiring soon."""


def current_key(
    store: RegistryUnitOfWork, actor: ActorContext, *, now: datetime
) -> KeyIdentity | None:
    """The key ``actor`` authenticated with; None for a session cookie or a key that is gone."""
    if actor.credential_id is None:
        return None
    with store.reader() as repos:
        found = repos.credentials.get(actor.credential_id)
    if found is None:
        return None
    credential = found.credential
    days_left: int | None = None
    if credential.expires_at:
        remaining = datetime.fromisoformat(credential.expires_at) - now
        days_left = max(0, remaining.days)
    return {
        "id": credential.id,
        "name": credential.name,
        "issued_by": found.owner_name,
        "created_at": credential.created_at,
        "expires_at": credential.expires_at,
        "days_left": days_left,
        "expires_soon": days_left is not None and days_left < EXPIRES_SOON_DAYS,
        "last_used_at": credential.last_used_at,
    }


def actor_from_token(store: RegistryUnitOfWork, token: str, *, stamp: Stamp) -> ActorContext:
    with store.reader() as repos:
        found = repos.credentials.by_token_hash(hash_token(token))
    if found is None:
        raise Unauthorized("Invalid API token", code="invalid_token")
    credential = found.credential
    if credential.revoked_at is not None or found.actor.disabled_at is not None:
        raise Unauthorized("API token revoked", code="token_revoked")
    now = stamp()
    if credential.expires_at and credential.expires_at < now:
        raise Unauthorized("API token expired", code="token_expired")
    scopes = frozenset(stored_scopes(credential.scopes))
    with store.writer() as repos:
        repos.credentials.touch(credential.id, now=now)
    return ActorContext(
        actor_id=credential.actor_id,
        actor_type=found.actor.type,
        actor_name=found.actor.name,
        scopes=scopes,
        credential_id=credential.id,
    )


def still_stands(
    store: RegistryUnitOfWork, actor: ActorContext, scope: str, *, stamp: Stamp
) -> bool:
    """Whether what let ``actor`` in still stands in the registry and gives ``scope``.

    Asked of work that goes on after the request that started it (the later rounds of a discussion
    run), where the context made when that request was let in says nothing of today. Only the
    registry as it is now is read, never what the context holds.

    A key stands while it is there, neither revoked nor expired, its agent account is not
    disabled and ``scope`` is on it. Disabling a person revokes the keys they issued, so such a
    key no longer stands either. A person stands while the account is there and enabled and the
    role gives ``scope``. The person's session is not asked: one that ended (signed out, ran
    out, revoked by a changed or reset password) withdraws nothing the person started, so only
    disabling the account ends what a person's session began. An actor that is neither is let in
    by nothing in the registry, so it does not stand.
    """
    with store.reader() as repos:
        if actor.credential_id is not None:
            found = repos.credentials.get(actor.credential_id)
            if found is None:
                return False
            credential = found.credential
            if credential.revoked_at is not None or found.actor.disabled_at is not None:
                return False
            if credential.expires_at and credential.expires_at < stamp():
                return False
            return scope in stored_scopes(credential.scopes)
        if not actor.is_user:
            return False
        person = repos.users.get(actor.actor_id)
    if person is None or person.actor.disabled_at is not None:
        return False
    return scope in scopes_for_role(person.credentials.role)
