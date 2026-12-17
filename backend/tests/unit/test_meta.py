"""What ``GET /api/v1/meta`` answers to whom (``app/services/meta.py``): the route calls
``meta_data`` with the request's actor, so the rule is held here without the application."""

from __future__ import annotations

import pytest

from app.core.context import ROLE_ADMIN, ROLE_MEMBER, ActorContext
from app.services.attachments import ALLOWED_TYPES, attachment_rules
from app.services.auth_tokens_scopes import GrantVocabulary
from app.services.meta import meta_data

ADMIN = ActorContext(actor_id="user-ada", actor_type="user", actor_name="Ada", role=ROLE_ADMIN)
MEMBER = ActorContext(actor_id="user-bo", actor_type="user", actor_name="Bo", role=ROLE_MEMBER)
# A key is its own agent actor, an administrator's own key too: it is never an administrator.
KEY = ActorContext(
    actor_id="agent-key",
    actor_type="agent",
    actor_name="Ada's key",
    scopes=frozenset({"boards:read", "boards:admin"}),
    credential_id="cred-1",
)
VOCABULARY: GrantVocabulary = {
    "scopes": ["boards:read"],
    "token_scopes": ["boards:read"],
    "member_token_scopes": ["boards:read"],
    "member_token_limits": {"live": 5, "default_days": 30, "max_days": 90},
    "editor_decisions": False,
}
RULES = attachment_rules(8 * 1024 * 1024)
STATUS = {"registry_head": "0042_reg", "board_head": "0099_board", "board_revisions": 99}


class Status:
    """The migrations' status, counting the calls."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> dict[str, str | int]:
        self.calls += 1
        return dict(STATUS)


def test_an_administrator_is_told_the_schema_revisions() -> None:
    status = Status()
    data = meta_data(
        ADMIN,
        vocabulary=VOCABULARY,
        fts5=True,
        migrations=status,
        bootstrap_file=False,
        attachments=RULES,
    )
    assert data["migrations"] == STATUS
    assert data["bootstrap_password_file_present"] is False
    assert status.calls == 1


@pytest.mark.parametrize("actor", [MEMBER, KEY], ids=["member", "key"])
def test_a_member_and_a_key_are_not_told_the_schema_revisions(actor: ActorContext) -> None:
    status = Status()
    data = meta_data(
        actor,
        vocabulary=VOCABULARY,
        fts5=True,
        migrations=status,
        bootstrap_file=None,
        attachments=RULES,
    )
    assert "migrations" not in data
    assert "bootstrap_password_file_present" not in data
    assert status.calls == 0
    # Everything a caller needs to work is still there.
    assert data["api_version"] == "v1"
    assert data["scopes"] == ["boards:read"]
    assert data["can_issue_tokens"] is actor.is_user
    assert data["features"] == {
        "webmcp": "client-side capability detection",
        "fts5": True,
        "idempotency": True,
        "optimistic_concurrency": True,
    }


def test_every_caller_is_told_the_attachment_limit_and_allowlist_the_server_applies() -> None:
    """The per-file limit is the configured one (``TRALALA_ATTACHMENT_MAX_BYTES``) and the
    allowlist is the service's own, so the browser checks what the server checks."""
    raised = attachment_rules(20 * 1024 * 1024)
    data = meta_data(
        KEY,
        vocabulary=VOCABULARY,
        fts5=True,
        migrations=Status(),
        bootstrap_file=None,
        attachments=raised,
    )
    assert data["attachments"] == {"max_bytes": 20 * 1024 * 1024, "types": ALLOWED_TYPES}
    assert list(raised["types"]) == list(ALLOWED_TYPES)
