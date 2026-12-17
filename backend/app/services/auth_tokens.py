"""API tokens: issuing, rotating, listing and revoking them, and changing what they may do.

A token is returned once and stored only as its hash; its scopes are a JSON list on the row. An
administrator may issue any grantable scope; a member issues personal agent access within
``MEMBER_TOKEN_SCOPES``, capped and time-boxed. ``AuthService`` (``services.auth``) delegates here
with its registry unit of work, settings, clock and id source, and re-exports the types.
Authenticating a key is ``auth_tokens_access``, the decision actors ``auth_tokens_decisions`` and
the scope vocabulary ``auth_tokens_scopes``.

The right to decide in the editor (``DECIDE_SCOPE``) is a scope like the others with three rules of
its own: it is given only while the installation's ``editor_decisions`` setting is on, only by the
signed-in person who will own the key (issuing is always a person's act, never a key's), and only
beside another scope. A rotation by anyone but the key's owner issues the successor without it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TypedDict, get_args

from ..core.config import Settings
from ..core.context import DECIDE_SCOPE, MEMBER_TOKEN_SCOPES, ActorContext
from ..core.errors import (
    Conflict,
    Forbidden,
    NotFound,
    ValidationFailure,
    VersionConflict,
)
from ..core.security import generate_token, hash_token
from ..db.generated.registry import ActorsRow, ApiCredentialsRow, CredentialChangesRow
from ..repositories.accounts import IssuedToken, User
from ..repositories.registry import RegistryRepositories, RegistryUnitOfWork
from ..schemas.auth import CredentialCreate, CredentialScopeUpdate, Scope
from .auth_tokens_access import Stamp
from .auth_tokens_scopes import stored_scopes, token_scopes

_DAY = 24 * 60 * 60

EDITOR_DECISIONS_SETTING = "TRALALA_EDITOR_DECISIONS"
"""The environment variable of ``Settings.editor_decisions``, as a refusal names it."""


class CredentialEntry(TypedDict):
    """An API token as listed: never the token, never its hash."""

    id: str
    actor_id: str
    owner_actor_id: str | None
    actor_name: str
    owner_name: str | None
    name: str
    editable_scopes: list[str]
    scopes: list[str]
    scope_version: int
    created_at: str
    expires_at: str | None
    last_used_at: str | None
    revoked_at: str | None


class CredentialIssued(TypedDict):
    """A new API token: the one time ``token`` is returned; only its hash is stored."""

    id: str
    actor_id: str
    owner_actor_id: str | None
    name: str
    scopes: list[str]
    scope_version: int
    created_at: str
    expires_at: str | None
    revoked_at: str | None
    last_used_at: str | None
    actor_name: str
    owner_name: str
    token: str


def _credential_entry(token: IssuedToken, editable: list[str]) -> CredentialEntry:
    credential = token.credential
    return {
        "id": credential.id,
        "actor_id": credential.actor_id,
        "owner_actor_id": credential.owner_actor_id,
        "actor_name": token.actor.name,
        "owner_name": token.owner_name,
        "name": credential.name,
        "scopes": stored_scopes(credential.scopes),
        "editable_scopes": editable,
        "scope_version": credential.scope_version,
        "created_at": credential.created_at,
        "expires_at": credential.expires_at,
        "last_used_at": credential.last_used_at,
        "revoked_at": credential.revoked_at,
    }


def _credential_expiry(settings: Settings, stamp: Stamp, expires_in_days: int | None) -> str | None:
    days = int(settings.credential_default_ttl_days) if expires_in_days is None else expires_in_days
    if days <= 0:
        return None
    return stamp(days * _DAY)


def _issue(
    repos: RegistryRepositories,
    settings: Settings,
    actor: ActorContext,
    payload: CredentialCreate,
    *,
    stamp: Stamp,
    new_id: Callable[[], str],
    owner_actor_id: str | None = None,
    expires_at: str | None = None,
) -> CredentialIssued:
    allowed = token_scopes()
    unknown: list[str] = [scope for scope in payload.scopes if scope not in allowed]
    if unknown:
        raise ValidationFailure("Unknown scope requested", details={"unknown_scopes": unknown})
    scopes: list[str] = list(payload.scopes)
    token = generate_token()
    now = stamp()
    agent = ActorsRow(
        id=new_id(), type="agent", name=payload.name, created_at=now, disabled_at=None
    )
    credential = ApiCredentialsRow(
        scope_version=1,
        id=new_id(),
        actor_id=agent.id,
        owner_actor_id=owner_actor_id if owner_actor_id is not None else actor.actor_id,
        name=payload.name,
        token_hash=hash_token(token),
        scopes=json.dumps(scopes),
        created_at=now,
        expires_at=(
            expires_at
            if expires_at is not None
            else _credential_expiry(settings, stamp, payload.expires_in_days)
        ),
        last_used_at=None,
        revoked_at=None,
    )
    repos.actors.add(agent)
    repos.credentials.add(credential)
    return {
        "id": credential.id,
        "actor_id": credential.actor_id,
        "owner_actor_id": credential.owner_actor_id,
        "name": credential.name,
        "scopes": scopes,
        "scope_version": credential.scope_version,
        "created_at": credential.created_at,
        "expires_at": credential.expires_at,
        "revoked_at": None,
        "last_used_at": None,
        "actor_name": agent.name,
        # The issuer's name, also when an administrator issues a token another person owns.
        "owner_name": actor.actor_name,
        "token": token,
    }


def _require_person_session(actor: ActorContext, action: str) -> None:
    """Issuing and rotating are a signed-in person's acts: never a key's, and never a request that
    came through a key whatever identity it carries, so no key can give itself a scope."""
    actor.require_human(action)
    if actor.credential_id is not None:
        raise Forbidden(
            f"{action} is a human decision",
            code="human_action_required",
            details={"action": action, "actor_type": actor.actor_type},
        )


def _decide_policy(settings: Settings, scopes: list[str]) -> None:
    """The right to decide in the editor is given only while the installation allows it, and only
    beside a scope that works the boards: on its own it would be a key that can do nothing."""
    if DECIDE_SCOPE not in scopes:
        return
    if not settings.editor_decisions:
        raise ValidationFailure(
            "Deciding in the editor is switched off in this installation",
            code="editor_decisions_off",
            details={"scope": DECIDE_SCOPE, "setting": EDITOR_DECISIONS_SETTING},
        )
    if all(scope == DECIDE_SCOPE for scope in scopes):
        raise ValidationFailure(
            "The right to decide in the editor goes with a key that also works the boards; "
            "choose at least one other scope",
            code="decide_needs_access",
            details={"scope": DECIDE_SCOPE},
        )


def _member_policy(
    repos: RegistryRepositories, settings: Settings, actor: ActorContext, payload: CredentialCreate
) -> int:
    """A person's own agent access: within the member vocabulary, capped and time-boxed."""
    outside: list[str] = [scope for scope in payload.scopes if scope not in MEMBER_TOKEN_SCOPES]
    if outside:
        raise ValidationFailure(
            "A personal agent access cannot hold these scopes; ask an administrator for a "
            "wider token",
            code="forbidden_scope",
            details={"outside": outside, "allowed": list(MEMBER_TOKEN_SCOPES)},
        )
    owned = repos.credentials.owner_counts().get(actor.actor_id)
    live = owned.live if owned is not None else 0
    limit = int(settings.member_token_limit)
    if live >= limit:
        raise Conflict(
            f"You already have {live} agent accesses; revoke one before creating another",
            code="agent_access_limit",
            details={"limit": limit, "live": live},
        )
    if payload.expires_in_days is not None and payload.expires_in_days <= 0:
        raise ValidationFailure(
            "A personal agent access needs an expiry date",
            code="expiry_required",
            details={"max_days": int(settings.member_token_max_days)},
        )
    days = (
        int(payload.expires_in_days)
        if payload.expires_in_days is not None
        else int(settings.member_token_default_days)
    )
    return min(days, int(settings.member_token_max_days))


