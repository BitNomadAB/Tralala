"""The password policy every new password is held to, and what a change of password reports."""

from __future__ import annotations

from typing import TypedDict

from ..core.errors import ValidationFailure

# Reused placeholder passwords and a few obvious choices; the length rule does most of the work.
WEAK_PASSWORDS = frozenset(
    {"admin", "password", "changeme", "change-me", "secret", "letmein", "qwerty", "12345678"}
)


class PasswordChanged(TypedDict):
    changed: bool
    revoked_sessions: int


class PasswordReset(TypedDict):
    id: str
    revoked_sessions: int


class AdminRecovered(TypedDict):
    """The administrator whose password the server's command line replaced."""

    id: str
    name: str
    revoked_sessions: int


def check_password(password: str, *, minimum_length: int, username: str | None = None) -> None:
    """The password policy: at least eight characters (or the configured minimum, if higher),
    not a well-known password and not the username."""
    minimum = max(8, int(minimum_length))
    if len(password) < minimum:
        raise ValidationFailure(
            f"Password must be at least {minimum} characters",
            details={"minimum_length": minimum},
        )
    if password.strip().lower() in WEAK_PASSWORDS:
        raise ValidationFailure("Choose a stronger password")
    if username and password.strip().casefold() == username.strip().casefold():
        raise ValidationFailure("Password must not be the username")
