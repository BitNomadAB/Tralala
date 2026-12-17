"""MentionService on the in-memory fakes, with the agent call scripted and the work run inline:
a mention queues one job per agent, the answer comes back as the agent's comment exactly once,
and the prompt carries the ticket's context."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from app.core.build import BUILD_UNKNOWN
from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Conflict, NotFound
from app.db.generated.board import (
    AttachmentsRow,
    ChecklistItemsRow,
    ChecklistsRow,
    CommentsRow,
)
from app.db.generated.registry import AgentsRow
from app.schemas.common import COMMENT_MAX_CHARS
from app.services.agents import AgentService, RoleSnapshot
from app.services.events import AGENT_FAILED, EventService
from app.services.mentions import MentionAgents, MentionService
from app.services.mentions_prompt import MENTION_INSTRUCTION, MENTION_INSTRUCTIONS_VERSION
from app.services.mentions_views import serialize_job
from tests.unit.clocks import clock_at
from tests.unit.fakes.board import (
    BOARD_ID,
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    card_row,
    list_row,
    loop_row,
)
from tests.unit.fakes.registry import RegistryState, actor_row, agent_row, registry_unit_of_work
from tests.unit.log_lines import events
from tests.unit.unit_settings import UNIT_SETTINGS

NOW = "2026-11-03T10:00:00Z"
STAMP = "2334d0f1a2b3 2026-12-03"
# The digest of the mention instruction under each version.
MENTION_INSTRUCTION_DIGESTS = {
    1: "a8dc4aaf22a9300122885bbb87473df7257d94735e10cdd212ffb909425182e1",
}
CARD = "card-1"
ADA = ActorContext(
    actor_id="actor-1", actor_type="user", actor_name="Ada", scopes=frozenset({"comments:write"})
)


def agent_service_fits(service: AgentService) -> MentionAgents:
    """Never called: pyright proves that AgentService gives mentions their agents and roles."""
    return service


@dataclass
class Agents:
    names: dict[str, str] = field(default_factory=lambda: {"alpha": "Alpha", "beta": "Beta"})
    broken: set[str] = field(default_factory=set[str])

    def list(self, *, enabled: bool | None = None) -> Sequence[Mapping[str, object]]:
        del enabled
        return [{"id": agent_id, "name": name} for agent_id, name in self.names.items()]

    def role_snapshot(self, agent_id: str) -> RoleSnapshot:
        if agent_id in self.broken:
            raise RuntimeError("no role")
        return {
            "agent_id": agent_id,
            "agent_name": self.names[agent_id],
            "role_template_id": None,
            "role_template_name": "Reviewer",
            "role_template_updated_at": None,
            "role_source": "default",
            "system_prompt": f"You are {agent_id}.",
            "system_prompt_sha256": "0" * 64,
            "snapshot_at": NOW,
        }


@dataclass
class Calls:
    answers: list[Mapping[str, object]] = field(default_factory=list[Mapping[str, object]])
    prompts: list[str] = field(default_factory=list[str])
    systems: list[str] = field(default_factory=list[str])

    def __call__(
        self,
        settings: Settings,
        agent_row: AgentsRow,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
    ) -> Mapping[str, object]:
        del settings, agent_row
        self.systems.append(system_prompt)
        self.prompts.append(messages[0]["content"])
        if not self.answers:
            return {"ok": False, "error": "unreachable"}
        return self.answers.pop(0)


@dataclass
class Directory:
    root: Path

    def attachments_dir(self, board_id: str) -> Path:
        return self.root / board_id


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"id-{self.issued}"


@dataclass
class World:
    state: BoardState
    registry: RegistryState
    calls: Calls
    agents: Agents
    service: MentionService


def world(tmp_path: Path, *, build: str = BUILD_UNKNOWN) -> World:
    state = BoardState()
    state.loops["loop-a"] = loop_row("loop-a")
    state.lists["list-a"] = list_row("list-a", "loop-a", 1, name="Doing")
    state.cards[CARD] = card_row(CARD, "list-a", "loop-a")
    registry = RegistryState()
    for agent_id, name in (("alpha", "Alpha"), ("beta", "Beta")):
        registry.agents[agent_id] = agent_row(agent_id, name=name)
    registry.actors[ADA.actor_id] = actor_row(ADA.actor_id, name="Ada")
    calls = Calls()
    agents = Agents()
    service = MentionService(
        UNIT_SETTINGS,
        FakeBoardChecks(),
        agents,
        FakeBoardUnitOfWork(state),
        registry_unit_of_work(registry),
        Directory(tmp_path),
        call_agent=calls,
        clock=clock_at(NOW),
        new_id=Ids(),
        monotonic=lambda: 0.0,
        background=False,
        build=build,
    )
    return World(state, registry, calls, agents, service)


def comment(w: World, comment_id: str, content: str, *, actor_id: str = "actor-1") -> str:
    w.state.comments[comment_id] = CommentsRow(
        id=comment_id,
        card_id=CARD,
        actor_id=actor_id,
        content=content,
        created_at=NOW,
        updated_at=NOW,
        human_content=None,
    )
    return comment_id


def ok(text: str) -> Mapping[str, object]:
    return {"ok": True, "text": f"  {text}  ", "usage": {"total_tokens": 9}}


def test_a_mention_queues_one_job_per_agent_and_answers_inline(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.calls.answers = [ok("Here."), ok("There.")]
    comment(w, "c-1", "@Alpha and @[Beta], have a look")
    created = w.service.queue(
        ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha and @[Beta], have a look"
    )
    assert len(created) == 2
    jobs = w.state.mention_jobs
    assert {job.status for job in jobs.values()} == {"completed"}
    answers = [c for c in w.state.comments.values() if c.actor_id in {"alpha", "beta"}]
    assert sorted(c.content for c in answers) == ["Here.", "There."]
    assert all(job.response_comment_id for job in jobs.values())
    assert {job.tokens_used for job in jobs.values()} == {9}
    assert w.calls.systems == ["You are alpha.", "You are beta."]


def test_a_completed_mention_records_the_model_that_answered(tmp_path: Path) -> None:
    """The job names the model the provider answered with, so an answer can be traced to it
    after the agent's model is changed."""
    w = world(tmp_path)
    w.calls.answers = [{**ok("Here."), "model": "qwen3-coder-30b"}]
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    job = w.state.mention_jobs[job_id]
    assert (job.status, job.model) == ("completed", "qwen3-coder-30b")
    assert serialize_job(job)["model"] == "qwen3-coder-30b"