def create_credential(
    store: RegistryUnitOfWork,
    settings: Settings,
    actor: ActorContext,
    payload: CredentialCreate,
    *,
    stamp: Stamp,
    new_id: Callable[[], str],
) -> CredentialIssued:
    """A person issues an agent access, never a token; an admin may issue a wide one. Whoever
    issues it owns it, so the right to decide in the editor is only ever given to one's own key."""
    _require_person_session(actor, "Issuing agent access")
    _decide_policy(settings, [str(scope) for scope in payload.scopes])
    with store.writer() as repos:
        if actor.is_admin:
            return _issue(repos, settings, actor, payload, stamp=stamp, new_id=new_id)
        days = _member_policy(repos, settings, actor, payload)
        return _issue(
            repos,
            settings,
            actor,
            payload,
            stamp=stamp,
            new_id=new_id,
            owner_actor_id=actor.actor_id,
            expires_at=stamp(days * _DAY),
        )


def _owned_or_admin(
    repos: RegistryRepositories, actor: ActorContext, credential_id: str
) -> IssuedToken:
    found = repos.credentials.get(credential_id)
    if found is None or found.credential.revoked_at is not None:
        raise NotFound("Credential not found or already revoked")
    if not actor.is_admin and found.credential.owner_actor_id != actor.actor_id:
        # A member must not learn whether somebody else's token exists.
        raise NotFound("Credential not found or already revoked")
    return found


