"""Where an error happened, never what it said: the frames of a traceback are a file relative to
the directory it was imported from, a line and a function, at most the 30 innermost, and neither
the exception's message, a source line nor a local value ever follows them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.trace import (
    APP_ROOT,
    TRACE_FRAMES,
    error_fields,
    frame_file,
    import_roots,
    trace_frames,
)

SECRET = "SELECT password FROM accounts WHERE name = 'secret-owner'"
THIS_FILE = "tests/unit/test_trace.py"


def _inner(value: str) -> None:
    hidden = value + " local-value"
    raise ValueError(hidden)


def _outer() -> None:
    _inner(SECRET)


def _deep(depth: int) -> None:
    if depth == 0:
        raise RuntimeError(SECRET)
    _deep(depth - 1)


def test_the_frames_name_the_place_and_never_the_message_or_a_value() -> None:
    with pytest.raises(ValueError, match="secret-owner") as raised:
        _outer()
    frames = trace_frames(raised.value.__traceback__, roots=[APP_ROOT])
    assert [frame["function"] for frame in frames][-2:] == ["_outer", "_inner"]
    assert {frame["file"] for frame in frames} == {THIS_FILE}
    # pytest puts this directory on sys.path, so by default it is the deepest root.
    assert {frame["file"] for frame in trace_frames(raised.value.__traceback__)} <= {
        THIS_FILE,
        "test_trace.py",
    }
    assert frames[-1]["line"] == _inner.__code__.co_firstlineno + 2
    written = json.dumps(frames)
    for leaked in ("SELECT", "secret-owner", "local-value", "hidden", "raise ValueError"):
        assert leaked not in written
    assert all(set(frame) == {"file", "line", "function"} for frame in frames)


def test_the_error_fields_are_the_type_and_the_frames() -> None:
    with pytest.raises(ValueError, match="secret-owner") as raised:
        _outer()
    fields = error_fields(raised.value)
    assert fields == {"error_type": "ValueError", "trace": trace_frames(raised.value.__traceback__)}
    assert "secret-owner" not in json.dumps(fields)


def test_only_the_innermost_frames_are_kept() -> None:
    with pytest.raises(RuntimeError) as raised:
        _deep(TRACE_FRAMES + 10)
    frames = trace_frames(raised.value.__traceback__)
    assert len(frames) == TRACE_FRAMES
    assert {frame["function"] for frame in frames} == {"_deep"}
    assert frames[-1]["line"] == _deep.__code__.co_firstlineno + 2


def test_a_library_frame_is_named_from_its_import_directory_and_no_frame_is_absolute() -> None:
    with pytest.raises(json.JSONDecodeError) as raised:
        json.loads('{"name": "secret-owner"')
    frames = trace_frames(raised.value.__traceback__)
    assert frames[-1]["file"].startswith("json/")
    assert not any(Path(frame["file"]).is_absolute() for frame in frames)
    assert "secret-owner" not in json.dumps(frames)


def test_no_traceback_has_no_frames() -> None:
    assert trace_frames(None) == []


BASE = Path(Path(__file__).absolute().anchor, "srv", "install")
BACKEND = BASE / "backend"
VENV = BASE / "venv"
SITE = VENV / "lib" / "site-packages"


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        (BACKEND / "app" / "services" / "backups.py", "app/services/backups.py"),
        (SITE / "starlette" / "routing.py", "starlette/routing.py"),
        (VENV / "bin" / "tool.py", "bin/tool.py"),
        (BASE / "elsewhere" / "private" / "job.py", "job.py"),
        (BASE / "backendish" / "job.py", "job.py"),
        ("<frozen runpy>", "<frozen runpy>"),
        (Path("app", "main.py"), "app/main.py"),
    ],
)
def test_a_file_is_named_from_the_deepest_root_it_lies_under(
    filename: Path | str, expected: str
) -> None:
    assert frame_file(str(filename), [BACKEND, VENV, SITE]) == expected


def test_the_roots_hold_the_app_and_never_a_filesystem_root() -> None:
    roots = import_roots()
    assert roots[0] == APP_ROOT
    assert Path(__file__).absolute().parents[2] == APP_ROOT
    assert all(root.is_absolute() and root.parent != root for root in roots)
