"""AuthService's rules on an in-memory registry: sign-in, sessions, accounts, invitations, tokens.

The service runs its real code; only the repositories, the unit of work, the clock, the id source
and the password hashing are replaced (tokens, session values and CSRF values stay real). The
password hash is a readable stand-in so a test can say which password a person has without paying
for scrypt; one test proves the defaults are the real primitives.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core import security
from app.core.config import Settings
from app.core.context import (
    DECIDE_SCOPE,
    MEMBER_TOKEN_SCOPES,
    ActorContext,
    EditorDecision,
    scopes_for_role,
)
from app.core.errors import Conflict, Forbidden, NotFound, Unauthorized, ValidationFailure
from app.core.security import (
    BOOTSTRAP_PASSWORD_FILE_NAME,
    create_session_value,
    hash_token,
    read_session_value,
)
from app.repositories.registry import RegistryUnitOfWork
from app.schemas.auth import CredentialCreate, CredentialScopeUpdate, PreferencesUpdate
from app.services.auth import AuthService, stored_scopes
from tests.unit.fakes.data_files import FakeBootstrapPasswordFile
from tests.unit.fakes.registry import (
    CREATED,
    FakeRegistryUnitOfWork,
    RegistryState,
    actor_row,
    credential_row,
    invite_row,
    registry_unit_of_work,
    session_row,
    sign_in_row,
)
from tests.unit.log_lines import events, lines

# A clock with a fraction of a second: stored times are whole seconds, truncated.
NOW = datetime(2026, 11, 3, 10, 0, 0, 700_000, tzinfo=UTC)
NOW_TEXT = "2026-11-03T10:00:00Z"
EARLIER = "2026-11-02T08:00:00Z"
LATER = "2026-12-01T00:00:00Z"

ADMIN_ID = "admin-1"
MEMBER_ID = "member-1"
ADMIN_PASSWORD = "ada-lovelace-1815"
MEMBER_PASSWORD = "bob-the-builder-9"
ADMIN = ActorContext(
    actor_id=ADMIN_ID,
    actor_type="user",
    actor_name="Ada",
    scopes=scopes_for_role("admin"),
    role="admin",
)
MEMBER = ActorContext(
    actor_id=MEMBER_ID,
    actor_type="user",
    actor_name="Bob",
    scopes=scopes_for_role("member"),
    role="member",
)
AGENT = ActorContext(
    actor_id="agent-1", actor_type="agent", actor_name="Robot", scopes=frozenset({"boards:read"})
)


def unit_of_work_is_what_auth_service_needs(state: RegistryState) -> RegistryUnitOfWork:
    """Never called: pyright proves the fake unit of work fits the Protocol AuthService takes."""
    return registry_unit_of_work(state)


def hashed(password: str) -> str:
    return f"hashed:{password}"


class Ids:
    """new-1, new-2, ... in call order."""

    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"new-{self.issued}"


@dataclass(slots=True)
class Verifier:
    """The stand-in for ``verify_password``, remembering what it was asked to compare."""

    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def __call__(self, password: str, stored: str) -> bool:
        self.calls.append((password, stored))
        return stored == hashed(password)


@dataclass(slots=True)
class Registry:
    state: RegistryState
    store: FakeRegistryUnitOfWork
    service: AuthService
    verifier: Verifier
    bootstrap_file: FakeBootstrapPasswordFile

    def session_value(self, session_id: str) -> str:
        value, _ = create_session_value(self.service.secret_key, session_id, 3600)
        return value

    def live_sessions(self, actor_id: str) -> list[str]:
        return [
            row.id
            for row in self.state.sessions.values()
            if row.actor_id == actor_id and row.revoked_at is None
        ]


def make_registry(settings: Settings, *, clock: datetime = NOW) -> Registry:
    """Ada (administrator) and Bob (member), each with a password and no session or token."""
    state = RegistryState()
    for actor_id, name, role, password in (
        (ADMIN_ID, "Ada", "admin", ADMIN_PASSWORD),
        (MEMBER_ID, "Bob", "member", MEMBER_PASSWORD),
    ):
        state.actors[actor_id] = actor_row(actor_id, name=name)
        state.sign_ins[actor_id] = sign_in_row(actor_id, password_hash=hashed(password), role=role)
    store = FakeRegistryUnitOfWork(state)
    verifier = Verifier()
    bootstrap_file = FakeBootstrapPasswordFile()
    service = AuthService(
        settings,
        store,
        bootstrap_password_file=bootstrap_file,
        clock=lambda: clock,
        new_id=Ids(),
        password_hasher=hashed,
        password_verifier=verifier,
    )
    return Registry(state, store, service, verifier, bootstrap_file)


@pytest.fixture
def registry(settings: Settings) -> Registry:
    return make_registry(settings)


def add_token(
    registry: Registry,
    credential_id: str,
    *,
    owner: str | None = MEMBER_ID,
    revoked_at: str | None = None,
    expires_at: str | None = None,
    scopes: str = '["boards:read", "cards:read"]',
    disabled: bool = False,
) -> str:
    """A token row and its agent actor; returns the raw token."""
    token = f"trl_{credential_id}"
    agent_id = f"agent-{credential_id}"
    registry.state.actors[agent_id] = actor_row(
        agent_id,
        type_="agent",
        name=f"Agent {credential_id}",
        disabled_at=EARLIER if disabled else None,
    )
    registry.state.credentials[credential_id] = credential_row(
        credential_id,
        agent_id,
        token_hash=hash_token(token),
        scopes=scopes,
        owner_actor_id=owner,
        revoked_at=revoked_at,
        expires_at=expires_at,
    )
    return token


# --- the defaults ------------------------------------------------------------------------------


def test_the_service_hashes_with_the_real_primitives_unless_told_otherwise(
    settings: Settings, tmp_path: Path
) -> None:
    configured = settings.model_copy(update={"data_dir": tmp_path})
    state = RegistryState()
    service = AuthService(
        configured,
        FakeRegistryUnitOfWork(state),
        bootstrap_password_file=FakeBootstrapPasswordFile(),
    )
    service.bootstrap_admin()  # the shipped placeholder: a generated password, hashed for real

    (sign_in,) = state.sign_ins.values()
    password = (tmp_path / BOOTSTRAP_PASSWORD_FILE_NAME).read_text(encoding="utf-8").strip()
    assert sign_in.password_hash.startswith("scrypt$")
    assert security.verify_password(password, sign_in.password_hash)
    assert service.login(configured.bootstrap_username, password)["actor"]["role"] == "admin"


# --- first start ---------------------------------------------------------------------------------


def test_bootstrap_does_nothing_once_a_person_exists(registry: Registry) -> None:
    before = dict(registry.state.actors)

    registry.service.bootstrap_admin()

    assert registry.state.actors == before
    assert registry.store.commits == 0


def test_bootstrap_creates_the_configured_administrator_without_a_password_file(
    settings: Settings, tmp_path: Path
) -> None:
    configured = settings.model_copy(
        update={
            "data_dir": tmp_path,
            "bootstrap_username": "root",
            "bootstrap_password": "a-chosen-strong-password",
        }
    )
    registry = make_registry(configured)
    registry.state.actors.clear()
    registry.state.sign_ins.clear()

    registry.service.bootstrap_admin()

    (actor,) = registry.state.actors.values()
    assert (actor.name, actor.type, actor.created_at, actor.disabled_at) == (
        "root",
        "user",
        NOW_TEXT,
        None,
    )
    assert registry.state.sign_ins[actor.id] == sign_in_row(
        actor.id, password_hash=hashed("a-chosen-strong-password"), role="admin"
    ).__replace__(updated_at=NOW_TEXT)
    assert not (tmp_path / BOOTSTRAP_PASSWORD_FILE_NAME).exists()
    assert registry.store.commits == 1


@pytest.mark.parametrize("placeholder", ["admin", "  Password ", "tralala-dev-1", ""])
def test_bootstrap_replaces_a_placeholder_password_and_writes_it_once(
    settings: Settings, tmp_path: Path, placeholder: str
) -> None:
    configured = settings.model_copy(
        update={"data_dir": tmp_path, "bootstrap_password": placeholder}
    )
    registry = make_registry(configured)
    registry.state.actors.clear()
    registry.state.sign_ins.clear()

    registry.service.bootstrap_admin()

    written = (tmp_path / BOOTSTRAP_PASSWORD_FILE_NAME).read_text(encoding="utf-8")
    password = written.removesuffix("\n")
    assert written.endswith("\n")
    assert len(password) >= 20
    assert password.strip().lower() != placeholder.strip().lower()
    (sign_in,) = registry.state.sign_ins.values()
    assert sign_in.password_hash == hashed(password)


def test_startup_purges_expired_and_revoked_sessions_and_keeps_live_ones(
    registry: Registry,
) -> None:
    for session_id, expires_at, revoked_at in (
        ("expired", EARLIER, None),
        ("revoked", LATER, EARLIER),
        ("live", LATER, None),
        ("ends-now", NOW_TEXT, None),
    ):
        registry.state.sessions[session_id] = session_row(
            session_id,
            ADMIN_ID,
            token_hash=f"digest-{session_id}",
            expires_at=expires_at,
            revoked_at=revoked_at,
        )

    assert registry.service.purge_expired_sessions() == 2

    assert set(registry.state.sessions) == {"live", "ends-now"}


# --- signing in ----------------------------------------------------------------------------------


def test_login_opens_a_session_and_returns_the_person_with_their_scopes(
    registry: Registry,
) -> None:
    registry.state.sign_ins[MEMBER_ID] = registry.state.sign_ins[MEMBER_ID].__replace__(
        theme_mode="dark", theme_kit="classic"
    )

    result = registry.service.login("Bob", MEMBER_PASSWORD)

    assert result["actor"] == {
        "id": MEMBER_ID,
        "type": "user",
        "name": "Bob",
        "role": "member",
        "scopes": sorted(scopes_for_role("member")),
        "preferences": {"theme_mode": "dark", "theme_kit": "classic"},
    }
    ttl = registry.service.settings.session_ttl_seconds
    assert result["expires_at"] == (NOW + timedelta(seconds=ttl)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert result["csrf_token"]
    parsed = read_session_value(registry.service.secret_key, result["session"])
    assert parsed is not None
    (session,) = registry.state.sessions.values()
    assert session == session_row(
        "new-1",
        MEMBER_ID,
        token_hash=hash_token(parsed[0]),
        expires_at=result["expires_at"],
        last_seen_at=NOW_TEXT,
    ).__replace__(created_at=NOW_TEXT)


def test_a_wrong_password_opens_no_session(registry: Registry) -> None:
    with pytest.raises(Unauthorized) as refused:
        registry.service.login("Bob", ADMIN_PASSWORD)

    assert refused.value.code == "invalid_credentials"
    assert registry.state.sessions == {}


def test_an_unknown_name_is_refused_after_the_same_hashing_work(registry: Registry) -> None:
    with pytest.raises(Unauthorized) as refused:
        registry.service.login("Nobody", MEMBER_PASSWORD)

    assert refused.value.code == "invalid_credentials"
    ((password, stored),) = registry.verifier.calls
    assert password == MEMBER_PASSWORD
    assert stored.startswith("scrypt$")  # the dummy hash: the work does not reveal the name


def test_a_disabled_person_cannot_sign_in(registry: Registry) -> None:
    registry.state.actors[MEMBER_ID] = registry.state.actors[MEMBER_ID].__replace__(
        disabled_at=EARLIER
    )

    with pytest.raises(Unauthorized) as refused:
        registry.service.login("Bob", MEMBER_PASSWORD)

    assert refused.value.code == "invalid_credentials"


def test_logout_revokes_the_session_once(registry: Registry) -> None:
    value = registry.service.login("Bob", MEMBER_PASSWORD)["session"]

    assert registry.service.logout(value) is True
    assert registry.service.logout(value) is False
    (session,) = registry.state.sessions.values()
    assert session.revoked_at == NOW_TEXT


@pytest.mark.parametrize("value", [None, "", "not-a-session-value", "a.b.c"])
def test_logout_without_a_valid_session_value_changes_nothing(
    registry: Registry, value: str | None
) -> None:
    assert registry.service.logout(value) is False
    assert registry.store.commits == 0


# --- sessions ------------------------------------------------------------------------------------


def _session(
    registry: Registry,
    *,
    token_hash: str = "",
    expires_at: str = LATER,
    last_seen_at: str = CREATED,
    revoked_at: str | None = None,
) -> str:
    """Bob's session ``s-1``; returns its signed cookie value."""
    registry.state.sessions["s-1"] = session_row(
        "s-1",
        MEMBER_ID,
        token_hash=token_hash or hash_token("raw-s-1"),
        expires_at=expires_at,
        last_seen_at=last_seen_at,
        revoked_at=revoked_at,
    )
    return registry.session_value("raw-s-1")


