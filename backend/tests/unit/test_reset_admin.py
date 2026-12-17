"""The server's command that gives an administrator a new password (``app/reset_admin.py``).

``run`` is the whole command but the argument parsing: it gets the settings, the account's name,
whether it was confirmed, and the three things a test replaces (the accounts service, the password
source and where the lines go). The recovery's rules are ``AuthService.recover_admin``'s, tested
with the accounts in ``test_auth_service.py``.
"""

from __future__ import annotations

import ast
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

import pytest

from app import reset_admin
from app.core.config import Settings
from app.core.errors import Forbidden, NotFound
from app.services.auth_passwords import AdminRecovered

APP_ROOT = Path(reset_admin.__file__).resolve().parent
PASSWORD = "generated-for-the-test-1"


class Terminal:
    """The lines the command wrote, in order."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def __call__(self, line: str) -> None:
        self.lines.append(line)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


class Accounts:
    """Stands in for the accounts service: the administrators it names, what it was asked to
    change, and the refusal or the storage failure it answers with."""

    def __init__(
        self,
        administrators: tuple[str, ...] = ("admin",),
        *,
        refusal: Exception | None = None,
        unreadable: Exception | None = None,
    ) -> None:
        self.administrators = administrators
        self.refusal = refusal
        self.unreadable = unreadable
        self.calls: list[tuple[str, str]] = []
        self.opened: list[Settings] = []

    def __call__(self, settings: Settings) -> AbstractContextManager[Accounts]:
        self.opened.append(settings)
        return nullcontext(self)

    def enabled_administrators(self) -> list[str]:
        if self.unreadable is not None:
            raise self.unreadable
        return list(self.administrators)

    def recover_admin(self, name: str, new_password: str) -> AdminRecovered:
        self.calls.append((name, new_password))
        if self.refusal is not None:
            raise self.refusal
        return {"id": "admin-1", "name": name, "revoked_sessions": 2}


def fixed_password(minimum_length: int) -> str:
    del minimum_length
    return PASSWORD


@pytest.fixture
def installed(settings: Settings, tmp_path: Path) -> Settings:
    """Settings whose data directory holds a registry file, as an installation's does."""
    configured = settings.model_copy(update={"data_dir": tmp_path})
    Path(configured.registry_path).write_bytes(b"")
    return configured


def test_without_confirmation_it_names_the_account_and_changes_nothing(installed: Settings) -> None:
    terminal, accounts = Terminal(), Accounts()

    code = reset_admin.run(installed, username=None, confirm=False, accounts=accounts, say=terminal)

    assert code == reset_admin.NOT_CONFIRMED
    assert accounts.calls == []
    assert "Enabled administrators: admin" in terminal.lines
    assert "Account to change: admin" in terminal.lines
    assert "--confirm" in terminal.text


def test_confirmed_it_sets_the_generated_password_and_shows_it_once(installed: Settings) -> None:
    terminal, accounts = Terminal(), Accounts(("ada", "grace"))

    code = reset_admin.run(
        installed,
        username="grace",
        confirm=True,
        accounts=accounts,
        new_password=fixed_password,
        say=terminal,
    )

    assert code == reset_admin.DONE
    assert accounts.opened == [installed]
    assert accounts.calls == [("grace", PASSWORD)]
    assert terminal.text.count(PASSWORD) == 1
    assert f"New password for grace: {PASSWORD}" in terminal.lines
    assert "2 session(s)" in terminal.text
    assert "keys it issued still work" in terminal.text


def test_the_only_administrator_needs_no_name_and_several_need_one(installed: Settings) -> None:
    alone, several = Accounts(("ops",)), Accounts(("ada", "grace"))
    terminal = Terminal()

    assert (
        reset_admin.run(
            installed,
            username=None,
            confirm=True,
            accounts=alone,
            new_password=fixed_password,
            say=Terminal(),
        )
        == reset_admin.DONE
    )
    assert alone.calls == [("ops", PASSWORD)]
    assert (
        reset_admin.run(installed, username=None, confirm=True, accounts=several, say=terminal)
        == reset_admin.REFUSED
    )
    assert several.calls == []
    assert "Enabled administrators: ada, grace" in terminal.lines
    assert "--username" in terminal.text


def test_an_installation_without_an_enabled_administrator_is_refused(installed: Settings) -> None:
    terminal, accounts = Terminal(), Accounts(())

    code = reset_admin.run(
        installed, username="admin", confirm=True, accounts=accounts, say=terminal
    )

    assert code == reset_admin.REFUSED
    assert accounts.calls == []


@pytest.mark.parametrize(
    "refusal",
    [NotFound("No enabled account has this name"), Forbidden("Only an administrator")],
)
def test_a_refusal_is_said_and_the_password_is_never_shown(
    installed: Settings, refusal: Exception
) -> None:
    terminal, accounts = Terminal(), Accounts(refusal=refusal)

    code = reset_admin.run(
        installed,
        username="bob",
        confirm=True,
        accounts=accounts,
        new_password=fixed_password,
        say=terminal,
    )

    assert code == reset_admin.REFUSED
    assert PASSWORD not in terminal.text
    assert "Nothing was changed" in terminal.text