def test_a_completed_mention_records_its_instructions_version_and_the_build(
    tmp_path: Path,
) -> None:
    """The versions are those of the process that wrote the answer, which may be newer than the
    one that queued the job: a queued job is resumed after a restart."""
    w = world(tmp_path, build=STAMP)
    w.calls.answers = [ok("Here.")]
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    snapshot = json.loads(w.state.mention_jobs[job_id].role_snapshot_json)
    assert (snapshot["instructions_version"], snapshot["build"]) == (
        MENTION_INSTRUCTIONS_VERSION,
        STAMP,
    )
    # The role the job was queued with stays as it was.
    assert snapshot["system_prompt"] == "You are alpha."
    assert w.calls.prompts[0].endswith(MENTION_INSTRUCTION)


def test_the_mention_instruction_is_the_text_of_its_version() -> None:
    """Changing the words a mentioned agent is told how to answer in raises the version: record
    the new text's digest under the new version."""
    digest = hashlib.sha256(MENTION_INSTRUCTION.encode()).hexdigest()
    assert MENTION_INSTRUCTION_DIGESTS[MENTION_INSTRUCTIONS_VERSION] == digest


def test_a_failed_mention_names_no_model(tmp_path: Path) -> None:
    w = world(tmp_path)
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    assert w.state.mention_jobs[job_id].model is None


