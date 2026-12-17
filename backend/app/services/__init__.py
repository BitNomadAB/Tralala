from __future__ import annotations

import logging
import platform
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager

from ..core.build import warn_if_refused
from ..core.config import Settings
from ..repositories.sql.backups import SqliteBoardSnapshots
from ..repositories.sql.board import (
    SqlBoardUnitOfWork,
    board_files,
    board_migrator,
    full_text_index,
)
from ..repositories.sql.registry import SqlRegistryUnitOfWork
from ..storage.board_db import BoardDatabaseManager
from ..storage.data_files import BootstrapPasswordFileOnDisk
from ..storage.migration_manager import MigrationManager, MigrationReport
from ..storage.process_lock import DataDirectoryLock
from ..storage.registry import Registry
from ..storage.schema import runner
from . import recovery
from .agents import AgentService, RoleTemplateService
from .attachments import AttachmentService
from .auth import AuthService
from .backup_scheduler import BackupScheduler
from .backups import BackupService
from .board_reference import BoardReferenceService, ReferenceProposalService
from .board_stats import BoardStatsCache
from .board_work import BoardWorkService
from .boards import BoardSchema, BoardService
from .card_notes import CardNoteService
from .cards import CardService
from .checklists import ChecklistService
from .comments import CommentService
from .decision_outcomes import DecisionOutcomeService
from .decision_requests import DecisionRequestService
from .discussion_route_access import WriteReach
from .discussions import DiscussionService
from .events import EventService
from .find import FindService
from .labels import LabelService
from .lists import ListService
from .log_store import LogStore
from .loop_agents import LoopAgentService
from .loop_documents import LoopDocumentService
from .loop_generation import LoopGenerationService
from .loop_generation_tools import ReadingLimits
from .loop_history import LoopHistoryService
from .loop_links import LoopWorkflowLinks
from .loop_notes import LoopNoteService
from .loop_plans import LoopPlanService
from .loop_qa import LoopQaService
from .loop_stops import LoopStopService
from .loop_work_instruction import LoopWorkInstructionService
from .loops import LoopService
from .mentions import MentionService
from .orchestrator import Orchestrator
from .organisation_overview import OrganisationOverviewService
from .poc_decisions import PocDecisionService
from .private_log import PrivateLogService
from .repo_archive_cache import ArchiveCache, ArchiveFilesOnDisk
from .repo_mirror import MirrorService
from .repo_mirror_files import DiskMirrorFiles
from .repo_mirror_git import SubprocessGit
from .repo_snapshot import RepositorySnapshotService
from .repositories import RepositoryService
from .request_state import RequestStateService, system_clock
from .runs import RunService
from .search import SearchService
from .templates import TemplateCatalogue, TemplateService
from .ticket_returns import TicketReturnService
from .ticket_work import TicketWorkService
from .waiting_loops import WaitingLoopService
from .web_errors import WebErrorService
from .work_instructions import WorkInstructionService

logger = logging.getLogger("tralala")


@contextmanager
def account_recovery(settings: Settings) -> Generator[AuthService]:
    """The accounts service alone, over the registry as it stands, for the server's own command
    line (``app/reset_admin.py``).

    Nothing of a start happens here: no migration, no first administrator, no data directory lock
    and no background work, so the command runs beside the running application, whose lock it
    would otherwise wait for. The registry is the SQLite file both open; a write waits its turn
    at ``BEGIN IMMEDIATE`` like any other. What the service logs meanwhile is stored in the
    installation's own log before the registry closes, so an administrator reads afterwards that
    a password was replaced from the command line; a line that cannot be stored is dropped, as
    the log never stops what it logs.
    """
    registry = Registry(settings)
    store = SqlRegistryUnitOfWork(registry)
    log = LogStore(store, keep_days=settings.log_keep_days, max_rows=settings.log_max_rows)
    log.attach()
    try:
        yield AuthService(
            settings,
            store,
            bootstrap_password_file=BootstrapPasswordFileOnDisk(
                settings.data_dir, profile=settings.file_profile
            ),
        )
    finally:
        log.detach()
        log.flush()
        registry.dispose()


