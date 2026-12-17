"""Give an administrator who can no longer sign in a new password, without touching any data.

Run it where the application runs, while it is running or stopped:

    docker compose exec backend python -m app.reset_admin
    docker compose exec backend python -m app.reset_admin --confirm
    docker compose exec backend python -m app.reset_admin --confirm --username grace

Without ``--confirm`` it only names the data directory, the enabled administrators and the account
it would change. With it, that account gets a generated password, its sessions end, and the
password is written once to this terminal and stored nowhere else. Boards, Tickets, keys and every
other account stay as they are. The account must be an enabled administrator; any other account is
reset by an administrator in Settings.

Whoever can run this already holds the data directory, so the command opens no door that was
closed. It is never reachable over HTTP or from a worker tool.
"""

from __future__ import annotations

import argparse
import math
import secrets
import sys
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol

from sqlalchemy.exc import SQLAlchemyError

from .core.config import Settings, get_settings
from .core.errors import ApiError
from .services import account_recovery
from .services.auth_passwords import AdminRecovered

# How the command ends: done, refused (no installation, no such administrator, a registry that
# cannot be read or written), or not confirmed.
DONE = 0
REFUSED = 1
NOT_CONFIRMED = 2

# What reading or writing the registry raises when it is not this version's, is locked by a
# migration or belongs to another operating-system user. Nothing was changed when one is raised:
# the password and the sessions are one transaction.
STORAGE_ERRORS: tuple[type[Exception], ...] = (SQLAlchemyError, OSError)


class AccountRecovery(Protocol):
    """What the command needs of the accounts service."""

    def enabled_administrators(self) -> list[str]: ...

    def recover_admin(self, name: str, new_password: str) -> AdminRecovered: ...


Accounts = Callable[[Settings], AbstractContextManager[AccountRecovery]]


def _resolve_settings(data_dir: str | None) -> Settings:
    if data_dir:
        return Settings(data_dir=Path(data_dir))
    return get_settings()


def generated_password(minimum_length: int) -> str:
    """A password from the system's random source: at least 24 characters, as the first start
    generates, and never shorter than the installation's own minimum."""
    return secrets.token_urlsafe(max(18, math.ceil(minimum_length * 3 / 4)))


def _say(line: str) -> None:
    """One line to the person at the terminal.

    Written to stdout directly, never through a logger: one of the lines is the new password,
    and a log handler would keep it.
    """
    sys.stdout.write(f"{line}\n")


def _change(
    service: AccountRecovery,
    settings: Settings,
    *,
    username: str | None,
    confirm: bool,
    new_password: Callable[[int], str],
    say: Callable[[str], None],
) -> int:
    administrators = service.enabled_administrators()
    if not administrators:
        say("This installation has no enabled administrator. Nothing was changed.")
        return REFUSED
    say(f"Enabled administrators: {', '.join(administrators)}")
    name = username or (administrators[0] if len(administrators) == 1 else None)
    if name is None:
        say("Name the one to change with --username. Nothing was changed.")
        return REFUSED
    say(f"Account to change: {name}")
    if not confirm:
        say("Not confirmed. Re-run with --confirm to give this account a new password.")
        return NOT_CONFIRMED
    password = new_password(settings.password_min_length)
    try:
        recovered = service.recover_admin(name, password)
    except ApiError as exc:
        say(f"Refused: {exc.message}. Nothing was changed.")
        return REFUSED
    say(f"New password for {recovered['name']}: {password}")
    say(
        f"It is shown this once and stored nowhere. {recovered['revoked_sessions']} session(s) "
        "of the account ended; the keys it issued still work. Sign in and change the password "
        "under Settings."
    )
    return DONE


def run(
    settings: Settings,
    *,
    username: str | None,
    confirm: bool,
    accounts: Accounts = account_recovery,
    new_password: Callable[[int], str] = generated_password,
    say: Callable[[str], None] = _say,
) -> int:
    """Name the installation, its administrators and the account, and with ``confirm`` replace
    that account's password.

    The registry is looked for before anything is opened: opening a data directory that holds no
    installation would create an empty registry in it.
    """
    say(f"Tralala data directory: {Path(settings.data_dir).resolve()}")
    if not Path(settings.registry_path).exists():
        say("No Tralala installation is in this data directory. Nothing was changed.")
        return REFUSED
    # Set once the account has been dealt with: a failure while the registry closes afterwards
    # must not say that nothing was changed.
    code: int | None = None
    try:
        with accounts(settings) as service:
            code = _change(
                service,
                settings,
                username=username,
                confirm=confirm,
                new_password=new_password,
                say=say,
            )
    except STORAGE_ERRORS as exc:
        if code is None:
            say(
                f"Refused: the registry could not be read or written ({type(exc).__name__}). "
                "Run the command where the application runs, as the same user and in the same "
                "version. Nothing was changed."
            )
    return REFUSED if code is None else code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Give a Tralala administrator a new password without touching any data"
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Required. Confirms that the named account gets a new password.",
    )
    parser.add_argument(
        "--username",
        default=None,
        help="The administrator's user name; needed when there is more than one",
    )
    parser.add_argument("--data-dir", default=None, help="Data directory of the installation")
    args = parser.parse_args(argv)
    return run(_resolve_settings(args.data_dir), username=args.username, confirm=args.confirm)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