def test_a_registry_that_cannot_be_read_is_said_without_a_traceback(installed: Settings) -> None:
    terminal, accounts = Terminal(), Accounts(unreadable=PermissionError("registry.sqlite"))

    code = reset_admin.run(installed, username=None, confirm=True, accounts=accounts, say=terminal)

    assert code == reset_admin.REFUSED
    assert "PermissionError" in terminal.text
    assert "Nothing was changed" in terminal.text


def test_a_failure_while_the_registry_closes_does_not_undo_what_was_said(
    installed: Settings,
) -> None:
    terminal = Terminal()

    class Closing(AbstractContextManager[Accounts]):
        def __init__(self) -> None:
            self.service = Accounts()

        def __enter__(self) -> Accounts:
            return self.service

        def __exit__(self, *exc: object) -> None:
            raise OSError("closing")

    closing = Closing()

    code = reset_admin.run(
        installed,
        username=None,
        confirm=True,
        accounts=lambda _settings: closing,
        new_password=fixed_password,
        say=terminal,
    )

    assert code == reset_admin.DONE
    assert closing.service.calls == [("admin", PASSWORD)]
    assert "Nothing was changed" not in terminal.text


def test_a_directory_without_an_installation_is_left_untouched(
    settings: Settings, tmp_path: Path
) -> None:
    empty = settings.model_copy(update={"data_dir": tmp_path / "nothing-here"})
    terminal, accounts = Terminal(), Accounts()

    code = reset_admin.run(empty, username="admin", confirm=True, accounts=accounts, say=terminal)

    assert code == reset_admin.REFUSED
    assert accounts.opened == []
    assert not (tmp_path / "nothing-here").exists()


@pytest.mark.parametrize("minimum", [8, 24, 32, 100])
def test_the_generated_password_is_long_enough_for_the_installation(minimum: int) -> None:
    first, second = reset_admin.generated_password(minimum), reset_admin.generated_password(minimum)

    assert len(first) >= max(24, minimum)
    assert first != second


def test_the_command_passes_its_arguments_on(
    installed: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[Path, str | None, bool]] = []

    def fake_run(settings: Settings, *, username: str | None, confirm: bool) -> int:
        seen.append((Path(settings.data_dir), username, confirm))
        return reset_admin.DONE

    monkeypatch.setattr(reset_admin, "run", fake_run)
    data_dir = str(installed.data_dir)

    assert reset_admin.main(["--data-dir", data_dir]) == reset_admin.DONE
    assert reset_admin.main(["--data-dir", data_dir, "--confirm", "--username", "grace"]) == 0
    assert seen == [
        (Path(installed.data_dir), None, False),
        (Path(installed.data_dir), "grace", True),
    ]


# --- nothing but the command reaches the recovery ------------------------------------------------

# The recovery has no authenticated caller, so the command line is its only way in: these names
# may appear in the module that defines each and in the command, and nowhere else in ``app/``.
COMMAND_ONLY = {
    "recover_admin": {"services/auth.py", "reset_admin.py"},
    "enabled_administrators": {"services/auth.py", "reset_admin.py"},
    "account_recovery": {"services/__init__.py", "reset_admin.py"},
    "reset_admin": {"reset_admin.py"},
}


def _names(tree: ast.AST) -> set[str]:
    """Every identifier, attribute, imported name and string in the module: a call, a method
    reference, an alias, a ``getattr`` by name and an import all show up here."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
        elif isinstance(node, ast.alias):
            found.update(node.name.split("."))
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.update(node.module.split("."))
        elif isinstance(node, ast.FunctionDef):
            found.add(node.name)
    return found


def _users_of(name: str, sources: dict[str, str]) -> set[str]:
    return {path for path, source in sources.items() if name in _names(ast.parse(source))}


def test_only_the_command_reaches_the_recovery() -> None:
    sources = {
        path.relative_to(APP_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in APP_ROOT.rglob("*.py")
    }

    for name, allowed in COMMAND_ONLY.items():
        assert _users_of(name, sources) <= allowed, name
    # The guard sees the real callers, so an empty answer would mean it sees nothing.
    assert _users_of("recover_admin", sources) == {"services/auth.py", "reset_admin.py"}


@pytest.mark.parametrize(
    "source",
    [
        "services.auth.recover_admin(body.name, body.password)",
        "reset = services.auth.recover_admin",
        "getattr(services.auth, 'recover_admin')(name, password)",
        "from ..reset_admin import run",
        "from ..services import account_recovery",
        "import app.reset_admin",
    ],
)
def test_the_guard_sees_a_route_that_reaches_the_recovery(source: str) -> None:
    sources = {"api/v1/auth.py": source}

    assert any(_users_of(name, sources) for name in COMMAND_ONLY)
