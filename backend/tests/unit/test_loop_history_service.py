"""LoopHistoryService on the in-memory fakes: finalization writes one hashed, self-contained
snapshot and completes the Loop, a second finalization returns the same record, a comment
written on its Ticket afterwards never changes the snapshot or its hash, and the legacy import
stores a reference that is never a Loop."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from app.api.v1.history import history_filters
from app.core.context import ActorContext
from app.core.dates import Clock
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailure
from app.db.generated.board import AttachmentsRow, CommentsRow, LoopNotesRow, LoopQaResultsRow
from app.schemas.loop_history import HistorySummary, LegacyImportRequest
from app.schemas.subresources import CommentCreate
from app.services.comments import CommentService
from app.services.loop_history import (
    LEGACY_LABEL,
    HistoryFilters,
    LoopHistoryService,
    canonical,
    fts_query,
    record_entry,
    summary_entry,
)
from tests.unit.clocks import clock_at, moment
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    card_row,
    document_row,
    list_row,
    loop_row,
    qa_cycle_row,
)
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, RegistryState
from tests.unit.test_subresource_services import Queue

NOW = "2026-11-03T10:00:00Z"
LOOP = "loop-a"
ADA = ActorContext(
    actor_id="actor-1", actor_type="user", actor_name="Ada", scopes=frozenset({"boards:write"})
)
BOT = ActorContext(
    actor_id="bot", actor_type="agent", actor_name="Bot", scopes=frozenset({"boards:write"})
)


@dataclass
class Files:
    root: Path

    def attachments_dir(self, board_id: str) -> Path:
        return self.root / board_id


@dataclass
class Index:
    fts: bool = False

    def fts_available(self, board_id: str) -> bool:
        del board_id
        return self.fts


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"id-{self.issued}"


def make(
    tmp_path: Path, *, fts: bool = False, clock: Clock | None = None, ids: Ids | None = None
) -> tuple[LoopHistoryService, BoardState, FakeBoardUnitOfWork]:
    state = BoardState()
    state.loops[LOOP] = loop_row(LOOP, stage="qa")
    state.lists["list-a"] = list_row("list-a", LOOP, 1)
    state.cards["card-1"] = card_row("card-1", "list-a", LOOP)
    store = FakeBoardUnitOfWork(state)
    service = LoopHistoryService(
        FakeBoardChecks(),
        store,
        Files(tmp_path),
        Index(fts),
        clock=clock or clock_at(NOW),
        new_id=ids or Ids(),
    )
    return service, state, store


def ticking(*texts: str) -> Clock:
    """A clock that gives the moments ``texts`` name, one a call, then stays at the last."""
    moments = [moment(text) for text in texts]
    return lambda: moments.pop(0) if len(moments) > 1 else moments[0]


def finalize(
    service: LoopHistoryService, store: FakeBoardUnitOfWork, **extra: str | None
) -> dict[str, object]:
    with store.writer(BOARD_ID) as repos:
        return service.finalize(
            repos,
            LOOP,
            actor=ADA,
            qa_approval_id=extra.get("qa_approval_id", "approval-1"),
            attestation={"by": "Ada"},
            board_id=BOARD_ID,
        )


def test_finalization_needs_an_accepted_qa(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    with pytest.raises(Conflict) as refused:
        finalize(service, store, qa_approval_id=None)
    assert refused.value.code == "qa_incomplete"
    assert state.history == {}


def test_finalization_completes_the_loop_with_a_hashed_snapshot(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    before = state.loops[LOOP].version
    record = finalize(service, store)
    loop = state.loops[LOOP]
    (stored,) = state.history.values()
    assert (loop.stage, loop.completed_at, loop.history_id) == ("completed", NOW, stored.id)
    assert loop.version == before + 1
    assert stored.content_hash == hashlib.sha256(stored.envelope_json.encode()).hexdigest()
    envelope = json.loads(stored.envelope_json)
    assert envelope["loop"]["completed_at"] == NOW
    assert envelope["qa_attestation"] == {"by": "Ada"}
    assert [ticket["id"] for ticket in envelope["delivery"]["tickets"]] == ["card-1"]
    assert record["envelope"] == envelope
    assert "envelope_json" not in record
    assert "search_text" not in record
    assert [entry.action for entry in state.activity] == ["loop.completed"]


def test_finalization_carries_the_loops_notes_and_searches_them(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    state.notes.append(
        LoopNotesRow(
            id="note-1",
            loop_id=LOOP,
            author_actor_id="bot",
            author_actor_type="agent",
            author_name="Bot",
            content="Merged as fe2a91; deployed to staging.",
            content_sha256="0" * 64,
            created_at=NOW,
            human_content=None,
        )
    )
    finalize(service, store)
    (stored,) = state.history.values()
    assert json.loads(stored.envelope_json)["notes"] == [
        {
            "id": "note-1",
            "author_actor_id": "bot",
            "author_actor_type": "agent",
            "author_name": "Bot",
            "content": "Merged as fe2a91; deployed to staging.",
            "created_at": NOW,
        }
    ]
    assert "deployed to staging" in stored.search_text


def test_a_second_finalization_returns_the_same_record(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    first = finalize(service, store)
    second = finalize(service, store)
    assert first["id"] == second["id"]
    assert len(state.history) == 1


def test_a_comment_written_after_completion_leaves_the_snapshot_and_its_hash_alone(
    tmp_path: Path,
) -> None:
    service, state, store = make(tmp_path)
    for comment_id, content in (("early", "Built as planned."), ("older", "Needs a review.")):
        state.comments[comment_id] = CommentsRow(
            id=comment_id,
            card_id="card-1",
            actor_id="actor-1",
            content=content,
            created_at="2026-11-03T09:00:00Z",
            updated_at="2026-11-03T09:00:00Z",
            human_content=None,
        )
    record = finalize(service, store)
    (stored,) = state.history.values()
    sealed = (stored.envelope_json, stored.content_hash, stored.search_text)
    ids = iter(["later", "log-1", "log-2"])
    comments = CommentService(
        FakeBoardChecks(),
        store,
        FakeRegistryUnitOfWork(RegistryState()),
        mentions=Queue(),
        clock=lambda: datetime(2026, 11, 3, 11, 0, tzinfo=UTC),
        new_id=lambda: next(ids),
    )
    later = "Superseded by L-7, which replaced this work."
    writer = ADA.__replace__(scopes=frozenset({"comments:write"}))
    comments.create(writer, BOARD_ID, card_id="card-1", payload=CommentCreate(content=later))
    comments.update(
        writer, BOARD_ID, comment_id="older", payload=CommentCreate(content="Reviewed; see L-7.")
    )
    assert (stored.envelope_json, stored.content_hash, stored.search_text) == sealed
    assert state.history[stored.id] == stored
    assert stored.content_hash == hashlib.sha256(stored.envelope_json.encode()).hexdigest()
    # The history view is the record: it holds the comments as they were at completion and not
    # the later one. The live Ticket holds them all and marks what was written after completion.
    envelope = service.existing(BOARD_ID, loop_id=LOOP)["envelope"]
    assert envelope == record["envelope"]
    assert envelope == service.detail(BOARD_ID, history_id=stored.id)["envelope"]
    kept = json.loads(stored.envelope_json)["delivery"]["comments"]
    assert [c["content"] for c in kept] == ["Built as planned.", "Needs a review."]
    marks = [
        (c["id"], c["after_loop_completed"]) for c in comments.list(BOARD_ID, card_id="card-1")
    ]
    assert marks == [("early", False), ("older", True), ("later", True)]


def attachment(
    state: BoardState, attachment_id: str, data: bytes, *, sha: str | None = None
) -> None:
    state.attachments[attachment_id] = AttachmentsRow(
        id=attachment_id,
        card_id="card-1",
        discussion_id=None,
        message_id=None,
        original_filename=f"{attachment_id}.txt",
        stored_filename=f"stored-{attachment_id}",
        content_type="text/plain",
        size_bytes=len(data),
        sha256=sha or hashlib.sha256(data).hexdigest(),
        uploaded_by_actor_id="actor-1",
        created_at=NOW,
        deleted_at=None,
    )


def test_evidence_is_embedded_only_when_its_bytes_match_and_the_manifest_says_so(
    tmp_path: Path,
) -> None:
    service, state, store = make(tmp_path)
    directory = tmp_path / BOARD_ID
    directory.mkdir()
    (directory / "stored-good").write_bytes(b"good")
    (directory / "stored-tampered").write_bytes(b"changed")
    attachment(state, "good", b"good")
    attachment(state, "tampered", b"original")
    finalize(service, store)
    inclusion = {row.filename: row.inclusion for row in state.artifacts}
    assert inclusion == {"good.txt": "included", "tampered.txt": "excluded"}
    (stored,) = state.history.values()
    manifest = json.loads(stored.envelope_json)["assets"]["manifest"]
    assert {entry["filename"]: entry["inclusion"] for entry in manifest} == inclusion
    # The hash is of the final text, after the manifest was marked.
    assert stored.content_hash == hashlib.sha256(stored.envelope_json.encode()).hexdigest()


def test_existing_and_detail_read_the_stored_snapshot(tmp_path: Path) -> None:
    service, _, store = make(tmp_path)
    with pytest.raises(NotFound):
        service.existing(BOARD_ID, loop_id=LOOP)
    record = finalize(service, store)
    assert service.existing(BOARD_ID, loop_id=LOOP)["id"] == record["id"]
    assert service.detail(BOARD_ID, history_id=str(record["id"]))["artifacts"] == []
    with pytest.raises(NotFound):
        service.detail(BOARD_ID, history_id="missing")


def test_search_finds_by_text_and_filters_by_source(tmp_path: Path) -> None:
    service, _, store = make(tmp_path)
    finalize(service, store)
    service.import_legacy(
        ADA, BOARD_ID, LegacyImportRequest(loop_name="Old project", raw_text="payment notes")
    )
    found = service.search(BOARD_ID, HistoryFilters(q="payment"), limit=50, offset=0)
    assert (found["engine"], found["total"]) == ("like", 1)
    native = service.search(BOARD_ID, HistoryFilters(source_kind="native"), limit=50, offset=0)
    assert native["total"] == 1
    everything = service.search(BOARD_ID, HistoryFilters(), limit=1, offset=0)
    assert (everything["total"], everything["has_more"]) == (2, True)


def _dated(service: LoopHistoryService, **dates: str) -> int:
    return service.search(BOARD_ID, HistoryFilters(**dates), limit=50, offset=0)["total"]


@pytest.mark.parametrize(
    ("dates", "total"),
    [
        # A date alone as the start is its day's first moment, as the end its whole day.
        ({"date_from": "2026-11-03"}, 1),
        ({"date_from": "2026-11-04"}, 0),
        ({"date_to": "2026-11-03"}, 1),
        ({"date_to": "2026-11-02"}, 0),
        ({"date_from": "2026-11-03", "date_to": "2026-11-03"}, 1),
        # A timestamp is a moment, in any offset; both ends are included.
        ({"date_from": "2026-11-03T10:00:00Z"}, 1),
        ({"date_from": "2026-11-03T12:00:00+02:00"}, 1),
        ({"date_from": "2026-11-03T10:00:00.500Z"}, 0),
        ({"date_from": "2026-11-03T10:00:01"}, 0),
        ({"date_to": "2026-11-03T10:00:00Z"}, 1),
        ({"date_to": "2026-11-03T10:59:59+01:00"}, 0),
        ({"date_to": "2026-11-03T10:00:00.999Z"}, 1),
        # Blank asks for nothing.
        ({"date_from": "", "date_to": "  "}, 1),
    ],
)
def test_search_reads_its_dates_as_moments(
    tmp_path: Path, dates: dict[str, str], total: int
) -> None:
    service, _, _ = make(tmp_path)
    service.import_legacy(ADA, BOARD_ID, LegacyImportRequest(loop_name="Old", raw_text="notes"))
    assert _dated(service, **dates) == total


@pytest.mark.parametrize(
    "dates",
    [
        {"date_from": "yesterday"},
        {"date_to": "2026-13-01"},
        {"date_to": "03/11/2026"},
        {"date_from": "2026-11-03T25:00:00Z"},
    ],
)
def test_search_refuses_a_date_it_cannot_read_by_name(
    tmp_path: Path, dates: dict[str, str]
) -> None:
    service, _, _ = make(tmp_path)
    with pytest.raises(ValidationFailure, match="must be an ISO 8601 date or timestamp") as refused:
        _dated(service, **dates)
    assert refused.value.details == dates
    assert refused.value.code == "validation_failed"


def test_the_rest_provider_hands_the_filters_on_as_given() -> None:
    assert history_filters() == HistoryFilters()
    assert history_filters(
        q="pay",
        source_kind="native",
        loop_key="L-1",
        qa_status="passed",
        date_from="2026-11-03",
        date_to="tomorrow",
    ) == HistoryFilters(
        q="pay",
        source_kind="native",
        loop_key="L-1",
        qa_status="passed",
        date_from="2026-11-03",
        date_to="tomorrow",
    )


def test_search_uses_the_full_text_index_when_the_board_has_one(tmp_path: Path) -> None:
    service, _, _ = make(tmp_path, fts=True)
    service.import_legacy(ADA, BOARD_ID, LegacyImportRequest(loop_name="Old", raw_text="payments"))
    found = service.search(BOARD_ID, HistoryFilters(q="pay"), limit=50, offset=0)
    assert (found["engine"], found["total"]) == ("fts5", 1)
    assert fts_query('say "hi" there') == '"say"* AND " hi "* AND "there"*'


def test_a_legacy_import_is_a_human_labelled_reference_and_replays_its_key(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path)
    with pytest.raises(Forbidden):
        service.import_legacy(BOT, BOARD_ID, LegacyImportRequest(loop_name="x", raw_text="y"))
    request = LegacyImportRequest(
        loop_name="Old", raw_text="notes", reported_qa_status="passed", idempotency_key="k-1"
    )
    record, replayed = service.import_legacy(ADA, BOARD_ID, request)
    assert replayed is False
    assert record["label"] == LEGACY_LABEL
    assert record["warnings"] == [
        "No document content was supplied",
        "Reported QA status is source information, not a verified Tralala QA result",
    ]
    again, replayed = service.import_legacy(ADA, BOARD_ID, request)
    assert (again["id"], replayed) == (record["id"], True)
    assert len(state.history) == 1
    assert state.loops[LOOP].stage == "qa"


def test_the_same_import_sent_again_later_is_answered_with_the_first_record(
    tmp_path: Path,
) -> None:
    clock = ticking(NOW, "2026-11-04T08:30:00Z")
    service, state, _ = make(tmp_path, clock=clock)
    request = LegacyImportRequest(loop_name="Old", raw_text="notes", idempotency_key="k-1")
    record, _ = service.import_legacy(ADA, BOARD_ID, request)
    again, replayed = service.import_legacy(ADA, BOARD_ID, request.model_copy())
    assert (again["id"], replayed) == (record["id"], True)
    assert (len(state.history), len(state.activity)) == (1, 1)


def test_another_import_under_a_used_key_is_refused_before_anything_is_written(
    tmp_path: Path,
) -> None:
    ids = Ids()
    service, state, _ = make(tmp_path, clock=ticking(NOW, "2026-11-04T08:30:00Z"), ids=ids)
    first = LegacyImportRequest(loop_name="Old", raw_text="notes", idempotency_key="k-1")
    service.import_legacy(ADA, BOARD_ID, first)
    kept = (dict(state.history), list(state.activity), dict(state.idempotency), ids.issued)
    other = first.model_copy(update={"loop_name": "Another project"})
    with pytest.raises(Conflict) as reused:
        service.import_legacy(ADA, BOARD_ID, other)
    assert reused.value.code == "idempotency_key_reused"
    assert reused.value.message == "Idempotency key was already used with a different payload"
    assert (dict(state.history), list(state.activity), dict(state.idempotency)) == kept[:3]
    assert ids.issued == kept[3]


def test_a_key_stored_before_imports_were_compared_still_answers_its_record(
    tmp_path: Path,
) -> None:
    service, state, _ = make(tmp_path, clock=ticking(NOW, "2026-11-04T08:30:00Z"))
    request = LegacyImportRequest(loop_name="Old", raw_text="notes", idempotency_key="k-1")
    record, _ = service.import_legacy(ADA, BOARD_ID, request)
    # Until imports were compared, the record held the hash of the stored envelope, which names
    # the moment of the import, so a later request is not compared with it.
    key = (ADA.actor_id, "k-1")
    stored = state.history[str(record["id"])]
    state.idempotency[key] = state.idempotency[key].__replace__(
        request_hash=stored.content_hash, expires_at=stored.created_at
    )
    other = request.model_copy(update={"loop_name": "Another project"})
    for sent in (request, other):
        again, replayed = service.import_legacy(ADA, BOARD_ID, sent)
        assert (again["id"], replayed) == (record["id"], True)
    assert len(state.history) == 1


def test_canonical_json_is_stable() -> None:
    assert canonical({"b": 1, "a": [2]}) == '{"a":[2],"b":1}'


# --- a Loop without a plan --------------------------------------------------------------------


def run_without_plan(state: BoardState, *, accepted: bool = True) -> None:
    """The Loop runs its one Ticket without a plan; ``accepted`` once a person accepted its work."""
    state.loops[LOOP] = loop_row(LOOP, stage="ready").__replace__(
        implementation_approval_id="approval-0" if accepted else None
    )
    state.cards["card-1"] = state.cards["card-1"].__replace__(
        kind="manual", ticket_key="L-1-UNP-001"
    )


def test_a_loop_without_a_plan_is_completed_without_qa(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    run_without_plan(state)
    record = finalize(service, store, qa_approval_id=None)
    loop = state.loops[LOOP]
    (stored,) = state.history.values()
    assert (loop.stage, loop.completed_at, loop.qa_approval_id) == ("completed", NOW, None)
    assert (stored.qa_status, record["qa_status"], record["without_plan"]) == (
        "not_run",
        "not_run",
        True,
    )
    assert stored.content_hash == hashlib.sha256(stored.envelope_json.encode()).hexdigest()
    envelope = json.loads(stored.envelope_json)
    assert (envelope["loop"]["without_plan"], envelope["loop"]["stage"]) == (True, "ready")
    # The Ticket it was closed without is not done, not open.
    (ticket,) = envelope["delivery"]["tickets"]
    assert (ticket["key"], ticket["kind"], ticket["disposition"]) == (
        "L-1-UNP-001",
        "manual",
        "not_done",
    )


def test_a_loop_without_a_plan_is_completed_only_once_a_person_accepted_its_work(
    tmp_path: Path,
) -> None:
    service, state, store = make(tmp_path)
    run_without_plan(state, accepted=False)
    with pytest.raises(Conflict) as refused:
        finalize(service, store, qa_approval_id=None)
    assert refused.value.code == "approval_required"
    assert state.history == {}
    assert state.loops[LOOP].completed_at is None


def test_a_loop_with_a_plan_still_needs_an_accepted_qa(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    state.loops[LOOP] = loop_row(LOOP, stage="in_progress").__replace__(
        current_plan_id="plan-1", implementation_approval_id="approval-0"
    )
    with pytest.raises(Conflict) as refused:
        finalize(service, store, qa_approval_id=None)
    assert refused.value.code == "qa_incomplete"
    assert state.history == {}


def test_the_envelope_of_a_loop_with_a_plan_keeps_its_keys_and_values(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    state.loops[LOOP] = state.loops[LOOP].__replace__(current_plan_id="plan-1", stage="awaiting_qa")
    record = finalize(service, store)
    (stored,) = state.history.values()
    envelope = json.loads(stored.envelope_json)
    assert sorted(envelope["loop"]) == [
        "completed_at",
        "created_at",
        "created_by_actor_id",
        "created_by_name",
        "goal",
        "id",
        "key",
        "name",
        "sequence",
        "stage",
    ]
    # A Ticket the Loop was completed without is not done, with a plan as without one.
    assert [ticket["disposition"] for ticket in envelope["delivery"]["tickets"]] == ["not_done"]
    assert (stored.qa_status, record["without_plan"]) == ("accepted", False)


def test_a_snapshot_written_with_open_is_read_and_finalized_again_as_it_is(
    tmp_path: Path,
) -> None:
    service, state, store = make(tmp_path)
    state.loops[LOOP] = state.loops[LOOP].__replace__(current_plan_id="plan-1", stage="awaiting_qa")
    finalize(service, store)
    (stored,) = state.history.values()
    # A planned Loop's snapshot from before not_done was written for it says open.
    older = stored.envelope_json.replace('"disposition":"not_done"', '"disposition":"open"')
    assert older != stored.envelope_json
    digest = hashlib.sha256(older.encode()).hexdigest()
    state.history[stored.id] = stored.__replace__(envelope_json=older, content_hash=digest)
    for record in (service.detail(BOARD_ID, history_id=stored.id), finalize(service, store)):
        envelope = TypeAdapter(dict[str, object]).validate_python(record["envelope"])
        delivery = TypeAdapter(dict[str, list[dict[str, object]]]).validate_python(
            envelope["delivery"]
        )
        assert [ticket["disposition"] for ticket in delivery["tickets"]] == ["open"]
        assert record["content_hash"] == digest
    assert state.history[stored.id].envelope_json == older


def test_every_record_says_whether_its_loop_ran_without_a_plan(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    run_without_plan(state)
    closed = finalize(service, store, qa_approval_id=None)
    imported, _ = service.import_legacy(
        ADA, BOARD_ID, LegacyImportRequest(loop_name="Old", raw_text="notes")
    )
    assert (closed["without_plan"], imported["without_plan"]) == (True, False)
    assert service.detail(BOARD_ID, history_id=str(closed["id"]))["without_plan"] is True
    page = service.search(BOARD_ID, HistoryFilters(), limit=50, offset=0)
    listed = TypeAdapter(list[HistorySummary]).validate_python(page["items"])
    assert {item.id: item.without_plan for item in listed} == {
        closed["id"]: True,
        imported["id"]: False,
    }
    # A record written before the key existed says nothing, which is false, here and in the schema.
    stored = state.history[str(closed["id"])]
    older = stored.__replace__(envelope_json='{"loop": {"id": "loop-a"}}')
    empty = stored.__replace__(envelope_json="")
    assert summary_entry(older)["without_plan"] is False
    assert record_entry(empty)["without_plan"] is False
    summary: dict[str, object] = dict(summary_entry(older))
    summary.pop("without_plan")
    assert HistorySummary.model_validate(summary).without_plan is False


def test_fasttrack_verified_qa_status_is_stored_distinctly_in_history(tmp_path: Path) -> None:
    service, state, store = make(tmp_path)
    state.loops[LOOP] = state.loops[LOOP].__replace__(current_plan_id="plan-1", stage="in_progress")
    with store.writer(BOARD_ID) as repos:
        record = service.finalize(
            repos,
            LOOP,
            actor=ADA,
            qa_approval_id="qa-fast",
            attestation={},
            board_id=BOARD_ID,
            qa_status="fasttrack_verified",
        )
    (stored,) = state.history.values()
    assert (stored.qa_status, record["qa_status"], record["without_plan"]) == (
        "fasttrack_verified",
        "fasttrack_verified",
        False,
    )
    envelope = json.loads(stored.envelope_json)
    assert (envelope["loop"]["qa_status"], envelope["loop"]["fasttrack_verified"]) == (
        "fasttrack_verified",
        True,
    )
    assert stored.content_hash == hashlib.sha256(stored.envelope_json.encode()).hexdigest()


def test_a_qa_result_is_stored_as_reported_by_an_agent_or_attested_by_a_person(
    tmp_path: Path,
) -> None:
    service, state, store = make(tmp_path)
    state.qa_cycles["cycle-1"] = qa_cycle_row("cycle-1", LOOP, 1)
    for result_id, actor_type, created_at in (
        ("r-1", "agent", "2026-11-03T09:00:00Z"),
        ("r-2", "user", "2026-11-03T09:30:00Z"),
    ):
        state.qa_results.append(
            LoopQaResultsRow(
                id=result_id,
                cycle_id="cycle-1",
                scenario_id=f"scenario-{result_id}",
                status="passed",
                reason="",
                evidence=f"evidence of {result_id}",
                actor_id=actor_type,
                actor_type=actor_type,
                actor_name=actor_type,
                tested_baseline="",
                instruction_revision=0,
                disposition_approved_by_actor_id=None,
                disposition_note="",
                created_at=created_at,
            )
        )
    finalize(service, store)
    (stored,) = state.history.values()
    results = json.loads(stored.envelope_json)["qa"]["results"]
    assert [(result["scenario_id"], result["source"]) for result in results] == [
        ("scenario-r-1", "reported"),
        ("scenario-r-2", "human_attestation"),
    ]
    assert "evidence of r-2" in stored.search_text.split("\n")


def test_a_documents_payload_is_stored_and_searched_only_when_it_holds_something(
    tmp_path: Path,
) -> None:
    service, state, store = make(tmp_path)
    state.documents.extend(
        [
            document_row("doc-1", LOOP, "analysis", content="Structured").__replace__(
                payload_json='{"risk": "low"}'
            ),
            document_row("doc-2", LOOP, "analysis", revision=2, content="Empty").__replace__(
                payload_json="{}"
            ),
            document_row("doc-3", LOOP, "roadmap", content="Plain"),
        ]
    )
    finalize(service, store)
    (stored,) = state.history.values()
    documents = json.loads(stored.envelope_json)["documents"]
    assert [document["payload"] for document in documents] == [{"risk": "low"}, {}, None]
    lines = stored.search_text.split("\n")
    assert lines[lines.index("Structured") : lines.index("Plain") + 1] == [
        "Structured",
        '{"risk":"low"}',
        "Empty",
        "Plain",
    ]