def test_a_live_session_is_the_person_with_their_role_and_scopes(registry: Registry) -> None:
    actor = registry.service.actor_from_session(_session(registry))

    assert actor == ActorContext(
        actor_id=MEMBER_ID,
        actor_type="user",
        actor_name="Bob",
        scopes=scopes_for_role("member"),
        role="member",
        session_id="s-1",
    )
    assert registry.state.sessions["s-1"].last_seen_at == NOW_TEXT


def test_a_session_seen_recently_is_not_written_again(registry: Registry) -> None:
    recently = (NOW - timedelta(seconds=299)).strftime("%Y-%m-%dT%H:%M:%SZ")
    a_while_ago = (NOW - timedelta(seconds=301)).strftime("%Y-%m-%dT%H:%M:%SZ")

    registry.service.actor_from_session(_session(registry, last_seen_at=recently))
    assert registry.state.sessions["s-1"].last_seen_at == recently

    registry.service.actor_from_session(_session(registry, last_seen_at=a_while_ago))
    assert registry.state.sessions["s-1"].last_seen_at == NOW_TEXT


@pytest.mark.parametrize(
    ("revoked_at", "expires_at", "token_hash"),
    [(EARLIER, LATER, ""), (None, EARLIER, ""), (None, LATER, "another-digest")],
)
def test_a_revoked_expired_or_unknown_session_is_refused(
    registry: Registry, revoked_at: str | None, expires_at: str, token_hash: str
) -> None:
    value = _session(
        registry, revoked_at=revoked_at, expires_at=expires_at, token_hash=token_hash
    )

    with pytest.raises(Unauthorized) as refused:
        registry.service.actor_from_session(value)

    assert refused.value.code == "invalid_session"
    assert registry.store.commits == 0


def test_the_session_of_a_disabled_person_is_refused(registry: Registry) -> None:
    value = _session(registry)
    registry.state.actors[MEMBER_ID] = registry.state.actors[MEMBER_ID].__replace__(
        disabled_at=EARLIER
    )

    with pytest.raises(Unauthorized) as refused:
        registry.service.actor_from_session(value)

    assert refused.value.code == "invalid_session"


def test_a_session_value_signed_by_another_installation_is_refused(registry: Registry) -> None:
    _session(registry)
    forged, _ = create_session_value("another-installation-secret-" + "x" * 24, "raw-s-1", 3600)

    with pytest.raises(Unauthorized) as refused:
        registry.service.actor_from_session(forged)

    assert refused.value.code == "invalid_session"


# --- API tokens as identity ----------------------------------------------------------------------


def test_a_live_token_is_its_agent_with_the_stored_scopes_and_records_its_use(
    registry: Registry,
) -> None:
    token = add_token(registry, "t-1", expires_at=LATER)

    actor = registry.service.actor_from_token(token)

    assert actor == ActorContext(
        actor_id="agent-t-1",
        actor_type="agent",
        actor_name="Agent t-1",
        scopes=frozenset({"boards:read", "cards:read"}),
        credential_id="t-1",
    )
    assert registry.state.credentials["t-1"].last_used_at == NOW_TEXT


def test_a_token_without_expiry_stays_valid(registry: Registry) -> None:
    token = add_token(registry, "t-1", expires_at=None)

    assert registry.service.actor_from_token(token).actor_id == "agent-t-1"


@pytest.mark.parametrize(
    ("revoked_at", "expires_at", "disabled", "code"),
    [
        (EARLIER, LATER, False, "token_revoked"),
        (None, LATER, True, "token_revoked"),
        (None, EARLIER, False, "token_expired"),
    ],
)
def test_a_revoked_disabled_or_expired_token_is_refused(
    registry: Registry, revoked_at: str | None, expires_at: str, disabled: bool, code: str
) -> None:
    token = add_token(
        registry, "t-1", revoked_at=revoked_at, expires_at=expires_at, disabled=disabled
    )

    with pytest.raises(Unauthorized) as refused:
        registry.service.actor_from_token(token)

    assert refused.value.code == code
    assert registry.state.credentials["t-1"].last_used_at is None


def test_an_unknown_token_is_refused(registry: Registry) -> None:
    add_token(registry, "t-1")

    with pytest.raises(Unauthorized) as refused:
        registry.service.actor_from_token("trl_guessed")

    assert refused.value.code == "invalid_token"


@pytest.mark.parametrize(
    ("raw", "scopes"),
    [
        ('["boards:read", "cards:write"]', ["boards:read", "cards:write"]),
        ("[]", []),
        ('["boards:read", 7, null]', ["boards:read"]),
        ('{"users:admin": true}', []),
        ('"boards:read"', []),
        ("not json", []),
    ],
)
def test_a_token_holds_only_the_names_in_its_stored_list(raw: str, scopes: list[str]) -> None:
    assert stored_scopes(raw) == scopes


# --- preferences ---------------------------------------------------------------------------------


def test_an_agent_has_no_preferences_and_cannot_set_any(registry: Registry) -> None:
    assert registry.service.preferences(AGENT) == {"theme_mode": None, "theme_kit": None}
    with pytest.raises(Forbidden):
        registry.service.update_preferences(AGENT, PreferencesUpdate(theme_mode="dark"))


def test_preferences_change_only_the_fields_sent_and_null_clears_one(registry: Registry) -> None:
    registry.state.sign_ins[MEMBER_ID] = registry.state.sign_ins[MEMBER_ID].__replace__(
        theme_mode="light", theme_kit="classic"
    )

    changed = registry.service.update_preferences(MEMBER, PreferencesUpdate(theme_mode="dark"))
    assert changed == {"theme_mode": "dark", "theme_kit": "classic"}

    cleared = registry.service.update_preferences(
        MEMBER, PreferencesUpdate.model_validate({"theme_kit": None})
    )
    assert cleared == {"theme_mode": "dark", "theme_kit": None}
    assert registry.service.preferences(MEMBER) == cleared
    assert registry.state.sign_ins[MEMBER_ID].updated_at == NOW_TEXT


# --- passwords -----------------------------------------------------------------------------------