def rotate_credential(
    store: RegistryUnitOfWork,
    settings: Settings,
    actor: ActorContext,
    credential_id: str,
    *,
    stamp: Stamp,
    new_id: Callable[[], str],
) -> CredentialIssued:
    """Issue a replacement and revoke the old one; issuing is a person's act, never a token's.

    The successor keeps the scopes, except that only the key's owner passes on the right to decide
    in the editor: an administrator rotating somebody else's key, or adopting one nobody owns,
    issues it without that right. The owner's rotation keeps it even while the setting is off,
    where it opens nothing."""
    _require_person_session(actor, "Rotating agent access")
    with store.writer() as repos:
        existing = _owned_or_admin(repos, actor, credential_id).credential
        held = stored_scopes(existing.scopes)
        scopes = (
            held
            if existing.owner_actor_id == actor.actor_id
            else [scope for scope in held if scope != DECIDE_SCOPE]
        )
        if not scopes and DECIDE_SCOPE in held:
            raise ValidationFailure(
                "This key holds only the right to decide in the editor, which only its owner "
                "passes on; revoke it instead",
                code="decide_needs_access",
                details={"scope": DECIDE_SCOPE},
            )
        replacement = CredentialCreate.model_validate(
            {
                "name": f"{existing.name[:180]} (rotated)",
                "scopes": scopes,
                "expires_in_days": None,
            }
        )
        if actor.is_admin:
            issued = _issue(
                repos,
                settings,
                actor,
                replacement,
                stamp=stamp,
                new_id=new_id,
                owner_actor_id=existing.owner_actor_id,
            )
        else:
            days = _member_policy(repos, settings, actor, replacement)
            issued = _issue(
                repos,
                settings,
                actor,
                replacement,
                stamp=stamp,
                new_id=new_id,
                owner_actor_id=actor.actor_id,
                expires_at=stamp(int(days or 1) * _DAY),
            )
        now = stamp()
        repos.credentials.revoke(credential_id, now=now)
        repos.actors.disable(existing.actor_id, now=now)
        return issued


class ScopeChange(TypedDict):
    scope_version: int
    actor_id: str
    actor_name: str
    changed_at: str
    added: list[str]
    removed: list[str]


def _editable(
    settings: Settings, actor: ActorContext, token: IssuedToken, owner: User | None, now: str
) -> list[str]:
    """The same selectable set for the list and the write. Locked grants must be preserved."""
    key = token.credential
    if (
        not actor.is_admin
        or actor.credential_id is not None
        or key.revoked_at is not None
        or token.actor.disabled_at is not None
        or (key.expires_at is not None and key.expires_at <= now)
    ):
        return []
    choices = list[str](get_args(Scope))
    if key.owner_actor_id is None:
        held = stored_scopes(key.scopes)
        return [s for s in choices if s in held and s != DECIDE_SCOPE]
    if owner is None or owner.actor.disabled_at is not None:
        return []
    if owner.credentials.role != "admin":
        choices = [s for s in choices if s in MEMBER_TOKEN_SCOPES]
    if not settings.editor_decisions or key.owner_actor_id != actor.actor_id:
        choices = [s for s in choices if s != DECIDE_SCOPE]
    return choices


