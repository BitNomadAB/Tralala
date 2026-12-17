"""Boards: each board's registry row, its database and files, its export and its import.

A board is a registry row (name, status, schema state) plus a directory with its own database and
its uploaded files. The service reaches the registry through the registry unit of work, a board's
database through the board unit of work (``app/repositories``) and its files through
``BoardFiles``; the clock, the id source and the schema head are passed in, so every rule here runs
in a unit test without a database.

One board per installation is the global one (``is_global``), the home of threads that belong to
no project. The start of the application creates it (``ensure_global_board``); every list of
boards as projects leaves it out (``project_boards``), and what would make it a project or remove
it (archive, delete, export, duplicate, rename, a template from it, a Loop) is refused with
``409 global_board_reserved``.

This module is the public import path. ``BoardService`` keeps the queries, the lifecycle and the
checks other services use, and delegates the use cases that live beside it: the registry entry and
activity writes they share (``boards_registry``), replaying a creation (``boards_idempotency``),
export and import (``boards_archive``), what a new board starts with (``boards_creation``), its
status (``boards_status``), its settings and mode (``boards_settings``), its selected repositories
and agents (``boards_selection``), what it needs from the services beside it
(``boards_collaborators``), the global board (``boards_global``), deleting it for good
(``boards_deletion``) and its answer (``boards_views``); it re-exports their public names.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping

from ..core.config import Settings
from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import Conflict, NotFound, ServiceUnavailable
from ..core.identifiers import canonical_board_id, new_uuid
from ..db.generated.registry import BoardRepositoriesRow, BoardsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.board_files import BoardFiles, BoardMigrator
from ..repositories.board_rows import BoardChanges
from ..repositories.registry import RegistryUnitOfWork
from ..schemas.boards import BoardCreate, BoardUpdate
from . import boards_archive, boards_idempotency, boards_registry
from .boards_archive import (
    EXPORT_FORMAT_VERSION,
    IMPORT_REFUSALS,
    MANIFEST_MAX_BYTES,
    MAX_ARCHIVE_ATTACHMENTS,
    ImportRefusal,
)
from .boards_collaborators import (
    AgentSelection,
    BoardCounters,
    RepositorySelection,
    TemplateResolver,
)
from .boards_creation import BoardStart, board_start, created_changes, seed_board
from .boards_deletion import check_deletable, remove_board_files
from .boards_global import (
    GLOBAL_BOARD_CREATOR,
    GLOBAL_BOARD_DESCRIPTION,
    GLOBAL_BOARD_MISSING,
    GLOBAL_BOARD_NAME,
    GLOBAL_BOARD_RESERVED,
    refuse_global,
)
from .boards_registry import BoardEntry, BoardSchema, Counts, JsonObject, project_boards
from .boards_selection import check_new_selection, checked_selection, link_new_selection, relink
from .boards_settings import (
    DEFAULT_EXECUTION_POLICIES,
    WORKFLOW_MODES,
    board_default_execution_policy,
    board_workflow_mode,
    check_policy_fits_mode,
    row_changes,
)
from .boards_status import (
    ALLOWED_STATUSES,
    board_status,
    check_status_filter,
    require_takes_writes,
)
from .boards_views import board_entry
from .idempotency import request_fingerprint
from .templates import TemplateEntry

logger = logging.getLogger("tralala")


class BoardService:
    def __init__(
        self,
        settings: Settings,
        store: RegistryUnitOfWork,
        boards: BoardUnitOfWork,
        files: BoardFiles,
        *,
        migrations: BoardMigrator,
        schema: BoardSchema,
        stats: BoardCounters,
        agents: AgentSelection,
        repositories: RepositorySelection,
        templates: TemplateResolver,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
    ) -> None:
        self.settings = settings
        self.store = store
        self.boards = boards
        self.files = files
        self.migrations = migrations
        self.schema = schema
        self.stats = stats
        self.agents = agents
        self.repositories = repositories
        # The templates a new board starts from (``TemplateCatalogue``), read from the registry
        # alone: TemplateService looks boards up through this service, so this service is given
        # the catalogue both read, never TemplateService.
        self.templates = templates
        self._clock = clock
        self._new_id = new_id

    def _now(self) -> str:
        return iso_utc(self._clock())

    def require_row(self, board_id: str) -> BoardsRow:
        board_id = canonical_board_id(board_id)
        with self.store.reader() as repos:
            row = repos.boards.get(board_id)
        if row is None:
            raise NotFound("Board not found")
        return row

    def _resolve_template(self, template_id: str | None) -> TemplateEntry | None:
        if not template_id:
            return None
        return self.templates.resolve(template_id)

    def serialize(
        self,
        row: BoardsRow,
        *,
        with_counts: bool = True,
        count_map: Mapping[str, Counts] | None = None,
        repository_map: Mapping[str, list[BoardRepositoriesRow]] | None = None,
        agent_map: Mapping[str, list[str]] | None = None,
    ) -> BoardEntry:
        if with_counts:
            counts = (count_map or {}).get(row.id) or self.stats.counts(row.id)
        else:
            counts = (0, 0, 0)
        links = (
            repository_map.get(row.id, [])
            if repository_map is not None
            else self._repository_links(row.id)
        )
        agent_ids = (
            agent_map.get(row.id, []) if agent_map is not None else self.agents.agent_ids(row.id)
        )
        return board_entry(row, counts, links, agent_ids)

    def _repository_links(self, board_id: str) -> list[BoardRepositoriesRow]:
        with self.store.reader() as repos:
            return repos.repository_links.links(board_id)

    def _add_row(
        self,
        board_id: str,
        name: str,
        description: str,
        *,
        is_global: bool = False,
        workflow_mode: str = "strict",
        default_execution_policy: str = "analysis_gate",
    ) -> None:
        """A new board's registry row, in maintenance until its database is ready."""
        boards_registry.add_row(
            self.store,
            self.schema,
            board_id,
            name,
            description,
            now=self._clock,
            is_global=is_global,
            workflow_mode=workflow_mode,
            default_execution_policy=default_execution_policy,
        )

    def _update_row(self, board_id: str, changes: BoardChanges) -> None:
        boards_registry.update_row(self.store, board_id, changes, now=self._clock)

    def _activate(self, board_id: str) -> None:
        """The board's database is ready at the schema head, so the board takes requests."""
        boards_registry.activate(self.store, self.schema, board_id, now=self._clock)

    def _log(
        self,
        board: BoardRepositories,
        actor: ActorContext,
        action: str,
        board_id: str,
        changes: Mapping[str, object] | None = None,
    ) -> None:
        boards_registry.log_activity(
            board, actor, action, board_id, changes, new_id=self._new_id, now=self._clock
        )

    def list(
        self,
        *,
        q: str | None = None,
        status: str | None = None,
        sort: str = "updated_at",
        order: str = "desc",
        limit: int = 50,
        offset: int = 0,
        with_counts: bool = True,
    ) -> tuple[list[BoardEntry], int]:
        check_status_filter(status)
        with self.store.reader() as repos:
            # The project boards only: the global board is reached by ``global_board``.
            page, total = project_boards(
                repos.boards,
                status=status or None,
                contains=q or None,
                sort=sort,
                descending=order.lower() != "asc",
                limit=limit,
                offset=offset,
            )
            repository_map = repos.repository_links.by_board()
        agent_map = self.agents.agent_ids_for_boards()
        # One lookup for the whole page: the counters come from the registry cache, so a board file
        # is only opened when its counters are missing or stale.
        count_map = self.stats.counts_for([row.id for row in page]) if with_counts else None
        entries = [
            self.serialize(
                row,
                with_counts=with_counts,
                count_map=count_map,
                repository_map=repository_map,
                agent_map=agent_map,
            )
            for row in page
        ]
        return entries, total

    def get(self, board_id: str) -> BoardEntry:
        return self.serialize(self.require_row(board_id))

    def global_board_row(self) -> BoardsRow | None:
        """The installation's board for global threads; None only before the first start."""
        with self.store.reader() as repos:
            return repos.boards.get_global()

    def global_board(self) -> BoardEntry:
        """The global board as the API returns a board (``GET /boards/global``)."""
        row = self.global_board_row()
        if row is None:
            raise NotFound("The global board does not exist yet", code=GLOBAL_BOARD_MISSING)
        return self.serialize(row)

    def require_project_board(self, board_id: str, action: str) -> BoardsRow:
        """The board's row, unless it is the global board, on which ``action`` is refused."""
        row = self.require_row(board_id)
        refuse_global(row, action)
        return row

    def ensure_global_board(self) -> BoardsRow:
        """The global board, created when it is missing; called once as the application starts.

        A second start finds it and creates nothing, and the schema holds at most one
        (``ux_boards_global``). A row whose database was never written (a start interrupted after
        the row was added, which ``recover`` marked ``error``) gets its database now, so the one
        global board is repaired instead of a second one being added.
        """
        with self.store.reader() as repos:
            row = repos.boards.get_global()
        if row is not None and (row.status == "active" or self.boards.exists(row.id)):
            return row
        if row is None:
            board_id = self._new_id()
            self._add_row(board_id, GLOBAL_BOARD_NAME, GLOBAL_BOARD_DESCRIPTION, is_global=True)
            action = "board.created"
        else:
            board_id = row.id
            self._update_row(board_id, {"status": "maintenance"})
            action = "board.repaired"
        try:
            self.files.create_database(board_id, GLOBAL_BOARD_DESCRIPTION)
            with self.boards.writer(board_id) as board:
                start = BoardStart(GLOBAL_BOARD_DESCRIPTION, self.settings.list_names, [])
                seed_board(board, start, new_id=self._new_id, now=self._clock)
                changes = {"name": GLOBAL_BOARD_NAME, "global": True}
                self._log(board, GLOBAL_BOARD_CREATOR, action, board_id, changes)
            self._activate(board_id)
        except Exception:
            self._update_row(board_id, {"status": "error"})
            raise
        logger.info("global_board_created", extra={"board_id": board_id, "action": action})
        return self.require_row(board_id)

    def create(
        self,
        actor: ActorContext,
        payload: BoardCreate,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[BoardEntry | JsonObject, bool]:
        """The new board and False, or the answer stored for a replayed key and True."""
        actor.require("boards:write")
        if payload.workflow_mode != "strict" or payload.default_execution_policy != "analysis_gate":
            actor.require_human("Setting board workflow mode")
        check_policy_fits_mode(payload.workflow_mode, payload.default_execution_policy)
        template = self._resolve_template(payload.template_id)
        check_new_selection(self.repositories, self.agents, payload)
        fingerprint = request_fingerprint({"op": "board.create", "payload": payload.model_dump()})
        board_id = self._new_id()
        if idempotency_key:
            replayed = self._replay_or_reserve(actor, idempotency_key, fingerprint, board_id)
            if replayed is not None:
                return replayed, True
        start = board_start(self.settings, payload, template)
        self._add_row(
            board_id,
            payload.name,
            start.description,
            workflow_mode=payload.workflow_mode,
            default_execution_policy=payload.default_execution_policy,
        )
        try:
            self.files.create_database(board_id, start.description)
            with self.boards.writer(board_id) as board:
                seed_board(board, start, new_id=self._new_id, now=self._clock)
                changes = created_changes(payload, start.names, template)
                self._log(board, actor, "board.created", board_id, changes)
            # Links first: a crash before the board turns active leaves it in "maintenance", which
            # the dashboard shows, instead of an active board that silently analyses nothing.
            link_new_selection(self.repositories, self.agents, board_id, payload)
            self._activate(board_id)
        except Exception:
            self._update_row(board_id, {"status": "error"})
            failure = {"_pending": False, "board_id": board_id, "error": "creation_failed"}
            self._remember(actor, idempotency_key, fingerprint, failure)
            raise
        result = self.get(board_id)
        self._remember(actor, idempotency_key, fingerprint, result)
        return result, False

    def _replay_or_reserve(
        self, actor: ActorContext, key: str, fingerprint: str, board_id: str
    ) -> BoardEntry | JsonObject | None:
        return boards_idempotency.replay_or_reserve(
            self.store,
            self.settings,
            actor,
            key,
            fingerprint,
            board_id,
            clock=self._clock,
            serialize=self.serialize,
        )

    def _remember(
        self,
        actor: ActorContext,
        key: str | None,
        fingerprint: str,
        response: Mapping[str, object],
    ) -> None:
        boards_idempotency.remember(
            self.store, self.settings, actor, key, fingerprint, response, clock=self._clock
        )

    def update(self, actor: ActorContext, board_id: str, payload: BoardUpdate) -> BoardEntry:
        actor.require("boards:write")
        board_id = (row := self.require_row(board_id)).id
        if payload.name is not None and payload.name != row.name:
            refuse_global(row, "rename")
        if payload.workflow_mode is not None or payload.default_execution_policy is not None:
            actor.require_human("Changing board workflow mode")
            refuse_global(row, "change workflow mode")
        changes, before = row_changes(row, payload)
        repository_ids = payload.repository_ids
        if repository_ids is None and payload.repository_paths is not None:
            # Globs alone keep the selection and replace the globs of the links the board has.
            repository_ids = [link.repository_id for link in self._repository_links(board_id)]
        selection = checked_selection(self.repositories, self.agents, row, payload, repository_ids)
        if not changes:
            relink(self.repositories, self.agents, board_id, selection)
            if selection.repository_ids is not None or selection.agent_ids is not None:
                return self.get(board_id)
            return self.serialize(row)
        self._update_row(board_id, changes)
        with self.boards.writer(board_id) as board:
            after = dict(changes)
            self._log(board, actor, "board.updated", board_id, {"before": before, "after": after})
        relink(self.repositories, self.agents, board_id, selection)
        return self.get(board_id)

    def archive(self, actor: ActorContext, board_id: str) -> BoardEntry:
        actor.require("boards:write")
        board_id = (row := self.require_project_board(board_id, "archive")).id
        if row.status == "archived":
            return self.serialize(row)
        self._update_row(board_id, {"status": "archived", "archived_at": self._now()})
        if self.boards.exists(board_id):
            try:
                with self.boards.writer(board_id) as board:
                    self._log(board, actor, "board.archived", board_id)
            except ServiceUnavailable as exc:
                # The archive is the registry's decision and is already made. A board whose
                # database cannot be opened (unreadable, or not at the schema head) has to be
                # archivable, because archiving is the way to delete it; only the board's own
                # record of the archive is missing, and the log says so.
                logger.error(
                    exc.code, extra={"board_id": board_id, "skipped": "board_archived_activity"}
                )
        return self.get(board_id)

    def restore(self, actor: ActorContext, board_id: str) -> BoardEntry:
        actor.require("boards:write")
        board_id = (row := self.require_row(board_id)).id
        if row.status != "archived":
            raise Conflict("Only archived boards can be restored")
        if not self.boards.exists(board_id):
            raise NotFound("Board database not found")
        self._update_row(board_id, {"status": "active", "archived_at": None})
        with self.boards.writer(board_id) as board:
            self._log(board, actor, "board.restored", board_id)
        return self.get(board_id)

    def duplicate(self, actor: ActorContext, board_id: str, name: str | None = None) -> BoardEntry:
        actor.require("boards:write")
        board_id = (source := self.require_project_board(board_id, "duplicate")).id
        if not self.boards.exists(board_id):
            raise NotFound("Board database not found")
        new_id = self._new_id()
        human = actor.is_user and actor.credential_id is None
        self._add_row(
            new_id,
            name or f"{source.name} (copy)",
            source.description,
            workflow_mode=source.workflow_mode if human else "strict",
            default_execution_policy=(
                source.default_execution_policy if human else "analysis_gate"
            ),
        )
        try:
            self.files.snapshot(board_id, self.files.path(new_id))
            self._copy_attachments(source_board_id=board_id, target_board_id=new_id)
            with self.boards.writer(new_id) as board:
                board.metadata.claim(new_id, now=self._now())
                changes = {"source_board_id": board_id}
                self._log(board, actor, "board.duplicated", new_id, changes)
            self._activate(new_id)
        except Exception:
            self._update_row(new_id, {"status": "error"})
            raise
        return self.get(new_id)

    def delete(self, actor: ActorContext, board_id: str, confirm_name: str) -> None:
        actor.require("boards:admin")
        board_id = (row := self.require_project_board(board_id, "delete")).id
        check_deletable(row, confirm_name)
        # Order matters: everything on disk goes first, so an interrupted delete leaves a row that
        # can be deleted again rather than a row pointing at files that no longer exist.
        remove_board_files(self.files, self.settings, board_id)
        # The links go first, through the repository service, so a mirrored repository this was
        # the last board of loses its mirror too.
        self.repositories.set_board_links(row.id, [])
        with self.store.writer() as repos:
            repos.boards.delete(board_id)

    def export_archive(self, actor: ActorContext, board_id: str) -> bytes:
        actor.require("boards:write")
        board_id = (row := self.require_project_board(board_id, "export")).id
        if not self.boards.exists(board_id):
            raise NotFound("Board database not found")
        return boards_archive.export_archive(
            self.files, self.settings, board_id, row, now=self._clock
        )

    def _copy_attachments(self, *, source_board_id: str, target_board_id: str) -> int:
        return boards_archive.copy_attachments(
            self.files,
            self.settings,
            source_board_id=source_board_id,
            target_board_id=target_board_id,
        )

    def import_archive(self, actor: ActorContext, data: bytes) -> BoardEntry:
        board_id = boards_archive.import_archive(
            actor,
            data,
            settings=self.settings,
            store=self.store,
            boards=self.boards,
            files=self.files,
            migrations=self.migrations,
            schema=self.schema,
            now=self._clock,
            new_id=self._new_id,
        )
        return self.get(board_id)

    def recover(self) -> list[str]:
        """Repair registry rows left in an intermediate state by an interrupted operation."""
        with self.store.reader() as repos:
            interrupted = repos.boards.with_status("maintenance")
        recovered: list[str] = []
        for row in interrupted:
            status = "active" if self.boards.exists(row.id) else "error"
            self._update_row(row.id, {"status": status})
            recovered.append(row.id)
        return recovered

    def ensure_active(self, board_id: str) -> BoardsRow:
        board_id = (row := self.require_row(board_id)).id
        require_takes_writes(row)
        if not self.boards.exists(board_id):
            raise NotFound("Board database not found")
        return row


__all__ = [
    "ALLOWED_STATUSES",
    "DEFAULT_EXECUTION_POLICIES",
    "EXPORT_FORMAT_VERSION",
    "GLOBAL_BOARD_CREATOR",
    "GLOBAL_BOARD_DESCRIPTION",
    "GLOBAL_BOARD_MISSING",
    "GLOBAL_BOARD_NAME",
    "GLOBAL_BOARD_RESERVED",
    "IMPORT_REFUSALS",
    "MANIFEST_MAX_BYTES",
    "MAX_ARCHIVE_ATTACHMENTS",
    "WORKFLOW_MODES",
    "AgentSelection",
    "BoardCounters",
    "BoardEntry",
    "BoardSchema",
    "BoardService",
    "Counts",
    "ImportRefusal",
    "JsonObject",
    "RepositorySelection",
    "TemplateResolver",
    "board_default_execution_policy",
    "board_status",
    "board_workflow_mode",
    "project_boards",
    "refuse_global",
]