def test_changing_a_password_revokes_every_session_of_the_person(registry: Registry) -> None:
    registry.service.login("Bob", MEMBER_PASSWORD)
    registry.service.login("Bob", MEMBER_PASSWORD)
    registry.service.login("Ada", ADMIN_PASSWORD)

    result = registry.service.change_password(MEMBER, MEMBER_PASSWORD, "a-brand-new-secret")

    assert result == {"changed": True, "revoked_sessions": 2}
    assert registry.state.sign_ins[MEMBER_ID].password_hash == hashed("a-brand-new-secret")
    assert registry.live_sessions(MEMBER_ID) == []
    assert len(registry.live_sessions(ADMIN_ID)) == 1


def test_a_password_change_needs_the_current_password_and_a_person(registry: Registry) -> None:
    # Neither is a 401: the caller is authenticated, and a client ends its session on a 401 (a
    # mistyped current password used to sign the browser tab out).
    registry.service.login("Bob", MEMBER_PASSWORD)
    with pytest.raises(ValidationFailure) as wrong:
        registry.service.change_password(MEMBER, "not-my-password", "a-brand-new-secret")
    assert (wrong.value.status_code, wrong.value.code) == (422, "invalid_credentials")
    assert wrong.value.message == "Current password is incorrect"
    assert len(registry.live_sessions(MEMBER_ID)) == 1

    with pytest.raises(Forbidden) as token:
        registry.service.change_password(AGENT, "x", "a-brand-new-secret")
    assert (token.value.status_code, token.value.code) == (403, "forbidden")

    ghost = ActorContext(actor_id="gone", actor_type="user", actor_name="Gone")
    with pytest.raises(Unauthorized) as missing:
        registry.service.change_password(ghost, "x", "a-brand-new-secret")
    assert missing.value.message == "Account not found"
    assert registry.state.sign_ins[MEMBER_ID].password_hash == hashed(MEMBER_PASSWORD)


@pytest.mark.parametrize("weak", ["short", "password", "Bob"])
def test_a_new_password_follows_the_policy(registry: Registry, weak: str) -> None:
    with pytest.raises(ValidationFailure):
        registry.service.change_password(MEMBER, MEMBER_PASSWORD, weak)
    with pytest.raises(ValidationFailure):
        registry.service.reset_password(ADMIN, MEMBER_ID, weak)

    assert registry.state.sign_ins[MEMBER_ID].password_hash == hashed(MEMBER_PASSWORD)


def test_an_administrator_resets_a_password_and_the_sessions_go(registry: Registry) -> None:
    registry.service.login("Bob", MEMBER_PASSWORD)

    result = registry.service.reset_password(ADMIN, MEMBER_ID, "set-by-the-admin-1")

    assert result == {"id": MEMBER_ID, "revoked_sessions": 1}
    assert registry.state.sign_ins[MEMBER_ID].password_hash == hashed("set-by-the-admin-1")
    with pytest.raises(NotFound):
        registry.service.reset_password(ADMIN, "nobody", "set-by-the-admin-1")
    with pytest.raises(Forbidden):
        registry.service.reset_password(MEMBER, ADMIN_ID, "set-by-the-admin-1")


# --- an administrator recovered from the server's command line -----------------------------------


def test_the_command_line_gives_an_administrator_a_new_password_and_ends_its_sessions(
    registry: Registry, caplog: pytest.LogCaptureFixture
) -> None:
    registry.service.login("Ada", ADMIN_PASSWORD)
    token = add_token(registry, "ada-key", owner=ADMIN_ID)

    with caplog.at_level(logging.WARNING, logger="tralala.registry"):
        result = registry.service.recover_admin("Ada", "from-the-command-line-1")

    assert result == {"id": ADMIN_ID, "name": "Ada", "revoked_sessions": 1}
    assert registry.state.sign_ins[ADMIN_ID].password_hash == hashed("from-the-command-line-1")
    assert registry.state.sign_ins[ADMIN_ID].updated_at == NOW_TEXT
    # The line names the account and never the password.
    assert events(caplog.records) == [
        {"event": "admin_password_recovered", "actor_id": ADMIN_ID, "revoked_sessions": 1}
    ]
    # Bob keeps his password, and the key Ada issued still works.
    assert registry.state.sign_ins[MEMBER_ID].password_hash == hashed(MEMBER_PASSWORD)
    assert registry.service.actor_from_token(token).actor_id == "agent-ada-key"


def test_the_command_line_recovers_only_an_enabled_administrator(registry: Registry) -> None:
    with pytest.raises(NotFound):
        registry.service.recover_admin("nobody", "from-the-command-line-1")
    with pytest.raises(Forbidden) as refused:
        registry.service.recover_admin("Bob", "from-the-command-line-1")
    assert refused.value.code == "not_an_administrator"
    registry.state.actors[ADMIN_ID] = actor_row(ADMIN_ID, name="Ada", disabled_at=EARLIER)
    with pytest.raises(NotFound):
        registry.service.recover_admin("Ada", "from-the-command-line-1")

    assert registry.state.sign_ins[ADMIN_ID].password_hash == hashed(ADMIN_PASSWORD)
    assert registry.state.sign_ins[MEMBER_ID].password_hash == hashed(MEMBER_PASSWORD)


@pytest.mark.parametrize("weak", ["short", "password"])
def test_the_command_line_keeps_the_password_policy(registry: Registry, weak: str) -> None:
    with pytest.raises(ValidationFailure):
        registry.service.recover_admin("Ada", weak)

    assert registry.state.sign_ins[ADMIN_ID].password_hash == hashed(ADMIN_PASSWORD)


def test_the_command_line_never_sets_the_user_name_as_the_password(registry: Registry) -> None:
    registry.state.actors[ADMIN_ID] = actor_row(ADMIN_ID, name="administrator")

    with pytest.raises(ValidationFailure, match="must not be the username"):
        registry.service.recover_admin("administrator", "Administrator")

    assert registry.state.sign_ins[ADMIN_ID].password_hash == hashed(ADMIN_PASSWORD)


def test_the_command_line_is_told_the_enabled_administrators(registry: Registry) -> None:
    assert registry.service.enabled_administrators() == ["Ada"]

    registry.state.actors["admin-2"] = actor_row("admin-2", name="Grace")
    registry.state.sign_ins["admin-2"] = sign_in_row(
        "admin-2", password_hash=hashed("grace-hopper-1906"), role="admin"
    )
    registry.state.actors[ADMIN_ID] = actor_row(ADMIN_ID, name="Ada", disabled_at=EARLIER)

    assert registry.service.enabled_administrators() == ["Grace"]


def test_recovering_the_bootstrap_account_removes_its_generated_password_file(
    settings: Settings,
) -> None:
    registry = bootstrap_registry(settings)

    registry.service.recover_admin("Ada", "from-the-command-line-1")

    assert not registry.bootstrap_file.exists


def test_building_the_service_resolves_no_session_secret(
    settings: Settings, tmp_path: Path
) -> None:
    """The secret is resolved when first asked for, so the server's command line, which signs
    no session, never writes a secret file into the data directory."""
    unset = settings.model_copy(update={"data_dir": tmp_path / "data", "secret_key": ""})

    service = AuthService(
        unset,
        FakeRegistryUnitOfWork(RegistryState()),
        bootstrap_password_file=FakeBootstrapPasswordFile(),
    )

    assert not (tmp_path / "data").exists()
    assert len(service.secret_key) >= security.MIN_SECRET_LENGTH
    assert (tmp_path / "data" / security.SECRET_FILE_NAME).exists()


# --- the generated bootstrap password ------------------------------------------------------------


def bootstrap_registry(settings: Settings, *, file_present: bool = True) -> Registry:
    """Ada is the account the first start created, and its generated password file is on disk."""
    registry = make_registry(settings.model_copy(update={"bootstrap_username": "Ada"}))
    registry.bootstrap_file.exists = file_present
    return registry


