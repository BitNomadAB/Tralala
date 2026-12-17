"""Reading one repository tarball into the bounded, ordered file set a run sees, with its manifest;
the archive is untrusted, so the caps hold while it is read."""

from __future__ import annotations

import io
import json
import tarfile
from collections.abc import Sequence
from typing import TypedDict

from .repo_snapshot_select import (
    ManifestEntry,
    manifest_entry_chars,
    manifest_of,
    manifest_room,
    select_members,
)

MAX_FILES = 200
MAX_TEXT_BYTES = 200 * 1024


class SnapshotError(Exception):
    """A repository that cannot be read. The code is what reaches the prompt and the log."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class SnapshotFile(TypedDict):
    """One file of the snapshot: its path below the repository root, its size and its text."""

    path: str
    bytes: int
    content: str


class Snapshot(TypedDict):
    """The bounded file set read from one archive and the manifest of every file considered;
    ``chars`` is what its files and its manifest take in a run's context JSON."""

    files: list[SnapshotFile]
    truncated: bool
    text_bytes: int
    chars: int
    manifest: list[ManifestEntry]
    manifest_omitted: int


def file_chars(file: SnapshotFile) -> int:
    """What one file takes in the context JSON, with the separator before it."""
    return len(json.dumps(file, ensure_ascii=False)) + 2


def _is_text(payload: bytes) -> bool:
    return b"\x00" not in payload


def _least_chars(relative: str, size: int) -> int:
    """The fewest characters a file of ``size`` bytes can take in the context JSON: UTF-8 spends at
    most four bytes on a character and JSON never shortens one, so a file whose least does not fit
    is skipped without being extracted."""
    return file_chars({"path": relative, "bytes": size, "content": ""}) + -(-size // 4)


def _text(archive: tarfile.TarFile, member: tarfile.TarInfo) -> tuple[str, int] | None:
    """A member's text and its size in bytes; ``None`` for one that cannot be read or is binary."""
    handle = archive.extractfile(member)
    if handle is None:
        return None
    payload = handle.read()
    if not _is_text(payload):
        return None
    try:
        return payload.decode("utf-8"), len(payload)
    except UnicodeDecodeError:
        return payload.decode("utf-8", errors="replace"), len(payload)


def read_snapshot(
    archive_bytes: bytes,
    *,
    budget_chars: int | None = None,
    focus: Sequence[str] = (),
    exclude: Sequence[str] = (),
) -> Snapshot:
    """Extract the bounded, ordered file set from one tarball, with the manifest of every file
    considered. ``focus`` and ``exclude`` are the board link's globs (``select_members``).

    The manifest takes its room of ``budget_chars`` first (``manifest_room``), and the files share
    what it leaves. A file that would take the text past ``MAX_TEXT_BYTES`` or the files past that
    room is skipped and reading goes on with the next, so one large file no longer hides every
    file after it; only ``MAX_FILES`` ends the reading. ``truncated`` says that a file was left
    out either way.
    """
    try:
        # Opened apart from the `with` below, so only a failed open is malformed_archive.
        archive = tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz")  # noqa: SIM115 - see above
    except (tarfile.TarError, OSError) as exc:
        raise SnapshotError("malformed_archive") from exc
    files: list[SnapshotFile] = []
    sent: set[int] = set()
    used_bytes = 0
    used_chars = 0
    truncated = False
    with archive:
        selected = select_members(archive, focus=focus, exclude=exclude)
        listed, manifest_chars = manifest_room(selected, budget_chars)
        room = None if budget_chars is None else budget_chars - manifest_chars
        for index, (_key, member, relative) in enumerate(selected):
            if len(files) >= MAX_FILES:
                truncated = True
                break
            least = _least_chars(relative, member.size)
            if used_bytes + member.size > MAX_TEXT_BYTES or (
                room is not None and used_chars + least > room
            ):
                truncated = True
                continue
            text = _text(archive, member)
            if text is None:
                continue
            content, size = text
            file: SnapshotFile = {"path": relative, "bytes": size, "content": content}
            cost = file_chars(file)
            if room is not None and used_chars + cost > room:
                truncated = True
                continue
            files.append(file)
            sent.add(index)
            used_bytes += size
            used_chars += cost
    manifest = manifest_of(selected, listed, sent)
    return {
        "files": files,
        "truncated": truncated,
        "text_bytes": used_bytes,
        "chars": used_chars + sum(manifest_entry_chars(entry) for entry in manifest),
        "manifest": manifest,
        "manifest_omitted": len(selected) - listed,
    }