class Services:
    """Single composition root shared by every interface (REST and WebMCP)."""

    def __init__(self, settings: Settings) -> None:
        settings.ensure_dirs()
        self.settings = settings
        self.registry = Registry(settings)
        # The registry unit of work: the one way a service reaches the registry.
        self.registry_store = SqlRegistryUnitOfWork(self.registry)
        self.boards = BoardDatabaseManager(settings)
        # The board unit of work: the one way a service reaches a board database.
        self.board_store = SqlBoardUnitOfWork(self.boards)
        self.board_stats = BoardStatsCache(settings, self.registry_store, self.board_store)
        # The manager has exactly one write choke point, so the cache is told there instead of
        # asking every service to remember to invalidate.
        self.boards.on_write = self.board_stats.invalidate
        self.migrations = MigrationManager(settings, self.registry, self.boards)
        # Which key has worked with which board: written by every tool call that names a board.
        self.board_work = BoardWorkService(
            self.registry_store, window_days=settings.board_work_window_days
        )
        self.role_templates = RoleTemplateService(self.registry_store)
        self.agent = AgentService(settings, self.registry_store)
        # The Git mirrors of the ``git_https`` repositories: the real git program and the real
        # files under <data>/repos, the only two things the mirror service does not decide itself.
        self.repository_mirror = MirrorService(
            SubprocessGit(settings.repository_git_binary, settings.repos_dir),
            DiskMirrorFiles(settings.repos_dir, profile=settings.file_profile),
            hosts=settings.allowed_repository_hosts,
            max_bytes=settings.repository_mirror_max_bytes,
            timeout_seconds=settings.repository_fetch_timeout_seconds,
            archive_max_bytes=settings.repository_archive_max_bytes,
        )
        self.repository = RepositoryService(
            settings, self.registry_store, mirror=self.repository_mirror
        )
        self.repo_snapshot = RepositorySnapshotService(
            self.repository,
            mirror=self.repository_mirror,
            archives=ArchiveCache(
                ArchiveFilesOnDisk(settings.repos_dir),
                max_bytes=settings.repository_archive_cache_max_bytes,
            ),
            archive_max_bytes=settings.repository_archive_max_bytes,
        )
        self.board = BoardService(
            settings,
            self.registry_store,
            self.board_store,
            board_files(self.boards),
            migrations=board_migrator(self.migrations),
            schema=BoardSchema(
                head_revision=runner.head_revision("board"),
                version=runner.revision_count("board"),
            ),
            stats=self.board_stats,
            agents=self.agent,
            repositories=self.repository,
            # The templates read alone: TemplateService needs this service, so it comes after.
            templates=TemplateCatalogue(self.registry_store),
        )
        self.template = TemplateService(self.registry_store, self.board_store, self.board)
        # The plan service works inside its caller's unit of work and is the plan views the
        # Loop, Ticket and search services read.
        self.loop_plan = LoopPlanService()
        self.card = CardService(
            settings, self.board, self.board_store, self.registry_store, plans=self.loop_plan
        )
        self.loop = LoopService(
            settings, self.board, self.board_store, plans=self.loop_plan, tickets=self.card
        )
        # The calls the Loop workflow makes across its own services (generation, QA and the
        # documents need each other): given to each when it is built, bound below once all exist.
        self.loop_links = LoopWorkflowLinks()
        self.loop_document = LoopDocumentService(
            self.board,
            self.board_store,
            self.loop_plan,
            # A new technical analysis is written for people by the Loop's analysis agent.
            human_view=self.loop_links.start_human_view,
        )
        self.loop_agents = LoopAgentService(self.board_store, self.agent)
        self.loop_notes = LoopNoteService(self.board, self.board_store)
        self.ticket_work = TicketWorkService(self.board, self.board_store, self.card)
        # Sending a Ticket's work back from the review column: a person's judgement, never a key's.
        self.ticket_returns = TicketReturnService(self.board, self.board_store, self.card)
        # Choices taken while the work goes on, and what is missing from a person; a person
        # answers them afterwards, and the stop list names the only things that stop work.
        self.poc_decisions = PocDecisionService(
            self.board, self.board_store, self.card, plans=self.loop_plan
        )
        self.loop_stops = LoopStopService(self.board, self.board_store)
        # The board's own guidance to its agents: a person writes it, a key only proposes.
        self.board_reference = BoardReferenceService(self.board, self.board_store)
        self.reference_proposals = ReferenceProposalService(self.registry_store, self.board_store)
        # The Loops that wait for a person across the boards in use: the dashboard's one read.
        self.waiting_loops = WaitingLoopService(
            self.settings, self.registry_store, self.board_store
        )
        # How far an agent's work on a Loop goes in the repository; a person chooses it, and a
        # person keeps their own saved instructions to choose from.
        self.loop_work_instruction = LoopWorkInstructionService(self.board, self.board_store)
        self.work_instructions = WorkInstructionService(self.registry_store)
        self.loop_history = LoopHistoryService(
            self.board, self.board_store, self.boards, self.boards
        )
        self.loop_generation = LoopGenerationService(
            settings,
            self.board,
            self.board_store,
            self.registry_store,
            self.loop_document,
            self.loop_links,
            self.agent,
            self.loop_agents,
            snapshots=self.repo_snapshot,
            idempotency_ttl_seconds=settings.idempotency_ttl_seconds,
            limits=ReadingLimits(
                context_chars=settings.generation_context_chars,
                tool_steps=settings.generation_tool_steps,
                tool_result_chars=settings.generation_tool_result_chars,
                time_budget_seconds=settings.generation_time_budget_seconds,
            ),
            repositories=self.repository,
            build=settings.build,
        )
        self.loop_qa = LoopQaService(
            self.board,
            self.board_store,
            self.loop_history,
            self.loop_links,
            idempotency_ttl_seconds=settings.idempotency_ttl_seconds,
        )
        self.loop_links.bind(
            start_generation=self.loop_generation.start,
            apply_qa_instructions=self.loop_qa.apply_instructions,
            start_human_view=self.loop_generation.start_human_view,
        )
        self.list = ListService(self.board, self.board_store)
        self.label = LabelService(self.board, self.board_store)
        self.checklist = ChecklistService(self.board, self.board_store)
        # The events of threads and Tickets, recorded in the board and streamed to live readers.
        self.event = EventService(self.board, self.board_store)
        # A comment that mentions an agent asks for its answer: the mention service is built
        # first, so no comment service exists without it.
        self.mention = MentionService(
            settings,
            self.board,
            self.agent,
            self.board_store,
            self.registry_store,
            self.boards,
            self.event,
            build=settings.build,
        )
        self.comment = CommentService(
            self.board,
            self.board_store,
            self.registry_store,
            mentions=self.mention,
            idempotency_ttl_seconds=settings.idempotency_ttl_seconds,
        )
        self.search = SearchService(
            self.board,
            self.board_store,
            self.registry_store,
            plans=self.loop_plan,
            index=full_text_index(self.boards),
        )
        # What a person typed, read as an id or as words, answered in groups across the boards.
        self.find = FindService(self.board_store, self.registry_store)
        self.backup = BackupService(
            self.board,
            self.boards,
            SqliteBoardSnapshots(self.boards),
            backups_dir=settings.backups_dir,
            file_profile=settings.file_profile,
        )
        self.backup_scheduler = BackupScheduler(
            self.backup,
            store=self.registry_store,
            interval_hours=settings.backup_interval_hours,
            keep=settings.backup_keep,
        )
        self.attachment = AttachmentService(
            settings, self.board, self.board_store, board_files(self.boards)
        )
        self.auth = AuthService(
            settings,
            self.registry_store,
            bootstrap_password_file=BootstrapPasswordFileOnDisk(
                settings.data_dir, profile=settings.file_profile
            ),
        )
        # The sealed state of a question a key asks its person: the installation secret and the
        # system clock.
        self.request_state = RequestStateService(self.auth.secret_key, clock=system_clock)
        # What a person decided after a key asked them (ask_person); it reads and decides nothing.
        self.decision_outcome = DecisionOutcomeService(self.board_store, self.registry_store)
        # The questions a key asked its person (ask_person): the rows a decision that answers
        # them reads.
        self.decision_request = DecisionRequestService(
            self.board, self.board_store, self.registry_store
        )
        self.card_note = CardNoteService(self.board, self.board_store, self.event)
        # The overview the organisation's roles answer a global thread from.
        self.organisation_overview = OrganisationOverviewService(
            self.registry_store, self.board_store, self.board_work
        )
        self.orchestrator = Orchestrator(
            settings,
            self.board_store,
            self.registry_store,
            self.event,
            overview=self.organisation_overview.read,
            role_snapshot=self.agent.role_snapshot,
            build=settings.build,
        )
        # The boards as a route reads them, for every write in a thread: the discussion service
        # and the run service are given this one object, so the run service needs nothing of the
        # discussion service and is built first.
        self.thread_reach = WriteReach(self.board_work)
        self.run = RunService(
            settings,
            self.board,
            self.orchestrator,
            self.board_store,
            self.event,
            # A round is a write in its thread: refused in a private thread the actor may not
            # read, and to a key outside a routed global thread's route. The run service checks
            # that inside the transaction that writes and before each round, against the boards
            # as the discussion service reads them for every other write in a thread.
            write_reach=self.thread_reach,
            # Before each round the registry is asked whether the one behind the run would still
            # be let in: a key revoked or an account disabled gets no further round.
            standing=self.auth.still_stands,
        )
        self.discussion = DiscussionService(
            self.board,
            self.agent,
            self.board_store,
            self.registry_store,
            runs=self.run,
            events=self.event,
            # A route on a global thread is checked against the same overview the roles are given.
            overview=self.organisation_overview.read,
            reach=self.thread_reach,
        )
        # The installation's own log: every line is also stored in the registry, in the
        # background; nothing in it ever leaves the installation.
        self.log_store = LogStore(
            self.registry_store,
            keep_days=settings.log_keep_days,
            max_rows=settings.log_max_rows,
        )
        # An error a page of the web caught, put on that log's queue as a row from the web.
        self.web_errors = WebErrorService(self.log_store.queue)
        # What a signed-in administrator reads of that log, and what its file says about the
        # installation that wrote it.
        schema = self.migrations.status()
        self.private_log = PrivateLogService(
            self.registry_store,
            default_keep_days=settings.log_keep_days,
            max_rows=settings.log_max_rows,
            installation={
                "build": settings.build,
                "registry_schema": str(schema["registry_head"]),
                "board_schema": str(schema["board_head"]),
                "python": platform.python_version(),
                "sqlite": sqlite3.sqlite_version,
                "platform": settings.file_profile,
            },
        )
        self.data_lock = DataDirectoryLock(settings.data_dir)
        self.migration_reports: list[MigrationReport] = []

    def initialize(self) -> None:
        """Take the data directory, then migrate, before the application accepts requests."""
        self.data_lock.acquire()
        self.migrations.migrate_registry()
        # A TRALALA_BUILD in another form leaves the build unknown and says so once; never a stop.
        warn_if_refused(self.settings.build_stamp_refused)
        self.auth.bootstrap_admin()
        self.role_templates.seed_defaults()
        resealed = self.agent.reseal_credentials()
        if resealed:
            logger.info("agent_credentials_resealed", extra={"items": resealed})
        resealed_repositories = self.repository.reseal_tokens()
        if resealed_repositories:
            logger.info("repository_tokens_resealed", extra={"items": resealed_repositories})
        # <data>/repos is a cache: a mirror whose repository row is gone is removed here.
        swept = self.repository.sweep_mirrors()
        if swept:
            logger.info("repository_mirrors_swept", extra={"items": len(swept)})
        self.board.recover()
        self.migration_reports = self.migrations.migrate_all_boards()
        # The home of threads that belong to no project: created on the first start, found after.
        # A failure is logged and never stops the start (``recovery.start_global_board``).
        recovery.start_global_board(self.board.ensure_global_board)
        self.recover_async_work()
        self.backup_scheduler.start()
        # Attached once the registry has its tables: from here on every line is stored too.
        self.log_store.start()

    def recover_async_work(self) -> int:
        """Resolve runs and mention jobs interrupted by the previous process stopping."""
        with self.registry_store.reader() as repos:
            board_ids = [row.id for row in repos.boards.all()]
        return recovery.recover_async_work(
            board_ids, (self.run.recover, self.mention.recover, self.loop_generation.recover)
        )

    def shutdown(self) -> None:
        self.backup_scheduler.stop()
        self.run.shutdown()
        self.mention.shutdown()
        self.loop_generation.shutdown()
        self.event.shutdown()
        # After the workers, so their last lines are stored; before the registry closes.
        self.log_store.stop()
        self.boards.close_all()
        self.registry.dispose()
        self.data_lock.release()