def test_the_bootstrap_account_changing_its_password_removes_the_generated_file(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    registry = bootstrap_registry(settings)

    with caplog.at_level(logging.INFO, logger="tralala.registry"):
        result = registry.service.change_password(ADMIN, ADMIN_PASSWORD, "a-brand-new-secret")

    assert result == {"changed": True, "revoked_sessions": 0}
    assert not registry.bootstrap_file.exists
    assert registry.service.bootstrap_password_file_present(ADMIN) is False
    assert events(caplog.records) == [
        {"event": "bootstrap_password_file_removed", "actor_id": ADMIN_ID}
    ]
    written = json.dumps(lines(caplog.records))
    assert ADMIN_PASSWORD not in written
    assert "a-brand-new-secret" not in written


@pytest.mark.parametrize(
    ("bootstrap_username", "actor", "password"),
    [("Ada", MEMBER, MEMBER_PASSWORD), ("admin", ADMIN, ADMIN_PASSWORD)],
    ids=["a member", "an administrator the first start did not create"],
)
def test_another_account_changing_its_password_leaves_the_file(
    settings: Settings, bootstrap_username: str, actor: ActorContext, password: str
) -> None:
    registry = make_registry(settings.model_copy(update={"bootstrap_username": bootstrap_username}))
    registry.bootstrap_file.exists = True

    registry.service.change_password(actor, password, "a-brand-new-secret")

    assert registry.bootstrap_file.exists
    assert registry.bootstrap_file.removals == 0


def test_a_bootstrap_password_file_that_is_already_gone_is_fine(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    registry = bootstrap_registry(settings, file_present=False)

    with caplog.at_level(logging.INFO, logger="tralala.registry"):
        result = registry.service.change_password(ADMIN, ADMIN_PASSWORD, "a-brand-new-secret")

    assert result == {"changed": True, "revoked_sessions": 0}
    assert registry.bootstrap_file.removals == 1
    assert caplog.records == []


def test_a_file_the_host_will_not_release_leaves_the_new_password_in_place(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    registry = bootstrap_registry(settings)
    registry.bootstrap_file.refusal = PermissionError("held open by another program")

    with caplog.at_level(logging.INFO, logger="tralala.registry"):
        result = registry.service.change_password(ADMIN, ADMIN_PASSWORD, "a-brand-new-secret")

    assert result == {"changed": True, "revoked_sessions": 0}
    assert registry.state.sign_ins[ADMIN_ID].password_hash == hashed("a-brand-new-secret")
    assert registry.service.bootstrap_password_file_present(ADMIN) is True
    assert events(caplog.records) == [
        {
            "event": "bootstrap_password_file_not_removed",
            "actor_id": ADMIN_ID,
            "error_type": "PermissionError",
        }
    ]


def test_a_refused_password_change_keeps_the_file(settings: Settings) -> None:
    registry = bootstrap_registry(settings)

    with pytest.raises(ValidationFailure):
        registry.service.change_password(ADMIN, "not-my-password", "a-brand-new-secret")
    with pytest.raises(ValidationFailure):
        registry.service.change_password(ADMIN, ADMIN_PASSWORD, "short")

    assert registry.bootstrap_file.exists
    assert registry.bootstrap_file.removals == 0


@pytest.mark.parametrize("present", [True, False])
def test_only_an_administrator_is_told_whether_the_file_is_there(
    settings: Settings, present: bool
) -> None:
    registry = bootstrap_registry(settings, file_present=present)
    admins_token = AGENT.__replace__(scopes=scopes_for_role("admin"), role="admin")

    assert registry.service.bootstrap_password_file_present(ADMIN) is present
    assert registry.service.bootstrap_password_file_present(MEMBER) is None
    assert registry.service.bootstrap_password_file_present(admins_token) is None


# --- accounts ------------------------------------------------------------------------------------


def test_the_user_list_shows_each_persons_live_agent_access(registry: Registry) -> None:
    registry.state.actors["carol"] = actor_row(
        "carol", name="Carol", created_at="2026-10-01T00:00:00Z", disabled_at=EARLIER
    )
    registry.state.sign_ins["carol"] = sign_in_row("carol")
    add_token(registry, "t-1")
    add_token(registry, "t-2", revoked_at=EARLIER)
    registry.state.credentials["t-1"] = registry.state.credentials["t-1"].__replace__(
        last_used_at=EARLIER
    )
    add_token(registry, "t-3")

    entries = registry.service.list_users(ADMIN)

    assert [entry["name"] for entry in entries] == ["Carol", "Ada", "Bob"]
    carol, ada, bob = entries
    assert list(bob) == [
        "id",
        "name",
        "created_at",
        "disabled_at",
        "role",
        "updated_at",
        "disabled",
        "agent_access_count",
        "agent_access_last_used_at",
    ]
    assert (bob["agent_access_count"], bob["agent_access_last_used_at"]) == (2, EARLIER)
    assert (ada["agent_access_count"], ada["agent_access_last_used_at"]) == (0, None)
    assert (carol["disabled"], carol["disabled_at"], ada["disabled"]) == (True, EARLIER, False)
    with pytest.raises(Forbidden):
        registry.service.list_users(MEMBER)


def test_an_administrator_creates_a_person(registry: Registry) -> None:
    created = registry.service.create_user(
        ADMIN, name="Carol", password="carols-own-secret", role="member"
    )

    assert created == {
        "id": "new-1",
        "name": "Carol",
        "role": "member",
        "created_at": NOW_TEXT,
        "disabled": False,
    }
    assert registry.state.actors["new-1"] == actor_row("new-1", name="Carol", created_at=NOW_TEXT)
    assert registry.state.sign_ins["new-1"] == sign_in_row(
        "new-1", password_hash=hashed("carols-own-secret")
    ).__replace__(updated_at=NOW_TEXT)


def test_creating_a_person_checks_scope_role_password_and_name_in_that_order(
    registry: Registry,
) -> None:
    with pytest.raises(Forbidden):
        registry.service.create_user(MEMBER, name="Bob", password="x", role="owner")
    with pytest.raises(ValidationFailure) as role:
        registry.service.create_user(ADMIN, name="Bob", password="x", role="owner")
    assert role.value.details == {"allowed": ["admin", "member"]}
    with pytest.raises(ValidationFailure):
        registry.service.create_user(ADMIN, name="Bob", password="x", role="member")
    with pytest.raises(Conflict) as taken:
        registry.service.create_user(ADMIN, name="Bob", password="long-enough-1", role="member")
    assert taken.value.details == {"name": "Bob"}
    assert len(registry.state.actors) == 2


def test_the_name_of_a_disabled_person_can_be_given_again(registry: Registry) -> None:
    registry.state.actors[MEMBER_ID] = registry.state.actors[MEMBER_ID].__replace__(
        disabled_at=EARLIER
    )

    created = registry.service.create_user(
        ADMIN, name="Bob", password="long-enough-1", role="member"
    )

    assert created["name"] == "Bob"
    assert len(registry.state.actors) == 3


def test_a_name_taken_while_the_password_is_hashed_is_refused(settings: Settings) -> None:
    registry = make_registry(settings)

    def hashed_while_another_request_creates_cy(password: str) -> str:
        # The early look found no Cy; another request commits one before this one writes.
        registry.state.actors["user-x"] = actor_row("user-x", name="Cy")
        registry.state.sign_ins["user-x"] = sign_in_row("user-x")
        return hashed(password)

    service = AuthService(
        settings,
        registry.store,
        bootstrap_password_file=registry.bootstrap_file,
        clock=lambda: NOW,
        new_id=Ids(),
        password_hasher=hashed_while_another_request_creates_cy,
        password_verifier=registry.verifier,
    )

    with pytest.raises(Conflict) as taken:
        service.create_user(ADMIN, name="Cy", password="long-enough-1", role="member")

    assert taken.value.details == {"name": "Cy"}
    named_cy = [actor.id for actor in registry.state.actors.values() if actor.name == "Cy"]
    assert named_cy == ["user-x"]
    assert list(registry.state.sign_ins) == [ADMIN_ID, MEMBER_ID, "user-x"]


def test_a_disabled_person_whose_name_was_given_again_cannot_be_enabled(
    registry: Registry,
) -> None:
    registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=True)
    second = registry.service.create_user(
        ADMIN, name="Bob", password="long-enough-1", role="member"
    )

    with pytest.raises(Conflict) as taken:
        registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=False)

    assert taken.value.code == "user_name_taken"
    assert taken.value.details == {"name": "Bob"}
    assert registry.state.actors[MEMBER_ID].disabled_at is not None
    assert registry.state.actors[second["id"]].disabled_at is None

    registry.service.update_user(ADMIN, second["id"], role=None, disabled=True)
    enabled = registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=False)
    assert enabled["disabled"] is False


def test_enabling_a_person_who_is_already_enabled_changes_nothing(registry: Registry) -> None:
    enabled = registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=False)

    assert enabled["disabled"] is False
    assert registry.state.actors[MEMBER_ID].disabled_at is None


def test_two_enabled_accounts_of_one_name_sign_in_as_the_oldest(registry: Registry) -> None:
    # Rows an installation may hold from before the name was unique: the fake's own guard is
    # passed by, as an old database passed the missing one.
    registry.state.actors["user-new"] = actor_row(
        "user-new", name="Bob", created_at="2026-11-02T09:00:00Z"
    )
    registry.state.sign_ins["user-new"] = sign_in_row(
        "user-new", password_hash=hashed(MEMBER_PASSWORD)
    )
    registry.state.actors["user-old"] = actor_row(
        "user-old", name="Bob", created_at="2026-10-01T09:00:00Z"
    )
    registry.state.sign_ins["user-old"] = sign_in_row(
        "user-old", password_hash=hashed(MEMBER_PASSWORD)
    )

    registry.state.actors[MEMBER_ID] = registry.state.actors[MEMBER_ID].__replace__(
        disabled_at=EARLIER
    )

    result = registry.service.login("Bob", MEMBER_PASSWORD)

    assert result["actor"]["id"] == "user-old"


def test_the_sign_in_lookup_by_name_names_its_order() -> None:
    source = (
        Path(__file__).resolve().parents[2] / "app" / "repositories" / "sql" / "accounts.py"
    ).read_text(encoding="utf-8")
    statement = source.split("_ENABLED_USER_BY_NAME = text(", 1)[1].split("\n)\n", 1)[0]

    assert "ORDER BY a.created_at, a.id" in statement


def test_a_role_change_revokes_the_sessions_and_answers_the_account(registry: Registry) -> None:
    registry.service.login("Bob", MEMBER_PASSWORD)
    add_token(registry, "t-1")

    updated = registry.service.update_user(ADMIN, MEMBER_ID, role="admin", disabled=None)

    assert updated == {
        "id": MEMBER_ID,
        "name": "Bob",
        "role": "admin",
        "created_at": CREATED,
        "disabled": False,
        "agent_access_count": 1,
        "agent_access_last_used_at": None,
    }
    assert registry.live_sessions(MEMBER_ID) == []
    assert registry.state.credentials["t-1"].revoked_at is None


