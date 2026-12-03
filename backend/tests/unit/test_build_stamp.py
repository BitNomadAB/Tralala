"""The build stamp: read once at start from ``TRALALA_BUILD``, the commit and its date or
``unknown``, and named by the log's answer and the head of its exported file."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from pydantic import JsonValue, ValidationError
from pydantic_settings import SettingsConfigDict

from app.core.build import BUILD_UNKNOWN, checked_build
from app.core.config import Settings
from app.core.context import ROLE_ADMIN, ActorContext
from app.services.private_log import FORM_PUBLIC, Installation, LogFilters, PrivateLogService
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState

STAMP = "2334d0f1a2b3 2026-12-03"


class EnvironmentSettings(Settings):
    """The settings from the environment alone, without a ``.env`` file."""

    model_config = SettingsConfigDict(env_file=None)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, BUILD_UNKNOWN),
        ("", BUILD_UNKNOWN),
        ("   ", BUILD_UNKNOWN),
        ("unknown", BUILD_UNKNOWN),
        (STAMP, STAMP),
        (f"  {STAMP}\n", STAMP),
        ("2334D0F1A2B3  2026-12-03", STAMP),
        ("2334d0f 2026-12-03", "2334d0f 2026-12-03"),
        (f"{'a' * 40} 2026-01-31", f"{'a' * 40} 2026-01-31"),
    ],
)
def test_a_stamp_is_the_commit_and_its_date_or_unknown(value: str | None, expected: str) -> None:
    assert checked_build(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "2334d0f1a2b3",
        "2026-12-03",
        "v1.2.0 2026-12-03",
        "2334d0 2026-12-03",
        f"{'a' * 41} 2026-12-03",
        "2334d0f1a2b3 2026-12-03 builder@host",
        "2334d0f1a2b3 03-12-2026",
        "2334d0f1a2b3 2026-12-03T10:00:00Z",
    ],
)
def test_anything_but_a_commit_and_a_date_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match=r"^build \(TRALALA_BUILD\) must be <commit> <YYYY-MM-DD>"):
        checked_build(value)


def test_a_date_that_does_not_exist_is_refused() -> None:
    with pytest.raises(ValueError, match=r"date that does not exist: 2026-02-30$"):
        checked_build("2334d0f1a2b3 2026-02-30")


def test_the_setting_is_read_from_tralala_build(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRALALA_BUILD", raising=False)
    assert EnvironmentSettings().build == BUILD_UNKNOWN
    # The Dockerfile hands an image built without the argument an empty variable.
    monkeypatch.setenv("TRALALA_BUILD", "")
    assert EnvironmentSettings().build == BUILD_UNKNOWN
    monkeypatch.setenv("TRALALA_BUILD", STAMP)
    assert EnvironmentSettings().build == STAMP
    # The same check stops the settings, so the server does not start with another value.
    monkeypatch.setenv("TRALALA_BUILD", "my laptop")
    with pytest.raises(ValidationError, match=r"build \(TRALALA_BUILD\) must be"):
        EnvironmentSettings()


def test_the_log_and_its_file_name_the_stamped_build() -> None:
    installation: Installation = {
        "build": Settings(build=STAMP).build,
        "registry_schema": "0023_private_log",
        "board_schema": "0040_board",
        "python": "3.13.1",
        "sqlite": "3.45.3",
        "platform": "posix",
    }
    log = PrivateLogService(
        FakeRegistryUnitOfWork(RegistryState()),
        default_keep_days=90,
        max_rows=1_000_000,
        installation=installation,
        clock=lambda: datetime(2026, 12, 3, 12, 0, tzinfo=UTC),
    )
    admin = ActorContext(actor_id="user-ada", actor_type="user", actor_name="Ada", role=ROLE_ADMIN)
    assert log.read(admin, LogFilters(), limit=50, offset=0)["log"]["build"] == STAMP
    content: JsonValue = json.loads(log.export(admin, LogFilters(), form=FORM_PUBLIC).content)
    assert isinstance(content, dict)
    head = content["installation"]
    assert isinstance(head, dict)
    assert head["build"] == STAMP
