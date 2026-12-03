"""The build stamp: which commit an installation runs, and that commit's date.

The image is stamped when it is built: ``backend/Dockerfile`` takes the build argument
``TRALALA_BUILD`` and turns it into the environment variable of the same name, which
``core/config.py`` reads at start (``Settings.build``). The stamp is the commit and its date,
separated by one space (``2334d0f1a2b3 2026-12-03``), and nothing else: no host, no person, no
branch. An installation without one names its build :data:`BUILD_UNKNOWN`.

The stamp is information for a report, so it never keeps Tralala from starting: a value in another
form is read as :data:`BUILD_UNKNOWN`, which keeps free text off the log page and out of every
exported file, and the start logs one warning (:data:`BUILD_STAMP_REFUSED`) without the value.

:func:`checked_build` is the one reading of the value; the start line, the log page and the head of
every exported file all show what it returned.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from typing import Final

BUILD_UNKNOWN: Final = "unknown"
"""The build an installation names when its image carries no stamp."""

BUILD_FORM: Final = "<commit> <YYYY-MM-DD>"
"""The stamp's form, as the warning names it."""

BUILD_STAMP_REFUSED: Final = "build_stamp_refused"
"""The warning the start logs when ``TRALALA_BUILD`` held something other than a stamp."""

_STAMP: Final = re.compile(r"([0-9a-f]{7,40}) (\d{4}-\d{2}-\d{2})")

logger = logging.getLogger("tralala.build")


def _cleaned(value: str | None) -> str:
    """The value with its blanks collapsed and in lower case; empty when unset."""
    return " ".join((value or "").split()).lower()


def _is_stamp(cleaned: str) -> bool:
    """Whether ``cleaned`` is a commit (7 to 40 hexadecimal characters) and a date that exists."""
    match = _STAMP.fullmatch(cleaned)
    if match is None:
        return False
    try:
        date.fromisoformat(match.group(2))
    except ValueError:
        return False
    return True


def checked_build(value: str | None) -> str:
    """The stamp as the installation names its build: the commit (in lower case) and its date, or
    :data:`BUILD_UNKNOWN` when the value is unset, empty or in any other form. It never raises."""
    cleaned = _cleaned(value)
    return cleaned if _is_stamp(cleaned) else BUILD_UNKNOWN


def build_refused(value: str | None) -> bool:
    """Whether a value was given that is not a stamp: set, not empty, not ``unknown``, and read
    as :data:`BUILD_UNKNOWN` by :func:`checked_build`."""
    cleaned = _cleaned(value)
    return bool(cleaned) and cleaned != BUILD_UNKNOWN and not _is_stamp(cleaned)


def warn_if_refused(refused: bool) -> None:
    """The one warning line at start when ``TRALALA_BUILD`` was not a stamp. The line names the
    form it expected and never the value, which is free text."""
    if refused:
        logger.warning(
            BUILD_STAMP_REFUSED,
            extra={"setting": "TRALALA_BUILD", "expected": BUILD_FORM, "build": BUILD_UNKNOWN},
        )