def test_disabling_a_person_revokes_their_sessions_and_everything_they_issued_at_once(
    registry: Registry,
) -> None:
    registry.service.login("Bob", MEMBER_PASSWORD)
    add_token(registry, "t-1")
    add_token(registry, "t-2")
    add_token(registry, "admins", owner=ADMIN_ID)
    commits = registry.store.commits

    updated = registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=True)

    assert (updated["disabled"], updated["agent_access_count"]) == (True, 0)
    assert registry.state.actors[MEMBER_ID].disabled_at == NOW_TEXT
    assert registry.live_sessions(MEMBER_ID) == []
    for credential_id in ("t-1", "t-2"):
        assert registry.state.credentials[credential_id].revoked_at == NOW_TEXT
        assert registry.state.actors[f"agent-{credential_id}"].disabled_at == NOW_TEXT
    assert registry.state.credentials["admins"].revoked_at is None
    assert registry.state.actors["agent-admins"].disabled_at is None
    assert registry.store.commits == commits + 1


def test_enabling_a_person_again_restores_the_account_but_not_what_was_revoked(
    registry: Registry,
) -> None:
    add_token(registry, "t-1")
    registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=True)

    updated = registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=False)

    assert updated["disabled"] is False
    assert registry.state.actors[MEMBER_ID].disabled_at is None
    assert registry.state.credentials["t-1"].revoked_at == NOW_TEXT


@pytest.mark.parametrize(
    ("role", "disabled"), [("member", None), (None, True), ("member", True)]
)
def test_the_last_enabled_administrator_stays(
    registry: Registry, role: str | None, disabled: bool | None
) -> None:
    with pytest.raises(Conflict):
        registry.service.update_user(ADMIN, ADMIN_ID, role=role, disabled=disabled)

    assert registry.state.sign_ins[ADMIN_ID].role == "admin"
    assert registry.state.actors[ADMIN_ID].disabled_at is None
    assert registry.store.rollbacks == 1


def test_an_administrator_may_step_down_when_another_one_remains(registry: Registry) -> None:
    registry.service.update_user(ADMIN, MEMBER_ID, role="admin", disabled=None)

    updated = registry.service.update_user(ADMIN, ADMIN_ID, role="member", disabled=None)

    assert updated["role"] == "member"


def test_updating_an_unknown_person_or_with_an_unknown_role_is_refused(
    registry: Registry,
) -> None:
    with pytest.raises(NotFound):
        registry.service.update_user(ADMIN, "nobody", role="owner", disabled=None)
    with pytest.raises(ValidationFailure):
        registry.service.update_user(ADMIN, MEMBER_ID, role="owner", disabled=None)
    with pytest.raises(Forbidden):
        registry.service.update_user(MEMBER, MEMBER_ID, role="admin", disabled=None)


# --- invitations ---------------------------------------------------------------------------------


def test_an_invitation_is_returned_once_and_stored_hashed(registry: Registry) -> None:
    issued = registry.service.create_invite(ADMIN, MEMBER_ID, expires_in_hours=2)

    assert issued == {
        "user_id": MEMBER_ID,
        "user_name": "Bob",
        "token": issued["token"],
        "path": f"/enrol?token={issued['token']}",
        "expires_at": "2026-11-03T12:00:00Z",
    }
    assert issued["token"].startswith("trl_")
    assert registry.state.invites["new-1"] == invite_row(
        "new-1",
        MEMBER_ID,
        token_hash=hash_token(issued["token"]),
        expires_at="2026-11-03T12:00:00Z",
        created_by_actor_id=ADMIN_ID,
    ).__replace__(created_at=NOW_TEXT)


