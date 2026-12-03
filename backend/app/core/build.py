"""The build stamp: which commit an installation runs, and that commit's date.

The image is stamped when it is built: ``backend/Dockerfile`` takes the build argument
``TRALALA_BUILD`` and turns it into the environment variable of the same name, which
``core/config.py`` reads at start (``Settings.build``). The stamp is the commit and its date,
separated by one space (``2334d0f1a2b3 2026-12-03``), and nothing else: no host, no person, no
branch. An installation without one names its build :data:`BUILD_UNKNOWN`.

:func:`checked_build` is the one reading of the value; the start line, the log page and the head of
every exported file all show what it returned.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Final

BUILD_UNKNOWN: Final = "unknown"
"""The build an installation names when its image carries no stamp."""

BUILD_FORM: Final = "<commit> <YYYY-MM-DD>"
"""The stamp's form, as the error names it."""

_STAMP: Final = re.compile(r"([0-9a-f]{7,40}) (\d{4}-\d{2}-\d{2})")


def checked_build(value: str | None) -> str:
    """The stamp as the installation names its build: :data:`BUILD_UNKNOWN` when unset or empty,
    else the commit (7 to 40 hexadecimal characters, in lower case) and its date.

    Anything else is refused with an error that names the setting and the form, and it stops
    ``Settings()``, so an image stamped with something other than a commit and a date does not
    start; a stamp could otherwise carry any text into every exported file.
    """
    stamp = " ".join((value or "").split()).lower()
    if not stamp or stamp == BUILD_UNKNOWN:
        return BUILD_UNKNOWN
    match = _STAMP.fullmatch(stamp)
    if match is None:
        raise ValueError(f"build (TRALALA_BUILD) must be {BUILD_FORM}, as 2334d0f1a2b3 2026-12-03")
    try:
        date.fromisoformat(match.group(2))
    except ValueError:
        problem = f"build (TRALALA_BUILD) has a date that does not exist: {match.group(2)}"
        raise ValueError(problem) from None
    return stamp