def list_credentials(
    store: RegistryUnitOfWork,
    settings: Settings,
    actor: ActorContext,
    *,
    owner_id: str | None = None,
    now: str,
) -> list[CredentialEntry]:
    """The caller's own agent access, or every token when an administrator asks."""
    owner = (owner_id or None) if actor.is_admin else actor.actor_id
    with store.reader() as repos:
        tokens = repos.credentials.listing(owner)
        owners: dict[str, User | None] = {}
        entries: list[CredentialEntry] = []
        for token in tokens:
            who = token.credential.owner_actor_id
            if actor.is_admin and who is not None and who not in owners:
                owners[who] = repos.users.get(who)
            editable = _editable(settings, actor, token, owners.get(who or ""), now)
            entries.append(_credential_entry(token, editable))
        return entries


def _require_scope_admin(actor: ActorContext) -> None:
    _require_person_session(actor, "Managing agent permissions")
    actor.require("credentials:admin")
    if not actor.is_admin:
        raise Forbidden("Only an administrator can manage agent permissions", code="admin_required")


def change_scopes(
    store: RegistryUnitOfWork,
    settings: Settings,
    actor: ActorContext,
    credential_id: str,
    payload: CredentialScopeUpdate,
    *,
    stamp: Stamp,
) -> CredentialEntry:
    _require_scope_admin(actor)
    # The registry writer serializes this read, version check, change and audit with rotation.
    with store.writer() as repos:
        now = stamp()
        found = _owned_or_admin(repos, actor, credential_id)
        key = found.credential
        owner = repos.users.get(key.owner_actor_id) if key.owner_actor_id else None
        editable = _editable(settings, actor, found, owner, now)
        if not editable:
            raise Conflict("This key cannot be edited", code="credential_inactive")
        if key.scope_version != payload.scope_version:
            raise VersionConflict("The permissions changed. Review the current selection.")
        before = set(stored_scopes(key.scopes))
        after = set[str](payload.scopes)
        if not (before ^ after).issubset(editable):
            raise Forbidden("You cannot change these permissions", code="forbidden_scope")
        if not after - {DECIDE_SCOPE}:
            raise ValidationFailure(
                "Choose at least one ordinary scope", code="decide_needs_access"
            )
        if DECIDE_SCOPE in after - before:
            _decide_policy(settings, list(after))
        if before == after:
            return _credential_entry(found, editable)
        change = CredentialChangesRow(
            credential_id=key.id,
            scope_version=key.scope_version + 1,
            actor_id=actor.actor_id,
            actor_type=actor.actor_type,
            old_scopes=key.scopes,
            new_scopes=json.dumps(list(dict.fromkeys(payload.scopes))),
            changed_at=now,
        )
        repos.credentials.change_scopes(change)
        updated = _owned_or_admin(repos, actor, credential_id)
        return _credential_entry(updated, _editable(settings, actor, updated, owner, now))


def scope_history(
    store: RegistryUnitOfWork, actor: ActorContext, credential_id: str
) -> list[ScopeChange]:
    _require_scope_admin(actor)
    with store.reader() as repos:
        if repos.credentials.get(credential_id) is None:
            raise NotFound("Credential not found")
        changes = repos.credentials.scope_history(credential_id)
        people = repos.actors.many({row.actor_id for row in changes})
    history: list[ScopeChange] = []
    for row in changes:
        before = set(stored_scopes(row.old_scopes))
        after = set(stored_scopes(row.new_scopes))
        history.append(
            ScopeChange(
                scope_version=row.scope_version,
                actor_id=row.actor_id,
                actor_name=people[row.actor_id].name,
                changed_at=row.changed_at,
                added=sorted(after - before),
                removed=sorted(before - after),
            )
        )
    return history


def revoke_credential(
    store: RegistryUnitOfWork, actor: ActorContext, credential_id: str, *, stamp: Stamp
) -> bool:
    """Revoke the token and disable the agent actor it acted as."""
    with store.writer() as repos:
        found = _owned_or_admin(repos, actor, credential_id)
        now = stamp()
        revoked = repos.credentials.revoke(credential_id, now=now)
        if revoked:
            repos.actors.disable(found.credential.actor_id, now=now)
    return revoked
