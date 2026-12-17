"""The build stamp: read once at start from ``TRALALA_BUILD``, the commit and its date or
``unknown``, and named by the log's answer and the head of its exported file."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

import pytest
from pydantic import JsonValue
from pydantic_settings import SettingsConfigDict

from app.core.build import (
    BUILD_STAMP_REFUSED,
    BUILD_UNKNOWN,
    build_refused,
    checked_build,
    warn_if_refused,
)
from app.core.config import Settings
from app.core.context import ROLE_ADMIN, ActorContext
from app.services.private_log import Installation, PrivateLogService
from app.services.private_log_checks import FORM_PUBLIC, LogFilters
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


REFUSED = [
    "2334d0f1a2b3",
    "2026-12-03",
    "v1.2.0 2026-12-03",
    "2334d0 2026-12-03",
    f"{'a' * 41} 2026-12-03",
    "2334d0f1a2b3 2026-12-03 builder@host",
    "2334d0f1a2b3 03-12-2026",
    "2334d0f1a2b3 2026-12-03T10:00:00Z",
    "2334d0f1a2b3 2026-02-30",
]


@pytest.mark.parametrize("value", REFUSED)
def test_anything_but_a_commit_and_a_date_is_read_as_unknown(value: str) -> None:
    assert checked_build(value) == BUILD_UNKNOWN
    assert build_refused(value) is True


@pytest.mark.parametrize("value", [None, "", "  ", "unknown", STAMP])
def test_an_unset_value_or_a_stamp_is_not_refused(value: str | None) -> None:
    assert build_refused(value) is False


def test_the_setting_is_read_from_tralala_build(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRALALA_BUILD", raising=False)
    assert EnvironmentSettings().build == BUILD_UNKNOWN
    # The Dockerfile hands an image built without the argument an empty variable.
    monkeypatch.setenv("TRALALA_BUILD", "")
    unset = EnvironmentSettings()
    assert (unset.build, unset.build_stamp_refused) == (BUILD_UNKNOWN, False)
    monkeypatch.setenv("TRALALA_BUILD", STAMP)
    stamped = EnvironmentSettings()
    assert (stamped.build, stamped.build_stamp_refused) == (STAMP, False)
    # Another form never stops the start: the build is unknown, and the start warns once.
    monkeypatch.setenv("TRALALA_BUILD", "my laptop")
    other = EnvironmentSettings()
    assert (other.build, other.build_stamp_refused) == (BUILD_UNKNOWN, True)


def test_a_refused_stamp_is_one_warning_without_its_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="tralala.build"):
        warn_if_refused(EnvironmentSettings(build="my laptop build 7").build_stamp_refused)
        warn_if_refused(EnvironmentSettings(build=STAMP).build_stamp_refused)
    assert [record.getMessage() for record in caplog.records] == [BUILD_STAMP_REFUSED]
    record = caplog.records[0]
    assert record.levelno == logging.WARNING
    assert record.__dict__["expected"] == "<commit> <YYYY-MM-DD>"
    assert record.__dict__["build"] == BUILD_UNKNOWN
    assert "laptop" not in repr(record.__dict__)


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
