"""The decision actors: the owner's context a decision in the editor or a Fasttrack decision is
taken in, checked again on every call, and the switches ``whoami`` reports."""

from __future__ import annotations

from typing import Literal, TypedDict

from ..core.config import Settings
from ..core.context import DECIDE_SCOPE, ActorContext, EditorDecision, scopes_for_role
from ..core.errors import Forbidden
from ..repositories.accounts import User
from ..repositories.registry import RegistryUnitOfWork
from .auth_tokens_scopes import stored_scopes


class EditorDecisions(TypedDict):
    """Whether deciding in the editor could apply to this request: the installation's setting, and
    whether the key the request came through holds the right."""

    installation_allows: bool
    key_has_right: bool
    scope: str


def editor_decisions(settings: Settings, actor: ActorContext) -> EditorDecisions:
    """The two switches as ``whoami`` reports them; a session cookie has no key and so no right."""
    return {
        "installation_allows": bool(settings.editor_decisions),
        "key_has_right": actor.credential_id is not None and actor.has_scope(DECIDE_SCOPE),
        "scope": DECIDE_SCOPE,
    }


EditorDecisionRefusal = Literal[
    "editor_decisions_off", "board_not_fasttrack", "no_right", "owner_disabled"
]


def editor_decision_actor(
    store: RegistryUnitOfWork, settings: Settings, key: ActorContext
) -> ActorContext:
    """The context a person's answer in the editor is decided in: the owner of the key that
    carried it, as a person with their role's scopes, ``credential_id`` set to that key and
    ``editor_decision`` naming it. Nothing is taken from the call's content.

    Everything is checked again on this call: the installation's setting, the right on the key as
    the registry holds it now, the key not revoked and its owner's account enabled. Any of them
    missing refuses with ``403 human_action_required``, the refusal every key gets for a person's
    decision, with ``reason`` saying which."""
    reason = _editor_decision_refusal(store, settings, key)
    if isinstance(reason, str):
        raise Forbidden(
            "Deciding in the editor is not open to this key now; the person decides in Tralala",
            code="human_action_required",
            details={"action": "Deciding in the editor", "reason": reason},
        )
    owner, key_name = reason
    return ActorContext(
        actor_id=owner.actor.id,
        actor_type="user",
        actor_name=owner.actor.name,
        scopes=scopes_for_role(owner.credentials.role),
        request_id=key.request_id,
        role=owner.credentials.role,
        credential_id=key.credential_id,
        editor_decision=EditorDecision(
            credential_id=key.credential_id or "", key_name=key_name, channel="editor_form"
        ),
    )


def fasttrack_decision_actor(
    store: RegistryUnitOfWork, settings: Settings, key: ActorContext, *, workflow_mode: str
) -> ActorContext:
    """The owner's context for a chat-driven Fasttrack decision, checked against all three gates
    on every call: (1) ``Settings.editor_decisions`` is True, (2) ``workflow_mode == 'fasttrack'``,
    and (3) the key holds ``DECIDE_SCOPE``, is not revoked, and its owner's account is enabled.
    Any missing gate refuses with ``403 human_action_required`` and a specific ``reason``."""
    if not settings.editor_decisions:
        raise Forbidden(
            "Fasttrack decisions are switched off in this installation; the person decides in "
            "Tralala",
            code="human_action_required",
            details={"action": "Fasttrack decision", "reason": "editor_decisions_off"},
        )
    if workflow_mode != "fasttrack":
        raise Forbidden(
            "Fasttrack decisions are only allowed on Fasttrack boards; the person decides in "
            "Tralala",
            code="human_action_required",
            details={"action": "Fasttrack decision", "reason": "board_not_fasttrack"},
        )
    reason = _editor_decision_refusal(store, settings, key)
    if isinstance(reason, str):
        raise Forbidden(
            "Fasttrack decisions are not open to this key now; the person decides in Tralala",
            code="human_action_required",
            details={"action": "Fasttrack decision", "reason": reason},
        )
    owner, key_name = reason
    return ActorContext(
        actor_id=owner.actor.id,
        actor_type="user",
        actor_name=owner.actor.name,
        scopes=scopes_for_role(owner.credentials.role),
        request_id=key.request_id,
        role=owner.credentials.role,
        credential_id=key.credential_id,
        editor_decision=EditorDecision(
            credential_id=key.credential_id or "", key_name=key_name, channel="fasttrack_key"
        ),
    )


def _editor_decision_refusal(
    store: RegistryUnitOfWork, settings: Settings, key: ActorContext
) -> EditorDecisionRefusal | tuple[User, str]:
    """Why a decision in the editor is refused to ``key`` now, or its owner and the key's name."""
    if not settings.editor_decisions:
        return "editor_decisions_off"
    if key.credential_id is None or not key.has_scope(DECIDE_SCOPE):
        return "no_right"
    with store.reader() as repos:
        found = repos.credentials.get(key.credential_id)
        if found is None or found.credential.revoked_at is not None:
            return "no_right"
        if DECIDE_SCOPE not in stored_scopes(found.credential.scopes):
            return "no_right"
        owner_id = found.credential.owner_actor_id
        owner = None if owner_id is None else repos.users.get(owner_id)
    if owner is None or owner.actor.disabled_at is not None:
        return "owner_disabled"
    return owner, found.credential.name
