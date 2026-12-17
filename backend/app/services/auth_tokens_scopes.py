"""The scopes a key may hold: the vocabulary ``/meta`` publishes and the scopes a key row stores."""

from __future__ import annotations

import json
from typing import TypedDict, TypeIs, get_args

from ..core.config import Settings
from ..core.context import MEMBER_TOKEN_SCOPES, SCOPES
from ..schemas.auth import Scope


class MemberTokenLimits(TypedDict):
    """What a person's own key is held to: live keys at once, default and longest life in days."""

    live: int
    default_days: int
    max_days: int


class GrantVocabulary(TypedDict):
    """What ``/meta`` publishes about keys: every scope, the ones a key may hold, the ones a person
    may give their own key, the limits on those, and whether this installation lets a person give
    a key the right to decide in the editor."""

    scopes: list[str]
    token_scopes: list[str]
    member_token_scopes: list[str]
    member_token_limits: MemberTokenLimits
    editor_decisions: bool


def grant_vocabulary(settings: Settings) -> GrantVocabulary:
    """The scope lists as ``/meta`` publishes them. The token schema is the only authority for what
    a token may hold, so the Settings page reads the grantable subset from here."""
    return {
        "scopes": list(SCOPES),
        "token_scopes": [str(scope) for scope in get_args(Scope)],
        "member_token_scopes": list(MEMBER_TOKEN_SCOPES),
        "member_token_limits": {
            "live": int(settings.member_token_limit),
            "default_days": int(settings.member_token_default_days),
            "max_days": int(settings.member_token_max_days),
        },
        "editor_decisions": bool(settings.editor_decisions),
    }


def token_scopes() -> frozenset[str]:
    """Scopes an API token may hold; administration scopes stay with user accounts."""
    blocked = {"credentials:admin", "users:admin"}
    return frozenset(scope for scope in SCOPES if scope not in blocked)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def stored_scopes(raw: str) -> list[str]:
    """The scopes a token row holds: the names in its JSON list; anything else holds none."""
    try:
        parsed: object = json.loads(raw)
    except ValueError:
        return []
    if not _is_list(parsed):
        return []
    return [scope for scope in parsed if isinstance(scope, str)]