def test_an_invitation_lasts_the_configured_hours_by_default(registry: Registry) -> None:
    hours = registry.service.settings.invite_ttl_hours

    issued = registry.service.create_invite(ADMIN, MEMBER_ID)

    expected = (NOW + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert issued["expires_at"] == expected


def test_a_new_invitation_replaces_an_unused_one_and_keeps_used_ones(registry: Registry) -> None:
    registry.state.invites["old"] = invite_row(
        "old", MEMBER_ID, token_hash="digest-old", expires_at=LATER
    )
    registry.state.invites["used"] = invite_row(
        "used", MEMBER_ID, token_hash="digest-used", expires_at=LATER, used_at=EARLIER
    )
    registry.state.invites["other"] = invite_row(
        "other", ADMIN_ID, token_hash="digest-other", expires_at=LATER
    )

    registry.service.create_invite(ADMIN, MEMBER_ID)

    assert set(registry.state.invites) == {"used", "other", "new-1"}


def test_only_an_enabled_known_person_is_invited(registry: Registry) -> None:
    with pytest.raises(NotFound):
        registry.service.create_invite(ADMIN, "nobody")
    registry.state.actors[MEMBER_ID] = registry.state.actors[MEMBER_ID].__replace__(
        disabled_at=EARLIER
    )
    with pytest.raises(Conflict) as disabled:
        registry.service.create_invite(ADMIN, MEMBER_ID)
    assert disabled.value.code == "user_disabled"
    with pytest.raises(Forbidden):
        registry.service.create_invite(MEMBER, ADMIN_ID)
    assert registry.state.invites == {}


def test_accepting_an_invitation_sets_the_password_and_signs_the_person_in(
    registry: Registry,
) -> None:
    registry.service.login("Bob", MEMBER_PASSWORD)
    token = registry.service.create_invite(ADMIN, MEMBER_ID)["token"]

    signed_in = registry.service.accept_invite(token, "chosen-on-enrolment")

    assert signed_in["actor"]["id"] == MEMBER_ID
    assert registry.state.sign_ins[MEMBER_ID].password_hash == hashed("chosen-on-enrolment")
    assert registry.state.invites["new-2"].used_at == NOW_TEXT
    # The session opened before the invitation was revoked; the new one is live.
    assert registry.live_sessions(MEMBER_ID) == [signed_in_session_id(registry)]
    with pytest.raises(Unauthorized) as again:
        registry.service.accept_invite(token, "chosen-on-enrolment")
    assert again.value.code == "invite_used"


def signed_in_session_id(registry: Registry) -> str:
    return max(registry.state.sessions)


@pytest.mark.parametrize(
    ("expires_at", "used_at", "disabled_at", "code"),
    [
        (EARLIER, None, None, "invite_expired"),
        (LATER, EARLIER, None, "invite_used"),
        (LATER, None, EARLIER, "user_disabled"),
    ],
)
def test_an_expired_used_or_disabled_invitation_is_refused(
    registry: Registry,
    expires_at: str,
    used_at: str | None,
    disabled_at: str | None,
    code: str,
) -> None:
    registry.state.invites["i-1"] = invite_row(
        "i-1",
        MEMBER_ID,
        token_hash=hash_token("trl_invite"),
        expires_at=expires_at,
        used_at=used_at,
    )
    registry.state.actors[MEMBER_ID] = registry.state.actors[MEMBER_ID].__replace__(
        disabled_at=disabled_at
    )

    with pytest.raises(Unauthorized) as refused:
        registry.service.accept_invite("trl_invite", "chosen-on-enrolment")

    assert refused.value.code == code
    assert registry.state.sign_ins[MEMBER_ID].password_hash == hashed(MEMBER_PASSWORD)


def test_an_unknown_invitation_and_a_weak_password_are_refused(registry: Registry) -> None:
    with pytest.raises(Unauthorized) as unknown:
        registry.service.accept_invite("trl_unknown", "chosen-on-enrolment")
    assert unknown.value.code == "invite_invalid"

    token = registry.service.create_invite(ADMIN, MEMBER_ID)["token"]
    with pytest.raises(ValidationFailure):
        registry.service.accept_invite(token, "Bob")
    assert registry.state.invites["new-1"].used_at is None


# --- issuing API tokens --------------------------------------------------------------------------


def _create(scopes: list[str], days: int | None = None, name: str = "Helper") -> CredentialCreate:
    return CredentialCreate.model_validate(
        {"name": name, "scopes": scopes, "expires_in_days": days}
    )


def test_an_administrator_issues_a_token_that_is_stored_hashed_and_returned_once(
    registry: Registry,
) -> None:
    issued = registry.service.create_credential(ADMIN, _create(["boards:write"], days=10))

    assert issued == {
        "id": "new-2",
        "actor_id": "new-1",
        "owner_actor_id": ADMIN_ID,
        "name": "Helper",
        "scopes": ["boards:write"],
        "scope_version": 1,
        "created_at": NOW_TEXT,
        "expires_at": "2026-11-13T10:00:00Z",
        "revoked_at": None,
        "last_used_at": None,
        "actor_name": "Helper",
        "owner_name": "Ada",
        "token": issued["token"],
    }
    assert registry.state.actors["new-1"] == actor_row(
        "new-1", type_="agent", name="Helper", created_at=NOW_TEXT
    )
    stored = registry.state.credentials["new-2"]
    assert stored.token_hash == hash_token(issued["token"])
    assert json.loads(stored.scopes) == ["boards:write"]
    assert registry.service.actor_from_token(issued["token"]).actor_id == "new-1"


def test_an_administrators_token_expires_by_default_or_never_when_asked(
    registry: Registry,
) -> None:
    days = registry.service.settings.credential_default_ttl_days

    default = registry.service.create_credential(ADMIN, _create(["boards:read"]))
    never = registry.service.create_credential(ADMIN, _create(["boards:read"], days=0))

    expected = (NOW + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert (default["expires_at"], never["expires_at"]) == (expected, None)


def test_a_token_never_holds_an_administration_scope(registry: Registry) -> None:
    payload = CredentialCreate.model_construct(
        name="Sneaky", scopes=["boards:read", "users:admin"], expires_in_days=None
    )

    with pytest.raises(ValidationFailure) as refused:
        registry.service.create_credential(ADMIN, payload)

    assert refused.value.details == {"unknown_scopes": ["users:admin"]}
    assert registry.state.credentials == {}


def test_a_member_issues_their_own_time_boxed_access(registry: Registry) -> None:
    settings = registry.service.settings

    default = registry.service.create_credential(MEMBER, _create(["cards:write"]))
    capped = registry.service.create_credential(MEMBER, _create(["cards:write"], days=3650))

    assert default["owner_actor_id"] == MEMBER_ID
    default_end = NOW + timedelta(days=settings.member_token_default_days)
    capped_end = NOW + timedelta(days=settings.member_token_max_days)
    assert default["expires_at"] == default_end.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert capped["expires_at"] == capped_end.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_members_access_stays_within_the_member_vocabulary(registry: Registry) -> None:
    with pytest.raises(ValidationFailure) as refused:
        registry.service.create_credential(MEMBER, _create(["cards:read", "boards:write"]))

    assert refused.value.code == "forbidden_scope"
    assert refused.value.details == {
        "outside": ["boards:write"],
        "allowed": list(MEMBER_TOKEN_SCOPES),
    }


def test_a_members_access_needs_an_expiry(registry: Registry) -> None:
    with pytest.raises(ValidationFailure) as refused:
        registry.service.create_credential(MEMBER, _create(["cards:read"], days=0))

    assert refused.value.code == "expiry_required"


def test_a_member_holds_at_most_the_configured_number_of_live_accesses(
    registry: Registry,
) -> None:
    limit = registry.service.settings.member_token_limit
    for index in range(limit):
        add_token(registry, f"t-{index}")
    add_token(registry, "revoked", revoked_at=EARLIER)
    add_token(registry, "admins", owner=ADMIN_ID)

    with pytest.raises(Conflict) as refused:
        registry.service.create_credential(MEMBER, _create(["cards:read"]))

    assert refused.value.code == "agent_access_limit"
    assert refused.value.details == {"limit": limit, "live": limit}


def test_a_token_never_issues_a_token(registry: Registry) -> None:
    """A key is issued by a person: a leaked key cannot reproduce, whatever scopes it holds."""
    agent = ActorContext(
        actor_id="agent-1",
        actor_type="agent",
        actor_name="Robot",
        scopes=frozenset(MEMBER_TOKEN_SCOPES),
    )

    with pytest.raises(Forbidden) as refused:
        registry.service.create_credential(agent, _create(["cards:read"]))

    assert refused.value.code == "human_action_required"
    assert refused.value.details == {"action": "Issuing agent access", "actor_type": "agent"}
    assert registry.state.credentials == {}
    assert "new-1" not in registry.state.actors


def test_a_token_may_revoke_what_it_owns_but_never_rotate_it(registry: Registry) -> None:
    """A rotation issues a token, so it is a person's act; a revocation only removes access."""
    add_token(registry, "child", owner=AGENT.actor_id)
    add_token(registry, "bobs")

    with pytest.raises(Forbidden) as refused:
        registry.service.rotate_credential(AGENT, "child")

    assert refused.value.code == "human_action_required"
    assert refused.value.details == {"action": "Rotating agent access", "actor_type": "agent"}
    assert registry.state.credentials["child"].revoked_at is None
    with pytest.raises(NotFound):
        registry.service.revoke_credential(AGENT, "bobs")
    assert registry.service.revoke_credential(AGENT, "child") is True


# --- listing, rotating and revoking tokens -------------------------------------------------------


def test_a_member_lists_only_their_own_tokens_whatever_they_ask(registry: Registry) -> None:
    add_token(registry, "mine")
    add_token(registry, "admins", owner=ADMIN_ID)

    listed = registry.service.list_credentials(MEMBER, owner_id=ADMIN_ID)

    assert [entry["id"] for entry in listed] == ["mine"]
    assert listed[0] == {
        "id": "mine",
        "actor_id": "agent-mine",
        "owner_actor_id": MEMBER_ID,
        "actor_name": "Agent mine",
        "owner_name": "Bob",
        "name": "Token mine",
        "scope_version": 1,
        "editable_scopes": [],
        "scopes": ["boards:read", "cards:read"],
        "created_at": CREATED,
        "expires_at": None,
        "last_used_at": None,
        "revoked_at": None,
    }


def test_an_administrator_lists_every_token_newest_first_or_one_persons(
    registry: Registry,
) -> None:
    add_token(registry, "older")
    add_token(registry, "admins", owner=ADMIN_ID)
    add_token(registry, "unowned", owner=None)
    registry.state.credentials["admins"] = registry.state.credentials["admins"].__replace__(
        created_at=NOW_TEXT
    )

    everything = registry.service.list_credentials(ADMIN)
    blank = registry.service.list_credentials(ADMIN, owner_id="")
    bobs = registry.service.list_credentials(ADMIN, owner_id=MEMBER_ID)

    assert everything[0]["id"] == "admins"
    assert {entry["id"] for entry in everything} == {"older", "admins", "unowned"}
    assert blank == everything
    assert [entry["id"] for entry in bobs] == ["older"]
    assert next(e for e in everything if e["id"] == "unowned")["owner_name"] is None


def test_revoking_a_token_disables_its_agent_and_a_second_revoke_finds_nothing(
    registry: Registry,
) -> None:
    add_token(registry, "t-1")

    assert registry.service.revoke_credential(MEMBER, "t-1") is True

    assert registry.state.credentials["t-1"].revoked_at == NOW_TEXT
    assert registry.state.actors["agent-t-1"].disabled_at == NOW_TEXT
    with pytest.raises(NotFound):
        registry.service.revoke_credential(MEMBER, "t-1")


def test_a_member_cannot_tell_whether_someone_elses_token_exists(registry: Registry) -> None:
    add_token(registry, "admins", owner=ADMIN_ID)

    with pytest.raises(NotFound) as other:
        registry.service.revoke_credential(MEMBER, "admins")
    with pytest.raises(NotFound) as missing:
        registry.service.revoke_credential(MEMBER, "nothing")

    assert other.value.message == missing.value.message
    assert registry.state.credentials["admins"].revoked_at is None
    assert registry.service.revoke_credential(ADMIN, "admins") is True


def test_rotating_issues_a_successor_with_the_same_scopes_and_revokes_the_original(
    registry: Registry,
) -> None:
    add_token(registry, "t-1", scopes='["cards:read", "loops:read"]')
    registry.state.credentials["t-1"] = registry.state.credentials["t-1"].__replace__(
        name="x" * 200
    )

    issued = registry.service.rotate_credential(MEMBER, "t-1")

    assert issued["name"] == "x" * 180 + " (rotated)"
    assert issued["scopes"] == ["cards:read", "loops:read"]
    assert issued["owner_actor_id"] == MEMBER_ID
    days = registry.service.settings.member_token_default_days
    expected = (NOW + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert issued["expires_at"] == expected
    assert registry.state.credentials["t-1"].revoked_at == NOW_TEXT
    assert registry.state.actors["agent-t-1"].disabled_at == NOW_TEXT


def test_an_administrator_rotating_a_members_token_keeps_the_member_as_owner(
    registry: Registry,
) -> None:
    add_token(registry, "t-1")
    add_token(registry, "unowned", owner=None)

    rotated = registry.service.rotate_credential(ADMIN, "t-1")
    adopted = registry.service.rotate_credential(ADMIN, "unowned")

    assert (rotated["owner_actor_id"], rotated["owner_name"]) == (MEMBER_ID, "Ada")
    assert adopted["owner_actor_id"] == ADMIN_ID


def test_a_member_at_the_limit_cannot_rotate(registry: Registry) -> None:
    for index in range(registry.service.settings.member_token_limit):
        add_token(registry, f"t-{index}")

    with pytest.raises(Conflict):
        registry.service.rotate_credential(MEMBER, "t-0")

    assert registry.state.credentials["t-0"].revoked_at is None


# --- the right to decide in the editor -----------------------------------------------------------


@pytest.fixture
def deciding(settings: Settings) -> Registry:
    """The registry of an installation whose operator turned editor decisions on."""
    return make_registry(settings.model_copy(update={"editor_decisions": True}))


@pytest.mark.parametrize("person", [ADMIN, MEMBER], ids=["admin", "member"])
def test_the_right_is_refused_while_the_installation_has_it_off(
    registry: Registry, person: ActorContext
) -> None:
    with pytest.raises(ValidationFailure) as refused:
        registry.service.create_credential(person, _create(["cards:read", DECIDE_SCOPE]))

    assert refused.value.code == "editor_decisions_off"
    assert refused.value.details == {"scope": DECIDE_SCOPE, "setting": "TRALALA_EDITOR_DECISIONS"}
    assert registry.state.credentials == {}
    # Without the right the same person issues the key as before.
    issued = registry.service.create_credential(person, _create(["cards:read"]))
    assert issued["scopes"] == ["cards:read"]


def test_a_person_gives_the_right_to_any_number_of_their_own_keys(deciding: Registry) -> None:
    """A person may hold several keys, for several agents; each one has the right or not."""
    first = deciding.service.create_credential(
        MEMBER, _create(["cards:read", DECIDE_SCOPE], name="Claude Code")
    )
    second = deciding.service.create_credential(
        MEMBER, _create(["loops:read", DECIDE_SCOPE], name="Codex")
    )
    plain = deciding.service.create_credential(MEMBER, _create(["cards:read"], name="Laptop"))
    admins = deciding.service.create_credential(ADMIN, _create(["boards:read", DECIDE_SCOPE]))

    assert {first["owner_actor_id"], second["owner_actor_id"], plain["owner_actor_id"]} == {
        MEMBER_ID
    }
    assert admins["owner_actor_id"] == ADMIN_ID
    listed = {entry["name"]: entry["scopes"] for entry in deciding.service.list_credentials(MEMBER)}
    assert listed == {
        "Claude Code": ["cards:read", DECIDE_SCOPE],
        "Codex": ["loops:read", DECIDE_SCOPE],
        "Laptop": ["cards:read"],
    }
    key = deciding.service.actor_from_token(second["token"])
    assert key.has_scope(DECIDE_SCOPE) is True
    assert deciding.service.editor_decisions(key) == {
        "installation_allows": True,
        "key_has_right": True,
        "scope": DECIDE_SCOPE,
    }


def test_the_right_alone_is_no_key(deciding: Registry) -> None:
    with pytest.raises(ValidationFailure) as refused:
        deciding.service.create_credential(MEMBER, _create([DECIDE_SCOPE]))

    assert refused.value.code == "decide_needs_access"
    assert deciding.state.credentials == {}


@pytest.mark.parametrize("action", ["issue", "rotate"])
def test_a_key_never_gives_itself_the_right(deciding: Registry, action: str) -> None:
    """Whatever identity a request carries, one that came through a key issues nothing: neither
    a key acting as its agent nor a context built for the key's owner."""
    add_token(deciding, "t-1", scopes=f'["cards:read", "{DECIDE_SCOPE}"]')
    agent = ActorContext(
        actor_id="agent-t-1",
        actor_type="agent",
        actor_name="Agent t-1",
        scopes=frozenset({"cards:read", DECIDE_SCOPE}),
        credential_id="t-1",
    )
    as_owner = MEMBER.__replace__(credential_id="t-1")
    for caller in (agent, as_owner):
        with pytest.raises(Forbidden) as refused:
            if action == "issue":
                deciding.service.create_credential(caller, _create(["cards:read", DECIDE_SCOPE]))
            else:
                deciding.service.rotate_credential(caller, "t-1")
        assert refused.value.code == "human_action_required"
        assert refused.value.details is not None
        assert refused.value.details["actor_type"] == caller.actor_type
    assert list(deciding.state.credentials) == ["t-1"]
    assert deciding.state.credentials["t-1"].revoked_at is None


@pytest.mark.parametrize("switched_on", [True, False], ids=["setting-on", "setting-off"])
def test_the_owners_rotation_keeps_the_right(settings: Settings, switched_on: bool) -> None:
    """The successor is the same key with a new token; while the setting is off the right opens
    nothing, so rotating does not have to take it away."""
    registry = make_registry(settings.model_copy(update={"editor_decisions": switched_on}))
    add_token(registry, "bobs", scopes=f'["cards:read", "{DECIDE_SCOPE}"]')
    add_token(registry, "adas", owner=ADMIN_ID, scopes=f'["boards:read", "{DECIDE_SCOPE}"]')

    bobs = registry.service.rotate_credential(MEMBER, "bobs")
    adas = registry.service.rotate_credential(ADMIN, "adas")

    assert (bobs["owner_actor_id"], bobs["scopes"]) == (MEMBER_ID, ["cards:read", DECIDE_SCOPE])
    assert (adas["owner_actor_id"], adas["scopes"]) == (ADMIN_ID, ["boards:read", DECIDE_SCOPE])


def test_a_rotation_by_anyone_but_the_owner_drops_the_right(deciding: Registry) -> None:
    add_token(deciding, "bobs", scopes=f'["cards:read", "{DECIDE_SCOPE}", "loops:read"]')
    add_token(deciding, "unowned", owner=None, scopes=f'["boards:read", "{DECIDE_SCOPE}"]')

    rotated = deciding.service.rotate_credential(ADMIN, "bobs")
    adopted = deciding.service.rotate_credential(ADMIN, "unowned")

    assert rotated["owner_actor_id"] == MEMBER_ID
    assert rotated["scopes"] == ["cards:read", "loops:read"]
    assert (adopted["owner_actor_id"], adopted["scopes"]) == (ADMIN_ID, ["boards:read"])
    assert deciding.state.credentials["bobs"].revoked_at == NOW_TEXT


def test_a_key_left_with_nothing_but_the_right_is_not_rotated_by_another(
    deciding: Registry,
) -> None:
    add_token(deciding, "bobs", scopes=f'["{DECIDE_SCOPE}"]')

    with pytest.raises(ValidationFailure) as refused:
        deciding.service.rotate_credential(ADMIN, "bobs")

    assert refused.value.code == "decide_needs_access"
    assert deciding.state.credentials["bobs"].revoked_at is None
    assert list(deciding.state.credentials) == ["bobs"]


def test_a_session_or_a_key_without_the_right_has_none(deciding: Registry) -> None:
    key = ActorContext(
        actor_id="agent-1",
        actor_type="agent",
        actor_name="Robot",
        scopes=frozenset({"cards:read"}),
        credential_id="t-1",
    )
    assert deciding.service.editor_decisions(key)["key_has_right"] is False
    assert deciding.service.editor_decisions(MEMBER)["key_has_right"] is False
    # A context that claims the scope without a key behind it has no right either.
    claimed = MEMBER.__replace__(scopes=MEMBER.scopes | {DECIDE_SCOPE})
    assert deciding.service.editor_decisions(claimed)["key_has_right"] is False


# --- the owner's context of a decision in the editor ---------------------------------------------


def _deciding_key(registry: Registry, *, scopes: frozenset[str] | None = None) -> ActorContext:
    """Bob's key ``t-1`` with the right, as the request that carries the answer authenticated."""
    held = frozenset({"cards:read", DECIDE_SCOPE}) if scopes is None else scopes
    add_token(registry, "t-1", scopes=json.dumps(sorted(held)))
    registry.state.credentials["t-1"] = registry.state.credentials["t-1"].__replace__(
        name="Laptop"
    )
    return ActorContext(
        actor_id="agent-t-1",
        actor_type="agent",
        actor_name="Agent t-1",
        scopes=held,
        request_id="req-9",
        credential_id="t-1",
    )


def test_a_decision_in_the_editor_runs_as_the_owner_of_the_key(deciding: Registry) -> None:
    owner = deciding.service.editor_decision_actor(_deciding_key(deciding))
    assert (owner.actor_id, owner.actor_type, owner.actor_name, owner.role) == (
        MEMBER_ID,
        "user",
        "Bob",
        "member",
    )
    assert owner.scopes == scopes_for_role("member")
    assert (owner.credential_id, owner.request_id) == ("t-1", "req-9")
    assert owner.editor_decision == EditorDecision(credential_id="t-1", key_name="Laptop")
    owner.require_person_or_editor_decision("Approving an analysis")
    with pytest.raises(Forbidden):
        owner.require_human("Resetting the analysis")


@pytest.mark.parametrize(
    "change",
    ["setting-off", "no-scope", "stored-right-gone", "revoked", "owner-disabled", "no-owner"],
)
def test_a_decision_in_the_editor_is_refused_when_a_switch_is_off(
    settings: Settings, change: str
) -> None:
    registry = make_registry(
        settings.model_copy(update={"editor_decisions": change != "setting-off"})
    )
    key = _deciding_key(registry)
    row = registry.state.credentials["t-1"]
    if change == "no-scope":
        key = key.__replace__(scopes=frozenset({"cards:read"}))
    elif change == "stored-right-gone":
        registry.state.credentials["t-1"] = row.__replace__(scopes='["cards:read"]')
    elif change == "revoked":
        registry.state.credentials["t-1"] = row.__replace__(revoked_at=EARLIER)
    elif change == "owner-disabled":
        bob = registry.state.actors[MEMBER_ID]
        registry.state.actors[MEMBER_ID] = bob.__replace__(disabled_at=EARLIER)
    elif change == "no-owner":
        registry.state.credentials["t-1"] = row.__replace__(owner_actor_id=None)
    with pytest.raises(Forbidden) as refused:
        registry.service.editor_decision_actor(key)
    assert refused.value.code == "human_action_required"
    reason = {
        "setting-off": "editor_decisions_off",
        "no-scope": "no_right",
        "stored-right-gone": "no_right",
        "revoked": "no_right",
        "owner-disabled": "owner_disabled",
        "no-owner": "owner_disabled",
    }[change]
    assert refused.value.details == {"action": "Deciding in the editor", "reason": reason}


def test_a_session_has_no_key_to_decide_through(deciding: Registry) -> None:
    with pytest.raises(Forbidden):
        deciding.service.editor_decision_actor(MEMBER)


# --- the owner's context of a Fasttrack decision (three-way gate) --------------------------------


def test_fasttrack_decision_actor_requires_all_three_gates_and_sets_channel(
    deciding: Registry,
) -> None:
    owner = deciding.service.fasttrack_decision_actor(
        _deciding_key(deciding), workflow_mode="fasttrack"
    )
    assert (owner.actor_id, owner.actor_type, owner.actor_name, owner.role) == (
        MEMBER_ID,
        "user",
        "Bob",
        "member",
    )
    assert owner.editor_decision == EditorDecision(
        credential_id="t-1", key_name="Laptop", channel="fasttrack_key"
    )
    owner.require_person_or_fasttrack_decision("Answering POC decisions", workflow_mode="fasttrack")
    owner.require_decision_board("Approving an analysis", workflow_mode="fasttrack")
    # Strict boards and every human-only decision stay strictly refused.
    with pytest.raises(Forbidden) as strict_refused:
        owner.require_person_or_fasttrack_decision(
            "Answering POC decisions", workflow_mode="strict"
        )
    assert strict_refused.value.code == "human_action_required"
    with pytest.raises(Forbidden) as board_refused:
        owner.require_decision_board("Approving an analysis", workflow_mode="strict")
    assert board_refused.value.code == "human_action_required"
    with pytest.raises(Forbidden) as human_refused:
        owner.require_human("Resetting the analysis")
    assert human_refused.value.code == "human_action_required"


@pytest.mark.parametrize(
    ("change", "expected_reason"),
    [
        ("setting-off", "editor_decisions_off"),
        ("strict-board", "board_not_fasttrack"),
        ("no-scope", "no_right"),
        ("stored-right-gone", "no_right"),
        ("revoked", "no_right"),
        ("owner-disabled", "owner_disabled"),
    ],
)
def test_fasttrack_decision_actor_refuses_when_any_gate_is_closed(
    settings: Settings, change: str, expected_reason: str
) -> None:
    registry = make_registry(
        settings.model_copy(update={"editor_decisions": change != "setting-off"})
    )
    key = _deciding_key(registry)
    row = registry.state.credentials["t-1"]
    if change == "no-scope":
        key = key.__replace__(scopes=frozenset({"cards:read"}))
    elif change == "stored-right-gone":
        registry.state.credentials["t-1"] = row.__replace__(scopes='["cards:read"]')
    elif change == "revoked":
        registry.state.credentials["t-1"] = row.__replace__(revoked_at=EARLIER)
    elif change == "owner-disabled":
        bob = registry.state.actors[MEMBER_ID]
        registry.state.actors[MEMBER_ID] = bob.__replace__(disabled_at=EARLIER)
    mode = "strict" if change == "strict-board" else "fasttrack"
    with pytest.raises(Forbidden) as refused:
        registry.service.fasttrack_decision_actor(key, workflow_mode=mode)
    assert refused.value.code == "human_action_required"
    assert refused.value.details == {"action": "Fasttrack decision", "reason": expected_reason}


def test_edit_keeps_identity_and_history_and_rejects_stale_saves(deciding: Registry) -> None:
    service = deciding.service
    raw = add_token(deciding, "key", owner=ADMIN_ID)
    initial = deciding.state.credentials["key"]
    assert service.actor_from_token(raw).has_scope("boards:read")
    edit = CredentialScopeUpdate(scope_version=1, scopes=["cards:read", "loops:decide"])
    result = service.change_scopes(ADMIN, "key", edit)
    assert result["scope_version"] == 2
    assert "token" not in result and "token_hash" not in result
    assert DECIDE_SCOPE in result["editable_scopes"]
    current = service.actor_from_token(raw)
    assert current.scopes == frozenset(edit.scopes)
    assert current.actor_id == initial.actor_id
    assert deciding.state.credentials["key"].token_hash == initial.token_hash
    assert service.scope_history(ADMIN, "key") == [
        {
            "scope_version": 2,
            "actor_id": ADMIN_ID,
            "actor_name": ADMIN.actor_name,
            "changed_at": NOW_TEXT,
            "added": [DECIDE_SCOPE],
            "removed": ["boards:read"],
        }
    ]
    with pytest.raises(Conflict) as stale:
        service.change_scopes(ADMIN, "key", edit)
    assert stale.value.code == "version_conflict"
    assert (
        service.change_scopes(ADMIN, "key", edit.model_copy(update={"scope_version": 2})) == result
    )
    service.change_scopes(
        ADMIN, "key", CredentialScopeUpdate(scope_version=2, scopes=["cards:read"])
    )
    with pytest.raises(Forbidden):
        service.editor_decision_actor(current)
    assert len(service.scope_history(ADMIN, "key")) == 2
    assert service.rotate_credential(ADMIN, "key")["scopes"] == ["cards:read"]


@pytest.mark.parametrize("caller", [MEMBER, AGENT])
def test_only_admin_sessions_edit_or_read_history(registry: Registry, caller: ActorContext) -> None:
    add_token(registry, "key")
    with pytest.raises(Forbidden):
        registry.service.change_scopes(
            caller, "key", CredentialScopeUpdate(scope_version=1, scopes=["cards:read"])
        )
    with pytest.raises(Forbidden):
        registry.service.scope_history(caller, "key")
    assert not registry.state.scope_changes


def test_edit_enforces_owner_and_legacy_limits(deciding: Registry) -> None:
    service = deciding.service
    add_token(deciding, "other", scopes='["cards:read","loops:decide"]')
    add_token(deciding, "member")
    add_token(deciding, "legacy", owner=None)
    small = CredentialScopeUpdate(scope_version=1, scopes=["cards:read"])
    wider = CredentialScopeUpdate(scope_version=1, scopes=["boards:write"])
    decide = CredentialScopeUpdate(scope_version=1, scopes=["cards:read", "loops:decide"])
    for key, update in [("other", small), ("legacy", wider), ("member", wider), ("member", decide)]:
        with pytest.raises(Forbidden):
            service.change_scopes(ADMIN, key, update)
    retained = service.change_scopes(
        ADMIN,
        "other",
        CredentialScopeUpdate(scope_version=1, scopes=["boards:read", "loops:decide"]),
    )
    assert DECIDE_SCOPE not in retained["editable_scopes"]
    assert DECIDE_SCOPE in retained["scopes"]
    assert service.change_scopes(ADMIN, "legacy", small)["editable_scopes"] == ["cards:read"]


def test_edit_requires_live_key_and_enabled_decisions(registry: Registry) -> None:
    add_token(registry, "expired", expires_at=EARLIER)
    add_token(registry, "revoked", revoked_at=EARLIER)
    add_token(registry, "disabled", disabled=True)
    add_token(registry, "own", owner=ADMIN_ID)
    change = CredentialScopeUpdate(scope_version=1, scopes=["cards:read", "loops:decide"])
    for key in ["expired", "revoked", "disabled"]:
        with pytest.raises((Conflict, NotFound)):
            registry.service.change_scopes(ADMIN, key, change)
    with pytest.raises(Forbidden):
        registry.service.change_scopes(ADMIN, "own", change)
    assert not registry.state.scope_changes


# --- whether an actor still stands behind work that goes on ------------------------------------

WRITE = "discussions:write"


def _writing_key(registry: Registry) -> ActorContext:
    token = add_token(registry, "t-1", expires_at=LATER, scopes='["discussions:write"]')
    return registry.service.actor_from_token(token)


def test_a_live_key_still_stands_with_a_scope_it_holds(registry: Registry) -> None:
    key = _writing_key(registry)
    assert registry.service.still_stands(key, WRITE)
    assert not registry.service.still_stands(key, "cards:write")


@pytest.mark.parametrize("change", ["revoked", "disabled", "expired", "scope_taken", "gone"])
def test_a_key_that_would_be_refused_now_no_longer_stands(registry: Registry, change: str) -> None:
    """What the key held when it was let in is not asked: the registry is, as it is now."""
    key = _writing_key(registry)
    state = registry.state
    stored = state.credentials["t-1"]
    if change == "revoked":
        state.credentials["t-1"] = stored.__replace__(revoked_at=NOW_TEXT)
    elif change == "disabled":
        state.actors["agent-t-1"] = state.actors["agent-t-1"].__replace__(disabled_at=NOW_TEXT)
    elif change == "expired":
        state.credentials["t-1"] = stored.__replace__(expires_at=EARLIER)
    elif change == "scope_taken":
        state.credentials["t-1"] = stored.__replace__(scopes='["boards:read"]')
    else:
        del state.credentials["t-1"]
    assert key.has_scope(WRITE)
    assert not registry.service.still_stands(key, WRITE)


def test_a_key_stops_standing_when_the_person_who_issued_it_is_disabled(
    registry: Registry,
) -> None:
    key = _writing_key(registry)
    registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=True)
    assert not registry.service.still_stands(key, WRITE)


def test_a_person_stands_while_the_account_is_enabled_whatever_became_of_the_session(
    registry: Registry,
) -> None:
    signed_in = registry.service.login("Bob", MEMBER_PASSWORD)
    person = registry.service.actor_from_session(signed_in["session"])
    assert registry.service.logout(signed_in["session"])
    assert registry.service.still_stands(person, WRITE)
    assert not registry.service.still_stands(person, "users:admin")
    assert registry.service.still_stands(ADMIN, "users:admin")


def test_a_disabled_or_removed_person_no_longer_stands(registry: Registry) -> None:
    registry.service.update_user(ADMIN, MEMBER_ID, role=None, disabled=True)
    assert not registry.service.still_stands(MEMBER, WRITE)
    stranger = MEMBER.__replace__(actor_id="nobody")
    assert not registry.service.still_stands(stranger, WRITE)


def test_an_actor_that_is_neither_a_key_nor_a_person_does_not_stand(registry: Registry) -> None:
    """Nothing in the registry lets such an actor in, so nothing says it still may."""
    registry.state.actors[AGENT.actor_id] = actor_row(AGENT.actor_id, type_="agent")
    assert not registry.service.still_stands(AGENT, "boards:read")
