"""Where in the code an error happened, and never what it said.

An error's message and the values of its frames can carry what the installation holds (a value of
a statement, a title, a path on the server), so the log keeps none of them. What it keeps is the
traceback's frames, each a file, a line number and a function name: enough to find the place in the
code, and nothing about the data.

:func:`trace_frames` reads the frames off a traceback without reading a source file, without the
exception's message and without a local value, at most the :data:`TRACE_FRAMES` innermost, in the
order Python prints them (the innermost last). A file is named relative to the directory it was
imported from (:func:`frame_file`): the backend's own code as ``app/services/backups.py``, a
library as ``starlette/routing.py``, and anything else by its base name, so no frame says where the
server keeps its files. :func:`error_fields` is the pair an error line carries as ``extra``:
``error_type`` and ``trace``.
"""

from __future__ import annotations

import sys
import traceback
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType
from typing import Final, TypedDict

TRACE_FRAMES: Final = 30
"""At most this many frames, the innermost, of one traceback."""

APP_ROOT: Final = Path(__file__).absolute().parents[2]
"""The directory that holds the ``app`` package; the backend's own files are named from here."""


class TraceFrame(TypedDict):
    """One frame: the file, the line number and the function's qualified name."""

    file: str
    line: int
    function: str


class ErrorFields(TypedDict):
    """What an error line carries: the error's type and where it happened, never its message."""

    error_type: str
    trace: list[TraceFrame]


def import_roots() -> list[Path]:
    """The directories a file is named from: :data:`APP_ROOT` and every absolute entry of
    ``sys.path`` but a filesystem root."""
    entries = [APP_ROOT, *(Path(entry) for entry in sys.path if entry)]
    return [entry for entry in entries if entry.is_absolute() and entry.parent != entry]


def frame_file(filename: str, roots: Sequence[Path]) -> str:
    """``filename`` relative to the deepest of ``roots`` it lies under, with ``/`` between its
    parts; its base name when it lies under none; as it is when it is not a file
    (``<frozen runpy>``) or is already relative."""
    if filename.startswith("<"):
        return filename
    path = Path(filename)
    if not path.is_absolute():
        return path.as_posix()
    under = [root for root in roots if path.is_relative_to(root)]
    if not under:
        return path.name
    deepest = max(under, key=lambda root: len(root.parts))
    return path.relative_to(deepest).as_posix()


def trace_frames(
    tb: TracebackType | None, *, roots: Sequence[Path] | None = None
) -> list[TraceFrame]:
    """The :data:`TRACE_FRAMES` innermost frames of ``tb``, outermost first: file, line and
    function, never a message, a source line or a local value. ``roots`` defaults to
    :func:`import_roots`."""
    named_from = import_roots() if roots is None else roots
    walked = deque(traceback.walk_tb(tb), maxlen=TRACE_FRAMES)
    return [
        {
            "file": frame_file(frame.f_code.co_filename, named_from),
            "line": line,
            "function": frame.f_code.co_qualname,
        }
        for frame, line in walked
    ]


def error_fields(error: BaseException) -> ErrorFields:
    """``error_type`` and ``trace`` for an error line: its type's name and its frames."""
    return {"error_type": type(error).__name__, "trace": trace_frames(error.__traceback__)}


__all__ = [
    "APP_ROOT",
    "TRACE_FRAMES",
    "ErrorFields",
    "TraceFrame",
    "error_fields",
    "frame_file",
    "import_roots",
    "trace_frames",
]
