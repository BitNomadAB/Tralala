"""The application's settings as the unit tests build them."""

from __future__ import annotations

from pydantic_settings import SettingsConfigDict

from app.core.config import Settings

# Long enough and unpublished, so nothing generates or writes a replacement secret.
UNIT_SECRET = "unit-test-installation-secret-" + "s" * 24


class UnitSettings(Settings):
    """The application's settings without a `.env` file, so every machine sees the same values."""

    model_config = SettingsConfigDict(env_file=None)


UNIT_SETTINGS = UnitSettings(secret_key=UNIT_SECRET)
"""Settings for a service that only hands them on to a scripted agent call. A test that reaches
the data directory takes the ``settings`` fixture, which has a directory of its own."""
