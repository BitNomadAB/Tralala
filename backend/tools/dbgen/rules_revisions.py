"""The rules that compare the schema after each revision with the one before it: no revision loses
a CHECK or a trigger by accident.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .rules import CHECKS_DROPPED_BY_DESIGN, TRIGGERS_DROPPED_BY_DESIGN
from .rules_check_sql import check_columns


@dataclass(frozen=True, slots=True)
class TableChecks:
    """A table's column names, the expressions of its CHECKs and the names of its triggers, as
    they stand after a revision."""

    columns: tuple[str, ...]
    checks: tuple[str, ...]
    triggers: tuple[str, ...] = ()


# Per chain, in the order the revisions apply: (revision, table -> its CHECKs after it).
type RevisionCheck = tuple[str, Mapping[str, TableChecks]]
type RevisionChecks = Sequence[RevisionCheck]
type CheckHistory = Mapping[str, RevisionChecks]


def _read_columns(table: TableChecks) -> frozenset[str]:
    """The table's columns that some CHECK reads (lower case, as ``check_columns`` gives them)."""
    names = frozenset[str]().union(*(check_columns(check) for check in table.checks))
    return names & {column.lower() for column in table.columns}


def _lost_checks(before: TableChecks, after: TableChecks) -> str | None:
    """How ``after`` holds less than ``before`` did, or None."""
    still_there = {column.lower() for column in after.columns}
    lost = sorted((_read_columns(before) & still_there) - _read_columns(after))
    if lost:
        return f"without a CHECK on {', '.join(lost)}, which one held before it"
    # A CHECK that read a column the revision dropped goes with the column.
    gone = {column.lower() for column in before.columns} - still_there
    kept = [check for check in before.checks if not check_columns(check) & gone]
    if len(after.checks) < len(kept):
        return f"with {len(after.checks)} CHECK(s) where it had {len(kept)}"
    return None


def rule_revisions_keep_their_checks(
    history: CheckHistory,
    exempt: Mapping[tuple[str, str], str] = CHECKS_DROPPED_BY_DESIGN,
) -> list[str]:
    """No revision leaves a table it keeps with fewer CHECKs, or a column it keeps without the
    CHECK it had, unless ``exempt`` names it; every entry still names a revision that does."""
    problems: list[str] = []
    needed: set[tuple[str, str]] = set()
    for chain, revisions in history.items():
        previous: Mapping[str, TableChecks] = {}
        for revision, tables in revisions:
            for name, before in previous.items():
                now = tables.get(name)
                lost = None if now is None else _lost_checks(before, now)
                if lost is None:
                    continue
                if (chain, revision) in exempt:
                    needed.add((chain, revision))
                    continue
                problems.append(
                    f"{chain}: revision {revision} leaves {name} {lost}; a rebuild by"
                    " batch_alter_table drops an unnamed CHECK, so declare it again (by name, in"
                    " table_args), or list the revision on CHECKS_DROPPED_BY_DESIGN in"
                    " tools/dbgen/rules.py with the reason"
                )
            previous = tables
    problems.extend(
        f"{chain}: revision {revision} is on CHECKS_DROPPED_BY_DESIGN, but it drops no CHECK;"
        " remove the entry from tools/dbgen/rules.py"
        for chain, revision in exempt
        if chain in history and (chain, revision) not in needed
    )
    return problems


def rule_revisions_keep_their_triggers(
    history: CheckHistory,
    exempt: Mapping[tuple[str, str], str] = TRIGGERS_DROPPED_BY_DESIGN,
) -> list[str]:
    """No revision leaves a table it keeps without a trigger it had, unless ``exempt`` names it;
    every entry still names a revision that does."""
    problems: list[str] = []
    needed: set[tuple[str, str]] = set()
    for chain, revisions in history.items():
        previous: Mapping[str, TableChecks] = {}
        for revision, tables in revisions:
            for name, before in previous.items():
                now = tables.get(name)
                lost = [] if now is None else sorted(set(before.triggers) - set(now.triggers))
                if not lost:
                    continue
                if (chain, revision) in exempt:
                    needed.add((chain, revision))
                    continue
                problems.append(
                    f"{chain}: revision {revision} leaves {name} without its trigger(s)"
                    f" {', '.join(lost)}; a rebuild by batch_alter_table drops a table's triggers,"
                    " so create them again in the same revision, or list the revision on"
                    " TRIGGERS_DROPPED_BY_DESIGN in tools/dbgen/rules.py with the reason"
                )
            previous = tables
    problems.extend(
        f"{chain}: revision {revision} is on TRIGGERS_DROPPED_BY_DESIGN, but it drops no trigger;"
        " remove the entry from tools/dbgen/rules.py"
        for chain, revision in exempt
        if chain in history and (chain, revision) not in needed
    )
    return problems
