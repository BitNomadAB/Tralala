"""Bounded, durable generation runs for analysis, RoadMap and QA instructions.

The provider call never runs inside a board transaction. Inputs are captured first, the external
call happens outside any lock, and the result is only promoted when the captured revisions are
still current.

``LoopGenerationService`` reaches the board database only through the board unit of work and the
registry only through the registry unit of work; it takes the provider call, the clock and the id
source as arguments, and runs a run inline when it is built with ``background=False``, so every
rule here runs in a unit test without a database, a thread or a network.

The prompt and its contract live in ``loop_generation_prompts``, the choice of agent in
``loop_generation_agents`` and a run's record and steps in ``loop_generation_runs``; this module
keeps the service and the import path, and re-exports what callers import from it.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from ..core.build import BUILD_UNKNOWN
from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import ApiError, Conflict, NotFound, ServiceUnavailable, ValidationFailure
from ..core.logging import carry_request_id
from ..db.generated.board import LoopGenerationRunsRow, LoopsRow
from ..db.generated.registry import AgentsRow, BoardsRow
from ..repositories.board import BoardUnitOfWork
from ..repositories.errors import ConstraintViolationError
from ..repositories.registry import RegistryUnitOfWork
from ..schemas.loops import GenerationRequest
from . import runtime
from .board_reference import PromptMaterial, current_material
from .boards import board_workflow_mode
from .idempotency import remember, request_fingerprint, stored_answer
from .loop_documents import LoopDocumentService
from .loop_documents_views import HumanViewStart
from .loop_generation_agents import (
    PreferredAgents,
    RolePrompt,
    RoleSource,
    resolve_agent,
    role_prompt,
)
from .loop_generation_ask import MAX_REPAIRS, CompletionCall
from .loop_generation_execute import CLOSED_LOOP_CODES, RunContext, execute_run
from .loop_generation_instructions import (
    BRIEF_PURPOSES,
    INSTRUCTION_PURPOSES,
    InstructionAgent,
    LinkedRepositories,
    WritingInstructions,
    check_instructions,
    instructions_id,
    repository_checks,
)
from .loop_generation_prompts import (
    DEFAULT_CONTEXT_CHARS,
    FENCE,
    MAX_FACE_EXAMPLES,
    MAX_OUTPUT_CHARS,
    PURPOSE_PROMPTS,
    REFERENCE_PURPOSES,
    SCHEMAS,
    SNAPSHOT_CAPS,
    JsonObject,
    compose_system_prompt,
    face_examples,
    face_examples_text,
    parse_output,
    response_schema_for,
    user_message,
)
from .loop_generation_prompts import strip_fences as _strip_fences
from .loop_generation_runs import (
    GenerationRunEntry,
    Outcome,
    RepositorySnapshots,
    serialize_run,
)
from .loop_generation_tools import (
    DEFAULT_TIME_BUDGET_SECONDS,
    DEFAULT_TOOL_RESULT_CHARS,
    DEFAULT_TOOL_STEPS,
    ReadingLimits,
)
from .loop_links import LoopWorkflowLinks
from .loops import (
    Approvals,
    DocumentSlots,
    StaleReasons,
    analysis_approved,
    analysis_ready_for_autopilot,
    document_slots,
    effective_execution_policy,
    ensure_writable,
    latest_approvals,
    require_loop,
    roadmap_approved,
    stale_reasons,
)

__all__ = [
    "CLOSED_LOOP_CODES",
    "FENCE",
    "MAX_OUTPUT_CHARS",
    "MAX_REPAIRS",
    "PURPOSE_PROMPTS",
    "SCHEMAS",
    "SNAPSHOT_CAPS",
    "BoardRows",
    "CompletionCall",
    "GenerationRunEntry",
    "JsonObject",
    "LoopGenerationService",
    "Outcome",
    "PreferredAgents",
    "RepositorySnapshots",
    "RolePrompt",
    "RoleSource",
    "WritingInstructions",
    "_strip_fences",
    "serialize_run",
]

logger = logging.getLogger("tralala.loop_generation")

# A purpose that runs on the agent the Loop prefers for another: the brief for people comes from the
# agent that analyses or plans.
AGENT_PURPOSE = {"analysis_human": "analysis", "roadmap_human": "roadmap"}


class BoardRows(Protocol):
    """What generation needs from BoardService: the board takes writes, and its name."""

    def ensure_active(self, board_id: str) -> object: ...

    def require_row(self, board_id: str) -> BoardsRow: ...


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid4())


class LoopGenerationService:
    def __init__(
        self,
        settings: object,
        board_service: BoardRows,
        store: BoardUnitOfWork,
        registry: RegistryUnitOfWork,
        documents: LoopDocumentService,
        links: LoopWorkflowLinks,
        agents: RoleSource,
        loop_agents: PreferredAgents | None = None,
        snapshots: RepositorySnapshots | None = None,
        *,
        idempotency_ttl_seconds: int,
        context_chars: int = DEFAULT_CONTEXT_CHARS,
        tool_steps: int = DEFAULT_TOOL_STEPS,
        tool_result_chars: int = DEFAULT_TOOL_RESULT_CHARS,
        time_budget_seconds: int = DEFAULT_TIME_BUDGET_SECONDS,
        call_completion: CompletionCall = runtime.call_completion,
        clock: Callable[[], datetime] = _now,
        monotonic: Callable[[], float] = time.monotonic,
        new_id: Callable[[], str] = _new_id,
        background: bool = True,
        repositories: LinkedRepositories | None = None,
        build: str = BUILD_UNKNOWN,
    ) -> None:
        self.settings = settings
        # The installation's build stamp (``Settings.build``), which every run's snapshot records.
        self.build = build
        self.board_service = board_service
        self.store = store
        self.registry = registry
        self.documents = documents
        self.links = links
        self.agents = agents
        self.loop_agents = loop_agents
        # The board's repositories, as a snapshot or as the workspace a model reads through tools
        # (decisions 0011 and 0025). Absent in tests that only exercise the document flow.
        self.snapshots = snapshots
        # The board's repositories as a worker checks for them (read_instructions); absent in tests
        # that only exercise generation, which then list none.
        self.repositories = repositories
        self.idempotency_ttl_seconds = idempotency_ttl_seconds
        # Documents and repository snapshot together (TRALALA_GENERATION_CONTEXT_CHARS); for a
        # model that reads the repositories through tools, the whole conversation, with the tool
        # calls one run answers, the characters of one tool answer and the wall-clock time the
        # reading may take (TRALALA_GENERATION_TIME_BUDGET_SECONDS, measured on ``monotonic``).
        self.context_chars = context_chars
        self.limits = ReadingLimits(
            context_chars=context_chars,
            tool_steps=tool_steps,
            tool_result_chars=tool_result_chars,
            time_budget_seconds=time_budget_seconds,
        )
        self._call_completion = call_completion
        self._clock = clock
        self._monotonic = monotonic
        self._new_id = new_id
        # A unit test runs a run inline; the application hands it to a small pool.
        self._executor: ThreadPoolExecutor | None = (
            ThreadPoolExecutor(max_workers=2, thread_name_prefix="loop-generation")
            if background
            else None
        )
        self._futures: set[Future[None]] = set()

    def _now(self) -> str:
        return iso_utc(self._clock())

    # --- queries ---------------------------------------------------------------

    def _run_row(self, board_id: str, loop_id: str, run_id: str) -> LoopGenerationRunsRow:
        with self.store.reader(board_id) as repos:
            require_loop(repos, loop_id)
            row = repos.generation_runs.get_in_loop(loop_id, run_id)
        if row is None:
            raise NotFound("Generation run not found")
        return row

    def get(self, board_id: str, loop_id: str, run_id: str) -> GenerationRunEntry:
        return serialize_run(self._run_row(board_id, loop_id, run_id))

    def list_runs(
        self, board_id: str, loop_id: str, *, limit: int = 20
    ) -> list[GenerationRunEntry]:
        with self.store.reader(board_id) as repos:
            require_loop(repos, loop_id)
            records = repos.generation_runs.recent(loop_id, limit=limit)
        return [serialize_run(row) for row in records]

    # --- agent resolution ------------------------------------------------------

    def _resolve_agent(
        self, agent_id: str | None, board_id: str, loop_id: str, purpose: str
    ) -> AgentsRow:
        """Explicit choice, then the Loop's stored preference, then a board agent."""
        return resolve_agent(
            agent_id,
            board_id,
            loop_id,
            AGENT_PURPOSE.get(purpose, purpose),
            store=self.registry,
            loop_agents=self.loop_agents,
        )

    # --- start -----------------------------------------------------------------

    @staticmethod
    def _precondition(
        loop: LoopsRow,
        purpose: str,
        documents: DocumentSlots,
        approvals: Approvals,
        stale: StaleReasons,
        *,
        execution_policy: str = "gated",
    ) -> None:
        if purpose == "analysis":
            if documents["info"].current is None:
                raise Conflict(
                    "Analysis needs a current Info revision written by a human",
                    code="document_stale",
                    details={"missing": "info"},
                )
            return
        if purpose == "analysis_human":
            technical = documents["analysis_ai"].current
            if technical is None or not technical.payload_json:
                raise Conflict(
                    "There is no technical analysis to write for people",
                    code="document_empty",
                    details={"kind": "analysis_ai"},
                )
            if analysis_approved(documents, approvals, stale):
                # Rewriting what a person approved would withdraw the approval behind their back.
                raise Conflict(
                    "The analysis is approved; request changes or reset it before it is rewritten",
                    code="approval_exists",
                    details={"scope": "analysis"},
                )
            return
        if purpose == "roadmap_human":
            technical = documents["roadmap_ai"].current
            if technical is None or not technical.payload_json:
                raise Conflict(
                    "There is no technical RoadMap to write for people",
                    code="document_empty",
                    details={"kind": "roadmap_ai"},
                )
            if roadmap_approved(documents, approvals, stale):
                raise Conflict(
                    "The RoadMap is approved; request changes or reset it before it is rewritten",
                    code="approval_exists",
                    details={"scope": "roadmap"},
                )
            return
        if purpose == "roadmap":
            if execution_policy == "autopilot":
                if not (
                    analysis_approved(documents, approvals, stale)
                    or analysis_ready_for_autopilot(documents, stale)
                ):
                    raise Conflict(
                        "RoadMap generation requires a current analysis",
                        code="document_stale",
                        details={"scope": "analysis"},
                    )
                return
            if not analysis_approved(documents, approvals, stale):
                raise Conflict(
                    "RoadMap generation requires a current approved analysis",
                    code="approval_required",
                    details={"scope": "analysis"},
                )
            return
        if loop.implementation_approval_id is None and loop.stage != "awaiting_qa":
            raise Conflict(
                "QA instructions are generated after implementation is accepted",
                code="approval_required",
                details={"scope": "implementation"},
            )

    def start(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        request: GenerationRequest,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[Mapping[str, object], bool]:
        actor.require("loops:generate")
        return self._start(actor, board_id, loop_id, request, idempotency_key=idempotency_key)

    def start_human_view(
        self, actor: ActorContext, board_id: str, loop_id: str, kind: str = "analysis"
    ) -> HumanViewStart:
        """After a new technical analysis or RoadMap (``kind``), have the Loop's analysis or
        RoadMap agent write its brief for people.

        It follows from an action the actor was allowed (a candidate, a generation run), so it is
        not checked again, and it never fails that action: without an agent, or with a run already
        active, the view rendered from the structure stays and the reason is logged."""
        request = GenerationRequest(
            purpose="roadmap_human" if kind == "roadmap" else "analysis_human"
        )
        try:
            run, _ = self._start(actor, board_id, loop_id, request)
        except ApiError as exc:
            logger.info(
                "human_view_skipped",
                extra={
                    "board_id": board_id,
                    "loop_id": loop_id,
                    "kind": kind,
                    "reason": exc.code,
                },
            )
            return {"status": "skipped", "run_id": None, "reason": exc.code}
        # Inline (a unit test) the run has already ended; read where it stands now.
        current = self.get(board_id, loop_id, str(run["id"]))
        return {"status": str(current["status"]), "run_id": str(current["id"])}

    def instructions(
        self, actor: ActorContext, board_id: str, loop_id: str, purpose: str
    ) -> WritingInstructions:
        """The instructions a board agent works under for ``purpose`` in this Loop, word for word:
        the role of the agent a run would use with the purpose's rules and schema, composed as a
        run composes them (``_system_prompt``); for an analysis or a RoadMap the same for its
        brief for people, which the worker writes with it, and the board's repositories that agent
        reads; for a RoadMap the approved faces its request shows; and the id of all of it, which
        the worker hands in with what it wrote (``require_instructions``). A worker that writes
        the document itself works to the same text. Without a usable agent there is no role, and
        the rules and the schema still stand."""
        actor.require("loops:generate")
        if purpose not in INSTRUCTION_PURPOSES:
            raise ValidationFailure(
                "Unknown purpose",
                details={"argument": "purpose", "allowed": list(INSTRUCTION_PURPOSES)},
            )
        self.board_service.ensure_active(board_id)
        workflow_mode = board_workflow_mode(self.board_service.require_row(board_id))
        with self.store.reader(board_id) as repos:
            require_loop(repos, loop_id)
            examples = (
                face_examples_text(repos.plan_items.approved_faces(MAX_FACE_EXAMPLES))
                if purpose == "roadmap"
                else None
            )
            # A document's writer gets the board's material as a board agent's run does; a brief
            # for people does not (REFERENCE_PURPOSES).
            reference: PromptMaterial | None = (
                current_material(repos) if purpose in REFERENCE_PURPOSES else None
            )
        brief = BRIEF_PURPOSES.get(purpose)
        try:
            agent: AgentsRow | None = self._resolve_agent(None, board_id, loop_id, purpose)
        except ServiceUnavailable:
            agent = None
        who: InstructionAgent | None = None
        role_source: str | None = None
        if agent is None:
            text = self._compose_system_prompt(purpose, "", workflow_mode=workflow_mode)
            brief_text = (
                self._compose_system_prompt(brief, "", workflow_mode=workflow_mode)
                if brief
                else None
            )
        else:
            who = {"id": agent.id, "name": agent.name}
            role_source = self._role_prompt(agent)["role_source"]
            text = self._system_prompt(purpose, agent, workflow_mode)
            # The brief comes from the agent of its document (AGENT_PURPOSE), so the same one.
            brief_text = (
                self._system_prompt(brief, agent, workflow_mode) if brief else None
            )
        # A document reads the board's repositories; a brief reads the document.
        repositories = None
        if brief:
            linked = self.repositories.for_board(board_id) if self.repositories else []
            repositories = repository_checks(linked)
        return {
            "purpose": purpose,
            "agent": who,
            "role_source": role_source,
            "instructions": text,
            "brief_instructions": brief_text,
            "examples": examples,
            "repositories": repositories,
            "reference_material": reference,
            "instructions_id": instructions_id(
                purpose, text, brief_text, examples, repositories, reference
            ),
        }

    def require_instructions(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        purpose: str,
        given: str | None,
    ) -> str:
        """A worker's document for ``purpose`` is written to the current instructions: the id it
        hands in is the one ``instructions`` answers now, or it is refused
        (``check_instructions``). Answers that id."""
        current = self.instructions(actor, board_id, loop_id, purpose)["instructions_id"]
        check_instructions(current, given, purpose)
        return current

    def _start(
        self,
        actor: ActorContext,
        board_id: str,
        loop_id: str,
        request: GenerationRequest,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[Mapping[str, object], bool]:
        self.board_service.ensure_active(board_id)
        fingerprint = request_fingerprint(
            {
                "op": "loop.generate",
                "board_id": board_id,
                "loop_id": loop_id,
                "payload": request.model_dump(),
            }
        )
        agent = self._resolve_agent(request.agent_id, board_id, loop_id, request.purpose)
        run_id = self._new_id()
        with self.store.writer(board_id) as repos:
            loop = require_loop(repos, loop_id)
            ensure_writable(loop)
            documents = document_slots(repos.documents.current_or_approved(loop_id))
            approvals = latest_approvals(repos.approvals.newest_first(loop_id))
            stale = stale_reasons(documents, approvals)
            board_row = self.board_service.require_row(board_id)
            workflow_mode = board_workflow_mode(board_row)
            policy = effective_execution_policy(workflow_mode, loop.execution_policy)
            self._precondition(
                loop, request.purpose, documents, approvals, stale, execution_policy=policy
            )
            context = self.documents.collect_context(repos, loop)
            context_hash = request_fingerprint(context)
            source_revisions: JsonObject = {
                kind: (slot.current.id if slot.current else None)
                for kind, slot in documents.items()
            }
            captured: dict[str, object] = {
                "purpose": request.purpose,
                "instructions": request.instructions,
                "board_name": board_row.name,
                "workflow_mode": workflow_mode,
                "context": context,
                "context_hash": context_hash,
                "source_revisions": source_revisions,
                "agent": {"id": agent.id, "name": agent.name, "model": agent.model},
            }
            if request.purpose in REFERENCE_PURPOSES:
                # The board's own description and guidance, as they stand now; the run keeps them,
                # so a later edit or approval never rewrites what this run was given.
                captured["board_description"] = board_row.description
                captured["reference_material"] = current_material(repos)
            if request.purpose == "roadmap":
                # What the owner approved last steers the style; the run keeps what it was shown.
                approved = repos.plan_items.approved_faces(MAX_FACE_EXAMPLES)
                captured["face_examples"] = face_examples(approved)
            role = self._role_prompt(agent)
            prompt = self._system_prompt(request.purpose, agent, workflow_mode)
            if idempotency_key:
                stored = stored_answer(
                    repos.idempotency,
                    actor_id=actor.actor_id,
                    key=idempotency_key,
                    fingerprint=fingerprint,
                    now=self._clock(),
                )
                if stored is not None:
                    return stored, True
            row = LoopGenerationRunsRow(
                id=run_id,
                loop_id=loop_id,
                purpose=request.purpose,
                status="queued",
                input_json=json.dumps(captured),
                input_hash=context_hash,
                source_revisions_json=json.dumps(source_revisions),
                output_json="{}",
                error_code=None,
                error_message=None,
                attempts=0,
                agent_id=agent.id,
                agent_name=agent.name,
                model=agent.model,
                role_snapshot_json=json.dumps(
                    {
                        "system_prompt": prompt,
                        "role_source": role["role_source"],
                        "role_template_id": role["role_template_id"],
                        "role_template_name": role["role_template_name"],
                        "agent_id": agent.id,
                        "agent_name": agent.name,
                        "model": agent.model,
                        "purpose": request.purpose,
                        # The sampling the agent was set to when the run was queued, as the call
                        # sends it: None where nobody chose one, so nothing is sent and the
                        # provider's own default applies, which the run cannot know.
                        "temperature": agent.temperature,
                        "max_output_tokens": agent.max_output_tokens or None,
                        # The build that composed the system prompt above.
                        "build": self.build,
                    }
                ),
                usage_json="{}",
                created_by_actor_id=actor.actor_id,
                created_by_actor_type=actor.actor_type,
                created_at=self._now(),
                started_at=None,
                finished_at=None,
                phase=None,
                trace_json="[]",
            )
            try:
                repos.generation_runs.add(row)
            except ConstraintViolationError as exc:
                raise Conflict(
                    "A generation run for this purpose is already active",
                    code="generation_in_progress",
                    details={"purpose": request.purpose},
                ) from exc
            result = serialize_run(row)
            if idempotency_key:
                remember(
                    repos.idempotency,
                    actor_id=actor.actor_id,
                    key=idempotency_key,
                    fingerprint=fingerprint,
                    answer=result,
                    now=self._clock(),
                    ttl_seconds=self.idempotency_ttl_seconds,
                )
        self._submit(board_id, loop_id, run_id)
        return result, False

    def _submit(self, board_id: str, loop_id: str, run_id: str) -> None:
        if self._executor is None:
            self._run(board_id, loop_id, run_id)
            return
        future = self._executor.submit(carry_request_id(self._run), board_id, loop_id, run_id)
        self._futures.add(future)
        future.add_done_callback(self._futures.discard)

    def retry(
        self, actor: ActorContext, board_id: str, loop_id: str, run_id: str
    ) -> tuple[Mapping[str, object], bool]:
        existing = self._run_row(board_id, loop_id, run_id)
        if existing.status in {"queued", "running"}:
            raise Conflict("The run is still active", code="generation_in_progress")
        request = GenerationRequest.model_validate(
            {"purpose": existing.purpose, "agent_id": existing.agent_id}
        )
        return self.start(actor, board_id, loop_id, request)

    def cancel(
        self, actor: ActorContext, board_id: str, loop_id: str, run_id: str
    ) -> GenerationRunEntry:
        actor.require("loops:generate")
        self.board_service.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            require_loop(repos, loop_id)
            row = repos.generation_runs.get_in_loop(loop_id, run_id)
            if row is None:
                raise NotFound("Generation run not found")
            if row.status in {"completed", "failed", "cancelled"}:
                return serialize_run(row)
            repos.generation_runs.cancel(run_id, now=self._now())
            cancelled = repos.generation_runs.get(run_id)
            if cancelled is None:
                raise NotFound("Generation run not found")
        return serialize_run(cancelled)

    # --- execution -------------------------------------------------------------

    def _role_prompt(self, agent: AgentsRow) -> RolePrompt:
        """Resolve the agent's role the same way a discussion does, without joining it later."""
        return role_prompt(agent, agents=self.agents)

    def _system_prompt(
        self, purpose: str, agent: AgentsRow, workflow_mode: str = "strict"
    ) -> str:
        return self._compose_system_prompt(
            purpose, self._role_prompt(agent)["system_prompt"], workflow_mode=workflow_mode
        )

    # The prompt and its contract are pure (loop_generation_prompts); they stay reachable here.
    _compose_system_prompt = staticmethod(compose_system_prompt)
    _user_message = staticmethod(user_message)
    _parse = staticmethod(parse_output)
    _response_schema = staticmethod(response_schema_for)

    def _run_context(self) -> RunContext:
        return RunContext(
            settings=self.settings,
            store=self.store,
            registry=self.registry,
            documents=self.documents,
            links=self.links,
            snapshots=self.snapshots,
            call_completion=self._call_completion,
            system_prompt=self._system_prompt,
            timestamp=self._now,
            limits=self.limits,
            monotonic=self._monotonic,
        )

    def _run(self, board_id: str, loop_id: str, run_id: str) -> None:
        """Execute a queued run (``loop_generation_execute``); it never raises."""
        execute_run(self._run_context(), board_id, loop_id, run_id)

    # --- recovery --------------------------------------------------------------

    def recover(self, board_id: str) -> int:
        """Interrupted runs are marked failed and retryable; they are never replayed blindly."""
        with self.store.writer(board_id) as repos:
            pending = repos.generation_runs.unfinished_ids()
            for run_id in pending:
                repos.generation_runs.interrupt(
                    run_id,
                    message="The process stopped while this run was in flight; retry when ready",
                    now=self._now(),
                )
        return len(pending)

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False)
