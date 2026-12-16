"""A run's entry is the typed ``RunEntry``: ``serialize_run`` answers exactly its keys, its columns
first in the order the API has always answered them, each as stored but its error and autonomy."""

from __future__ import annotations

from dataclasses import asdict, fields

from app.db.generated.board import DiscussionRunsRow
from app.services.runs_views import RunEntry, serialize_run
from tests.unit.fakes.board import BOARD_ID
from tests.unit.test_discussion_services import run_row, world

# The reader's error (``global_roles.failure_error``) and autonomy as a boolean.
RECOMPUTED = ("error", "autonomy")


def columns() -> list[str]:
    return [field.name for field in fields(DiscussionRunsRow)]


def entry_of(run: DiscussionRunsRow, *, with_rounds: bool = True) -> RunEntry:
    w = world("alpha")
    with w.store.reader(BOARD_ID) as repos:
        return serialize_run(repos, run, with_rounds=with_rounds)


def test_a_run_answers_exactly_its_keys_with_its_rounds_last() -> None:
    entry = entry_of(run_row())
    assert set(entry) == RunEntry.__required_keys__
    assert RunEntry.__optional_keys__ == frozenset()
    assert list(entry) == [*columns(), "rounds"]


def test_each_column_is_answered_as_stored_but_error_and_autonomy() -> None:
    run = run_row(status="stopped").__replace__(autonomy=1, error="worker_crashed")
    answered = dict(entry_of(run, with_rounds=False))
    stored = {name: value for name, value in asdict(run).items() if name not in RECOMPUTED}
    assert {name: answered[name] for name in stored} == stored
    assert (answered["autonomy"], answered["error"], answered["rounds"]) == (
        True,
        "worker_crashed",
        [],
    )
