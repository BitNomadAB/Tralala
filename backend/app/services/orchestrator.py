"""Discussion round engine: one bounded round of agent answers in the standard shape.

Each participant answers with a ``DiscussionAnswer`` (``discussion_answers``), asked and repaired by
``discussion_ask``; the prose is the message's ``content`` and the structure its ``answer_json``.
The engine never decides whether another round should follow; ``RunService`` owns the loop, the
budgets and the run record. The engine checks the run's time budget before each participant, so a
round, the first one included, asks nobody once the run's time is spent (``time_hit``). A
participant whose call failed is a failure of the round and leaves an entry under its own name that
says it could not answer and the class of the reason (``discussion_ask.could_not_answer``); it is
not an answer, so it carries no position and no vote. The round's failures, the run's error and
the ``agent_failed`` event carry that class too (``failure_kinds.failure_kind``); the provider's
own words go only to the server's log, as the line ``discussion_participant_failed``, which only an
administrator reads.

On the global board the organisation's roles answer in their own form (``role_answers``): guidance
and a route, which the engine checks against the overview (``discussion_routes.check_route``) and
keeps on the message (``routing`` in ``answer_json``). After the roles, the round's valid routes
together become the thread's route unless its opener or a person set one, and a routed agent with
an address of its own joins the thread with its role snapshot and is asked in the same round,
through the same call as every participant. A private thread is never routed: the route belongs to
the question it came out of (``DiscussionService.set_route`` refuses one with ``409
route_private``), so a round there keeps no routing on a role's message, writes no route and adds
no participant.

What a round reads and quotes lives in ``orchestrator_briefings``, its values in
``orchestrator_round``, how a turn is kept in ``orchestrator_answers`` and the routing of a global
thread in ``orchestrator_routing``; this module keeps the engine and the round's prompt.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from ..core.build import BUILD_UNKNOWN
from ..core.config import Settings
from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import NotFound
from ..core.identifiers import new_uuid
from ..db.generated.board import (
    DiscussionParticipantsRow,
    DiscussionRunsRow,
    DiscussionThreadsRow,
)
from ..db.generated.registry import AgentsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.registry import RegistryUnitOfWork
from . import runtime
from .agents import RoleSnapshot
from .discussion_answers import answer_instructions, answer_line
from .discussion_ask import (
    STANDARD,
    AnswerCall,
    AnswerFor,
    AnswerForm,
    Asked,
    Asking,
    ask_participant,
    could_not_answer,
)
from .discussion_ask import usage_tokens as usage_tokens  # mentions and the tests read it here
from .discussion_names import InstallationNames, installation_names, known_names
from .discussion_privacy import is_private
from .discussion_routes import joining, merge_routes, reachable_agents, read_route
from .events import (
    AGENT_COMPLETED,
    AGENT_STARTED,
    STATUS_CHANGED,
    Event,
    EventService,
)
from .failure_kinds import AGENT_MISSING, failure_kind
from .global_roles import organisation_agent_ids
from .orchestrator_answers import (
    FailedTurn,
    KeptAnswer,
    completed_payload,
    content_hash,
    keep_message,
    record_failure,
    record_round_event,
    stored_form,
)
from .orchestrator_briefings import board_briefing, quoted, read_round
from .orchestrator_round import (
    RoundOutcome,
    RoundPlace,
    RoundStep,
    Tally,
    is_unanimous,
    turn_identity,
)
from .orchestrator_routing import claimed_routing, join_routed, role_route
from .organisation_overview import OrganisationOverview, organisation_briefing
from .role_answers import ROLE_FORM, role_answer_instructions

logger = logging.getLogger("tralala.discussions")

PARTICIPANT_FAILED = "discussion_participant_failed"
"""The log line of a participant whose call failed: the class of the failure and, as ``detail``,
what the call reported (for an error status, the provider's own words, at most 200 characters)."""


class AgentCall(Protocol):
    """``runtime.call_agent``: one answer from an agent with a verdict read from its text, as a
    ticket comment's mention asks for it."""

    def __call__(
        self,
        settings: Settings,
        agent_row: AgentsRow,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
    ) -> Mapping[str, object]: ...


def prompt(
    ticket: str,
    thread: DiscussionThreadsRow,
    history: str,
    in_round: list[str],
    instructions: str | None = None,
    reference: str | None = None,
) -> dict[str, str]:
    """The round's one message: what the thread is about, the board's reference material the
    thread was opened with (when there was any), its goal, the transcript, the answers earlier in
    the round, then how to answer (the standard's instructions unless a form gives its own)."""
    sections = [ticket]
    if reference:
        sections.append(reference)
    sections.append(f"Discussion goal: {thread.goal}")
    sections.append(f"Transcript so far:\n{history or '(nothing yet)'}")
    if in_round:
        # Agents answer one after another, so each one can respond to what was just said instead of
        # everyone replying to the previous round in parallel.
        sections.append("Answers earlier in this round, before yours:\n" + "\n\n".join(in_round))
    sections.append(answer_instructions() if instructions is None else instructions)
    return {"role": "user", "content": "\n\n".join(sections)}


def answer_form(step: RoundStep, participant: DiscussionParticipantsRow) -> AnswerForm:
    """The organisation's roles answer a global thread in their own form; everyone else, and
    every thread elsewhere, in the standard."""
    on_global = step.place.overview is not None
    is_role = participant.participant_id in step.place.roles
    return ROLE_FORM if on_global and is_role else STANDARD


def participant_prompt(
    step: RoundStep, form: AnswerForm, in_round: Sequence[str]
) -> list[dict[str, str]]:
    """The messages a participant is asked with: the round's one message, with the answers
    earlier in the round and the instructions of its form (a role's own, else the standard's)."""
    instructions = role_answer_instructions() if form is ROLE_FORM else None
    return [
        prompt(
            step.place.briefing,
            step.thread,
            step.history,
            list(in_round),
            instructions,
            reference=step.reference,
        )
    ]


@dataclass(frozen=True, slots=True)
class _Answered:
    """What a participant answered and how long its call took."""

    asked: Asked
    duration_ms: int


class Orchestrator:
    """Runs one bounded round per participant and records explicit positions."""

    def __init__(
        self,
        settings: Settings,
        store: BoardUnitOfWork,
        registry: RegistryUnitOfWork,
        events: EventService | None = None,
        *,
        call_completion: AnswerCall = runtime.call_completion,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
        monotonic: Callable[[], float] = time.monotonic,
        overview: Callable[[], OrganisationOverview] | None = None,
        role_snapshot: Callable[[str], RoleSnapshot] | None = None,
        build: str = BUILD_UNKNOWN,
    ) -> None:
        self.settings = settings
        # The installation's build stamp (``Settings.build``), which every answer records.
        self.build = build
        # What a thread on the global board is told in place of one board: the installation's
        # boards, Loops, repositories, agents and who worked where (``organisation_overview``).
        self.overview = overview
        # The role a routed agent joins a global thread with (AGENTS.md rule 11); without it a
        # routed agent is named on the route but not asked.
        self.role_snapshot = role_snapshot
        self.store = store
        self.registry = registry
        self.events = events
        self._call_completion = call_completion
        self._clock = clock
        self._new_id = new_id
        self._monotonic = monotonic

    def _read_run(self, board_id: str, *, run_id: str) -> DiscussionRunsRow:
        with self.store.reader(board_id) as repos:
            run = repos.runs.get(run_id)
        if run is None:
            raise NotFound("Discussion run not found")
        return run

    def _run_state(self, board_id: str, *, run_id: str) -> tuple[str, int]:
        run = self._read_run(board_id, run_id=run_id)
        return run.status, run.tokens_used

    def _time_spent(self, step: RoundStep) -> bool:
        """Whether the run's time budget is spent: the time of its earlier rounds and of this
        round so far, against the budget."""
        if step.time_budget_ms is None:
            return False
        in_round = int((self._monotonic() - step.started) * 1000)
        return step.elapsed_before_ms + in_round > step.time_budget_ms

    def _emit(self, board_id: str, event: Event | None) -> None:
        if event is not None and self.events is not None:
            self.events.publish(board_id, event)

    def _record(
        self, repos: BoardRepositories, discussion_id: str, type: str, payload: Mapping[str, object]
    ) -> Event | None:
        return record_round_event(self.events, repos, discussion_id, type, payload)

    def _place(self, board_id: str, title: str) -> RoundPlace:
        """What a thread on no Ticket is about: on the global board the organisation's overview
        (when one is wired in) and which participants answer as its roles, on any other board the
        board itself."""
        with self.registry.reader() as registry:
            board = registry.boards.get(board_id)
            roles = frozenset(organisation_agent_ids(registry))
        if board is not None and board.is_global == 1 and self.overview is not None:
            overview = self.overview()
            return RoundPlace(organisation_briefing(overview, title), overview, roles)
        return RoundPlace(board_briefing(board, title))

    def _names(self) -> InstallationNames:
        """The installation's project boards, repositories and agents by name, read once a
        round."""
        with self.registry.reader() as registry:
            return installation_names(
                registry.boards.all(),
                registry.code_repositories.all(),
                registry.agents.listing(contains=None, enabled=None),
            )

    def run_round(
        self,
        board_id: str,
        *,
        discussion_id: str,
        run_id: str,
        round_number: int,
        token_budget: int | None,
    ) -> RoundOutcome:
        """Execute one round and report what happened; the caller decides what comes next."""
        started = self._monotonic()
        with self.registry.reader() as registry:
            board = registry.boards.get(board_id)
        with self.store.reader(board_id) as repos:
            material = read_round(repos, discussion_id, board)
        thread, participants, ticket = material.thread, material.participants, material.ticket
        place = RoundPlace(ticket) if ticket is not None else self._place(board_id, thread.title)

        run = self._read_run(board_id, run_id=run_id)
        step = RoundStep(
            board_id=board_id,
            run_id=run_id,
            round_number=round_number,
            token_budget=token_budget,
            tokens_before=run.tokens_used,
            time_budget_ms=(
                None if run.time_budget_seconds is None else run.time_budget_seconds * 1000
            ),
            elapsed_before_ms=run.elapsed_ms,
            started=started,
            thread=thread,
            history=material.history,
            place=place,
            names=self._names(),
            reference=material.reference,
        )
        tally = Tally()
        for participant in participants:
            if not self._ask(step, participant, tally):
                break
        # A private thread is never routed: its question holds the route.
        overview = None if is_private(thread) else place.overview
        stopped_early = tally.interrupted is not None or tally.budget_hit or tally.time_hit
        if overview is not None and not stopped_early:
            joined = self._route(step, tally, overview)
            for participant in joined:
                if not self._ask(step, participant, tally):
                    break
            participants = [*participants, *joined]

        with self.store.reader(board_id) as repos:
            votes = repos.votes.newest_first(discussion_id)
        latest: dict[str, str] = {}
        for vote in votes:
            latest.setdefault(vote.participant_id, vote.position)
        # A round the time budget cut short did not hear everyone, so it agrees on nothing.
        unanimous = not tally.time_hit and is_unanimous(
            latest,
            participants,
            mode=thread.mode,
            prior_answers=material.prior_answers,
            tally=tally,
        )
        return {
            "round_number": round_number,
            "answers": tally.answers,
            "repeats": tally.repeats,
            "failures": tally.failures,
            "tokens": tally.tokens,
            "elapsed_ms": int((self._monotonic() - started) * 1000),
            "interrupted": tally.interrupted,
            "budget_hit": tally.budget_hit,
            "time_hit": tally.time_hit,
            "unanimous": unanimous,
            "participants": len(participants),
            "latest_positions": [
                {"participant_id": key, "position": value} for key, value in latest.items()
            ],
            "card_id": thread.card_id,
        }

    def _ask(self, step: RoundStep, participant: DiscussionParticipantsRow, tally: Tally) -> bool:
        """Ask one participant and keep its answer; False when the round must stop (the run was
        paused or stopped, or the token or the time budget is spent)."""
        form = answer_form(step, participant)
        messages = participant_prompt(step, form, tally.in_round)
        if not self._may_ask(step, tally):
            return False
        answered = self._call(step, participant, tally, form, messages)
        if answered is None:
            return True
        return self._keep(step, participant, tally, answered)

    def _may_ask(self, step: RoundStep, tally: Tally) -> bool:
        """Whether the run still runs and has time left; the tally says why when it does not."""
        status, _ = self._run_state(step.board_id, run_id=step.run_id)
        if status != "running":
            tally.interrupted = status
            return False
        if self._time_spent(step):
            tally.time_hit = True
            return False
        return True

    def _call(
        self,
        step: RoundStep,
        participant: DiscussionParticipantsRow,
        tally: Tally,
        form: AnswerForm,
        messages: list[dict[str, str]],
    ) -> _Answered | None:
        """The participant's agent asked with ``messages``; ``None`` when it could not answer,
        which the round keeps as that participant's failure."""
        board_id = step.board_id
        discussion_id = step.thread.id
        with self.registry.reader() as registry:
            agent = registry.agents.get(participant.participant_id)
        identity = turn_identity(step, participant)
        if agent is None:
            self._failed(step, participant, tally, identity, AGENT_MISSING, duration_ms=0)
            return None
        with self.store.writer(board_id) as repos:
            started_event = self._record(repos, discussion_id, AGENT_STARTED, identity)
            # What people and keys wrote in the thread so far, and who its role agents are.
            written = repos.messages.for_thread(discussion_id)
            roles = {row.participant_id for row in repos.participants.for_thread(discussion_id)}
        self._emit(board_id, started_event)
        known = known_names(step.thread, written, roles, step.names)
        call_started = self._monotonic()
        asked = ask_participant(
            self._call_completion,
            self.settings,
            agent,
            Asking(
                system_prompt=participant.system_prompt,
                messages=messages,
                about=AnswerFor(discussion_id, participant.participant_id, step.round_number),
                form=form,
                known=known,
            ),
        )
        duration_ms = int((self._monotonic() - call_started) * 1000)
        if not asked["ok"]:
            error = str(asked["error"])
            self._failed(step, participant, tally, identity, error, duration_ms=duration_ms)
            return None
        return _Answered(asked, duration_ms)

    def _keep(
        self,
        step: RoundStep,
        participant: DiscussionParticipantsRow,
        tally: Tally,
        answered: _Answered,
    ) -> bool:
        """The answer recorded: its message and vote unless it repeats the participant's last
        text, its tokens on the run and its events; False when the token budget is spent."""
        asked = answered.asked
        routing = claimed_routing(step, asked["claim"], tally)
        stored = stored_form(asked["answer"], routing, self.build)
        tally.in_round.append(
            quoted(
                participant.display_name, "agent", answer_line(asked["answer"]), asked["content"]
            )
        )
        digest = content_hash(asked["content"])
        tally.tokens += asked["tokens"]
        now = iso_utc(self._clock())
        kept = KeptAnswer(
            step, participant, asked, answered.duration_ms, stored, routing, digest, now
        )
        with self.store.writer(step.board_id) as repos:
            message_event, vote_event = keep_message(
                repos, kept, tally, new_id=self._new_id, events=self.events
            )
            repos.runs.add_tokens(step.run_id, asked["tokens"])
            completed_event = self._record(
                repos,
                step.thread.id,
                AGENT_COMPLETED,
                completed_payload(kept, duplicate=message_event is None),
            )
        self._emit(step.board_id, message_event)
        self._emit(step.board_id, vote_event)
        self._emit(step.board_id, completed_event)
        if step.token_budget is not None and step.tokens_before + tally.tokens > step.token_budget:
            tally.budget_hit = True
            return False
        return True

    def _failed(
        self,
        step: RoundStep,
        participant: DiscussionParticipantsRow,
        tally: Tally,
        identity: Mapping[str, object],
        error: str,
        *,
        duration_ms: int,
    ) -> None:
        """A participant that could not answer: the round counts it as a failure, and the thread
        keeps an entry under its name that says, in plain words, that it could not answer and the
        class of the reason (``could_not_answer``). The round's failure and the ``agent_failed``
        event carry that class (``failure_kind``), never the error itself, which may hold the
        provider's own words: those go to the server's log alone. The entry is not an answer: no
        position, no vote, no digest."""
        board_id = step.board_id
        discussion_id = step.thread.id
        kind = failure_kind(error)
        logger.warning(
            PARTICIPANT_FAILED,
            extra={
                "board_id": board_id,
                "discussion_id": discussion_id,
                "participant_id": participant.participant_id,
                "round_number": step.round_number,
                "kind": kind,
                "detail": error,
            },
        )
        tally.failures.append({"agent": participant.display_name, "error": kind})
        message_id = self._new_id()
        content = could_not_answer(participant.display_name, error)
        with self.store.writer(board_id) as repos:
            failed = FailedTurn(
                step,
                participant,
                identity,
                kind,
                duration_ms,
                message_id,
                content,
                iso_utc(self._clock()),
            )
            message_event, failed_event = record_failure(repos, failed, self.events)
        self._emit(board_id, message_event)
        self._emit(board_id, failed_event)

    def _route(
        self, step: RoundStep, tally: Tally, overview: OrganisationOverview
    ) -> Sequence[DiscussionParticipantsRow]:
        """After the roles answered a global thread: their valid routes together become the
        thread's route unless its opener or a person set one (a role moderates, it never decides),
        and the routed agents with an address of their own that do not take part yet join it, so
        this round asks them. Returns the participants who joined."""
        board_id = step.board_id
        discussion_id = step.thread.id
        merged = merge_routes(tally.routes)
        now = iso_utc(self._clock())
        routed_event: Event | None = None
        with self.store.writer(board_id) as repos:
            thread = repos.threads.get(discussion_id)
            if thread is None:
                return []
            thread, routed = role_route(repos, thread, merged, now)
            if routed is not None:
                routed_event = self._record(repos, discussion_id, STATUS_CHANGED, routed)
            in_force = read_route(thread.route_json)
            present = [row.participant_id for row in repos.participants.for_thread(discussion_id)]
        self._emit(board_id, routed_event)
        wanted = reachable_agents(in_force, overview)
        snapshot = self.role_snapshot
        snapshots = joining(wanted, present, snapshot) if snapshot is not None else []
        joined: list[DiscussionParticipantsRow] = []
        if snapshots:
            with self.store.writer(board_id) as repos:
                joined = join_routed(repos, snapshots, discussion_id, new_id=self._new_id, now=now)
        if tally.routes or joined:
            logger.info(
                "global_thread_routed",
                extra={
                    "board_id": board_id,
                    "discussion_id": discussion_id,
                    "source": thread.route_source,
                    "boards": len(in_force["boards"]),
                    "repositories": len(in_force["repositories"]),
                    "agents": len(in_force["agents"]),
                    "struck": tally.struck,
                    "joined": len(joined),
                },
            )
        return joined