def test_an_empty_answer_posts_no_comment_and_fails_the_job_with_its_own_kind(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    w.calls.answers = [ok("   \n  ")]
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    job = w.state.mention_jobs[job_id]
    assert (job.status, job.error, job.response_comment_id) == ("failed", "empty_answer", None)
    assert [c.id for c in w.state.comments.values() if c.actor_id == "alpha"] == []
    answered = serialize_job(job)
    assert (answered["error_reason"], answered["can_retry"]) == (
        "the agent answered with no text",
        True,
    )


def test_an_answer_without_any_text_is_an_empty_answer(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.calls.answers = [{"ok": True, "text": None, "usage": {}}]
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    assert w.state.mention_jobs[job_id].error == "empty_answer"


def test_an_over_long_answer_is_cut_to_a_comment_and_says_so(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.calls.answers = [ok("x" * 300_000)]
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    job = w.state.mention_jobs[job_id]
    assert job.status == "completed"
    answer = w.state.comments[job.response_comment_id or ""].content
    assert len(answer) == COMMENT_MAX_CHARS
    assert answer.startswith("x" * 1000)
    assert answer.endswith(
        "[Cut: the agent's answer had 300000 characters; a comment holds at most 20000.]"
    )


def test_an_answer_that_fits_a_comment_is_kept_whole(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.calls.answers = [ok("y" * COMMENT_MAX_CHARS)]
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    job = w.state.mention_jobs[job_id]
    assert w.state.comments[job.response_comment_id or ""].content == "y" * COMMENT_MAX_CHARS


def test_a_comment_without_a_known_agent_or_on_another_ticket_queues_nothing(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    comment(w, "c-1", "mail me at x@Alpha.com")
    content = "mail me at x@Alpha.com"
    assert w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content=content) == []
    assert w.service.queue(ADA, BOARD_ID, card_id="other", comment_id="c-1", content="@Alpha") == []
    assert w.state.mention_jobs == {}


def test_the_same_comment_mentions_an_agent_once(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.calls.answers = [ok("Once.")]
    comment(w, "c-1", "@Alpha")
    w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    assert w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha") == []
    assert len(w.state.mention_jobs) == 1


def test_an_agent_without_a_usable_role_is_skipped(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.agents.broken.add("alpha")
    comment(w, "c-1", "@Alpha")
    assert w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha") == []


def test_a_failed_call_fails_the_job_and_a_person_may_retry_it(tmp_path: Path) -> None:
    w = world(tmp_path)
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    failed = w.state.mention_jobs[job_id]
    # The call reported an exception's name; the job keeps the class of the failure.
    assert (failed.status, failed.error) == ("failed", "could_not_connect")
    assert serialize_job(failed)["can_retry"] is True
    w.calls.answers = [ok("Second try.")]
    retried = w.service.retry(ADA, BOARD_ID, card_id=CARD, job_id=job_id)
    assert retried["status"] == "completed"
    assert w.state.mention_jobs[job_id].attempts == 2
    with pytest.raises(Conflict):
        w.service.retry(ADA, BOARD_ID, card_id=CARD, job_id=job_id)
    with pytest.raises(NotFound):
        w.service.retry(ADA, BOARD_ID, card_id="other", job_id=job_id)


def test_a_disabled_agent_fails_its_job(tmp_path: Path) -> None:
    w = world(tmp_path)
    w.registry.agents["alpha"] = agent_row("alpha", name="Alpha", enabled=False)
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    assert w.state.mention_jobs[job_id].error == "agent_missing"
    assert w.calls.prompts == []


def test_the_prompt_carries_the_ticket_its_lists_checklists_and_recent_comments(
    tmp_path: Path,
) -> None:
    w = world(tmp_path)
    w.state.checklists["cl-1"] = ChecklistsRow(
        id="cl-1", card_id=CARD, title="Steps", position=1
    )
    w.state.checklist_items["i-1"] = ChecklistItemsRow(
        id="i-1", checklist_id="cl-1", text="Do it", completed=1, position=1
    )
    w.state.attachments["a-1"] = AttachmentsRow(
        id="a-1",
        card_id=CARD,
        original_filename="notes.txt",
        stored_filename="stored-notes",
        content_type="text/plain",
        size_bytes=5,
        sha256="0" * 64,
        uploaded_by_actor_id=ADA.actor_id,
        created_at=NOW,
        deleted_at=None,
        discussion_id=None,
        message_id=None,
    )
    (tmp_path / BOARD_ID).mkdir()
    (tmp_path / BOARD_ID / "stored-notes").write_text("hello", encoding="utf-8")
    comment(w, "c-0", "earlier words")
    comment(w, "c-1", "@Alpha what now?")
    w.calls.answers = [ok("Next.")]
    w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha what now?")
    (prompt,) = w.calls.prompts
    assert "List: Doing" in prompt
    assert "- Steps: [x] Do it" in prompt
    assert "- notes.txt (text/plain, 5 bytes)\n  content:\nhello" in prompt
    assert "Recent comments:\n[Ada · user] earlier words" in prompt
    assert "Comment that mentioned you:\n@Alpha what now?" in prompt


def test_recover_fails_running_jobs_and_resumes_queued_ones(tmp_path: Path) -> None:
    w = world(tmp_path)
    comment(w, "c-1", "@Alpha @Beta")
    w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha @Beta")
    first, second = list(w.state.mention_jobs)
    w.state.mention_jobs[first] = w.state.mention_jobs[first].__replace__(status="running")
    w.state.mention_jobs[second] = w.state.mention_jobs[second].__replace__(
        status="queued", error=None
    )
    w.calls.answers = [ok("Resumed.")]
    assert w.service.recover(BOARD_ID) == 2
    assert w.state.mention_jobs[first].error == "process_restart"
    assert w.state.mention_jobs[second].status == "completed"


def test_list_needs_the_ticket(tmp_path: Path) -> None:
    w = world(tmp_path)
    with pytest.raises(NotFound):
        w.service.list(BOARD_ID, card_id="missing")
    assert w.service.list(BOARD_ID, card_id=CARD) == []


PROVIDER_WORDS = "HTTP 401: invalid key sk-live-1234 for account acme at 10.0.0.9"


def test_a_failed_call_stores_and_sends_its_kind_and_logs_the_providers_words(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The job's row, its activity entry and its Ticket's ``agent_failed`` event carry the class
    of the failure; the provider's words go to the server's log alone."""
    w = world(tmp_path)
    w.service.events = EventService(
        FakeBoardChecks(), FakeBoardUnitOfWork(w.state), clock=clock_at(NOW)
    )
    w.calls.answers = [{"ok": False, "error": PROVIDER_WORDS}]
    comment(w, "c-1", "@Alpha")
    with caplog.at_level(logging.WARNING, logger="tralala"):
        (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    job = w.state.mention_jobs[job_id]
    assert (job.status, job.error) == ("failed", "error_status")
    answered = serialize_job(job)
    assert (answered["error"], answered["error_reason"]) == (
        "error_status",
        "its provider answered with an error status",
    )
    [entry] = [row for row in w.state.activity if row.action == "comment.agent_failed"]
    assert json.loads(entry.changes_json)["error"] == "error_status"
    [failed] = [row for row in w.state.card_events if row.type == AGENT_FAILED]
    assert json.loads(failed.payload_json)["error"] == "error_status"
    stored = [entry.changes_json, failed.payload_json, job.error or ""]
    assert not any("sk-live" in text for text in stored)
    [line] = [line for line in events(caplog.records) if line["event"] == "mention_agent_failed"]
    assert line == {
        "event": "mention_agent_failed",
        "board_id": BOARD_ID,
        "card_id": CARD,
        "job_id": job_id,
        "agent_id": "alpha",
        "kind": "error_status",
        "detail": PROVIDER_WORDS,
    }


def test_a_job_stored_with_the_providers_words_is_answered_with_its_kind(tmp_path: Path) -> None:
    """A job that failed before the rule keeps the call's own error in its row; every reader is
    answered its class, and an error Tralala wrote itself as it is."""
    w = world(tmp_path)
    comment(w, "c-1", "@Alpha")
    (job_id,) = w.service.queue(ADA, BOARD_ID, card_id=CARD, comment_id="c-1", content="@Alpha")
    stored = w.state.mention_jobs[job_id]
    old = serialize_job(stored.__replace__(error=PROVIDER_WORDS))
    assert (old["error"], old["error_reason"]) == (
        "error_status",
        "its provider answered with an error status",
    )
    restarted = serialize_job(stored.__replace__(error="process_restart"))
    assert (restarted["error"], restarted["error_reason"]) == (
        "process_restart",
        "the server restarted while it ran",
    )
    running = serialize_job(stored.__replace__(status="running", error=None))
    assert (running["error"], running["error_reason"]) == (None, None)
    assert [w.service.list(BOARD_ID, card_id=CARD)[0]["error"]] == ["could_not_connect"]
