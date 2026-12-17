"""The record of every revision file's digest, and the rule that holds the files to it.

**A recorded revision never changes unseen (DA037).** dbgen migrates an empty database, which
always runs a revision's current text, while a database already at that revision never runs it
again: an edited released revision drifts silently. ``tools/dbgen/revisions.json`` records a
SHA-256 of every revision file (line endings aside), and every run, ``--check`` included, compares
the files with it: a changed, a new and a vanished revision each stop the build until the record
says so. ``python -m tools.dbgen --record-revisions`` writes the record from the files as they are;
it is the deliberate step for a new revision and for one changed before it was released, and the
record's diff shows a reviewer which revision changed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Final

REVISIONS_RECORD: Final = "tools/dbgen/revisions.json"
RECORD_REVISIONS: Final = "python -m tools.dbgen --record-revisions"
_RECORD_HOW: Final = (
    " If it is a new revision, or one not yet released (its branch is not merged) that was changed"
    f" on purpose, record it: run {RECORD_REVISIONS} in backend/ and commit {REVISIONS_RECORD}"
    " with it. A released revision is never edited (AGENTS.md rule 9): undo the change and put it"
    " in a new revision."
)


def revision_digest(content: bytes) -> str:
    """The SHA-256 of a revision file; a CRLF checkout hashes like an LF one."""
    return hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()


def rule_revisions_as_recorded(
    recorded: Mapping[str, str], current: Mapping[str, str]
) -> list[str]:
    """Every revision file (path under ``migrations/`` -> digest) is recorded with its digest,
    and every recorded one still exists."""
    problems: list[str] = []
    for path, digest in sorted(current.items()):
        if path not in recorded:
            problems.append(f"{path} is not recorded in {REVISIONS_RECORD}.{_RECORD_HOW}")
        elif recorded[path] != digest:
            problems.append(
                f"{path} changed after it was recorded in {REVISIONS_RECORD}, and a database"
                f" already at that revision never runs its new text.{_RECORD_HOW}"
            )
    problems.extend(
        f"{path} is recorded in {REVISIONS_RECORD} but no longer exists; a released revision is"
        " never removed or renamed. If it was never released, record the revisions again: run"
        f" {RECORD_REVISIONS} in backend/."
        for path in sorted(recorded)
        if path not in current
    )
    return problems
