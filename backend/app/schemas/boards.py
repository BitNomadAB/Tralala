from __future__ import annotations

import re
from typing import Annotated, ClassVar, Literal

from pydantic import AfterValidator, Field, JsonValue, StringConstraints

from .common import (
    DeclaredOutModel,
    DeclaredSparseOutModel,
    Id,
    LongText,
    Name,
    OutModel,
    StrictModel,
)

BoardStatus = Literal["active", "archived", "maintenance", "error", "migration_failed"]
WorkflowMode = Literal["strict", "fasttrack"]
DefaultExecutionPolicy = Literal["analysis_gate", "autopilot"]

MAX_GLOBS = 20
"""The most globs one list of a repository link may hold."""
MAX_GLOB_CHARS = 200
"""The longest glob, in characters."""
_DRIVE = re.compile(r"^[A-Za-z]:")


def relative_glob(glob: str) -> str:
    """A glob over the POSIX paths below a repository's root, as the snapshot reads them: never an
    absolute path, never a step out of the repository, and ``/`` between folders."""
    if "\\" in glob:
        raise ValueError("a glob separates folders with '/', never with a backslash")
    if glob.startswith("/") or _DRIVE.match(glob):
        raise ValueError("a glob is relative to the repository root, not an absolute path")
    if ".." in glob.split("/"):
        raise ValueError("a glob may not contain a '..' segment")
    return glob


Glob = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_GLOB_CHARS),
    AfterValidator(relative_glob),
]


class RepositoryPaths(StrictModel):
    """Which files of one linked repository a run's snapshot reads; both empty is all of them."""

    focus_paths: list[Glob] = Field(
        default_factory=list,
        max_length=MAX_GLOBS,
        description="When not empty, only files one of these globs matches are read",
    )
    exclude_paths: list[Glob] = Field(
        default_factory=list,
        max_length=MAX_GLOBS,
        description="Files one of these globs matches are never read",
    )


class BoardCreate(StrictModel):
    name: Name
    description: LongText = ""
    lists: list[Name] | None = Field(
        default=None, description="Optional initial list names; defaults to Backlog..Done"
    )
    template_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional saved template whose description, lists and labels are applied",
    )
    repository_ids: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Repositories this board is about; chosen from the repository list",
    )
    repository_paths: dict[Id, RepositoryPaths] = Field(
        default_factory=dict,
        max_length=50,
        description="Focus and exclude globs by repository id; each id must be in repository_ids",
    )
    agent_ids: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Agents that work on this board; chosen from the agent list",
    )
    workflow_mode: WorkflowMode = Field(
        default="strict",
        description="Board governance mode: strict (default) or fasttrack",
    )
    default_execution_policy: DefaultExecutionPolicy = Field(
        default="analysis_gate",
        description=(
            "Default Loop execution policy on a Fasttrack board: analysis_gate or autopilot"
        ),
    )


class BoardUpdate(StrictModel):
    name: Name | None = None
    description: LongText | None = None
    repository_ids: list[str] | None = Field(
        default=None,
        max_length=50,
        description="Replace the board's repository selection; omit to keep it",
    )
    repository_paths: dict[Id, RepositoryPaths] | None = Field(
        default=None,
        max_length=50,
        description=(
            "Replace the globs of every linked repository (one without an entry reads all of it);"
            " omit to keep each kept repository's globs"
        ),
    )
    agent_ids: list[str] | None = Field(
        default=None,
        max_length=50,
        description="Replace the board's agent selection; omit to keep it",
    )
    workflow_mode: WorkflowMode | None = Field(
        default=None,
        description="Change board governance mode: strict or fasttrack (signed-in person only)",
    )
    default_execution_policy: DefaultExecutionPolicy | None = Field(
        default=None,
        description=(
            "Change default Loop execution policy for Fasttrack boards (signed-in person only)"
        ),
    )


class RepositoryPathsOut(DeclaredOutModel):
    """The globs of one linked repository (``repository_links.LinkPaths``)."""

    focus_paths: list[str]
    exclude_paths: list[str]


class BoardOut(DeclaredOutModel):
    """A board as ``BoardService.serialize`` answers it (``boards_registry.BoardEntry``)."""

    id: str
    name: str
    description: str
    status: BoardStatus
    created_at: str
    updated_at: str
    archived_at: str | None = None
    schema_version: int
    schema_revision: str | None = None
    loop_count: int = 0
    list_count: int = 0
    card_count: int = 0
    repository_ids: list[str] = Field(default_factory=list)
    agent_ids: list[str] = Field(default_factory=list)
    repository_paths: dict[str, RepositoryPathsOut] = Field(
        default_factory=dict,
        description="The globs of each linked repository that has any; absent means all files",
    )
    is_global: bool = Field(
        default=False,
        description="The installation's board for global threads, which is not a project board",
    )
    workflow_mode: WorkflowMode = Field(
        default="strict",
        description="Board governance mode: strict or fasttrack",
    )
    default_execution_policy: DefaultExecutionPolicy = Field(
        default="analysis_gate",
        description="Default Loop execution policy for Fasttrack boards",
    )


class BoardDeletedOut(DeclaredOutModel):
    """What deleting a board answers: its id, and that it is gone."""

    id: str
    deleted: bool


class BoardPersonOut(DeclaredOutModel):
    """A person a Ticket may be given to (``agents.AssignablePerson``)."""

    id: str
    name: str
    type: str


class AskableAgentOut(DeclaredOutModel):
    """An agent a worker may ask on the board (``agents.AskableAgent``)."""

    id: str
    name: str
    role_template_name: str | None


class BoardActorsOut(DeclaredOutModel):
    """Who a worker may assign (``people``) and who it may ask (``agents``) on a board."""

    people: list[BoardPersonOut]
    agents: list[AskableAgentOut]


class BoardValidationOut(DeclaredOutModel):
    """A board database's health (``backups.BoardValidation``): SQLite's integrity check, the
    broken references each as SQLite names them, the schema and the row counts."""

    board_id: str
    integrity: str
    foreign_key_violations: list[dict[str, JsonValue]]
    schema_version: int
    schema_revision: str | None
    counts: dict[str, int]
    ok: bool


class BoardMigrationOut(DeclaredOutModel):
    """What retrying a board's migration did (``MigrationReport``)."""

    chain: str
    board_id: str | None
    status: str
    from_revision: str | None
    to_revision: str | None
    backup: str | None
    duration_ms: int
    adopted: bool
    error: str | None


class BackupOut(DeclaredOutModel):
    """One snapshot of a board (``backups.BackupEntry``)."""

    name: str
    size_bytes: int
    has_attachments: bool
    attachments_size_bytes: int
    created_at: str


class ArchivedFilesOut(DeclaredOutModel):
    """The board's files archived beside a snapshot (``backups.ArchivedFiles``)."""

    files: int
    size_bytes: int


class FileVerificationOut(DeclaredOutModel):
    """SQLite's integrity check of one snapshot file (``FileVerification``)."""

    integrity: str
    ok: bool


class BackupCreatedOut(DeclaredOutModel):
    """A snapshot just written and verified (``backups.BackupCreated``)."""

    name: str
    size_bytes: int
    attachments: ArchivedFilesOut
    created_at: str
    verification: FileVerificationOut


class RestoredFilesOut(DeclaredSparseOutModel):
    """The board's files a restore put back (``backups.RestoredFiles``); ``reason`` says why
    none were, and is answered only then."""

    given_only: ClassVar[frozenset[str]] = frozenset({"reason"})

    restored: int
    skipped: bool
    reason: str | None = None


class BackupRestoredOut(DeclaredSparseOutModel):
    """A board restored from a snapshot (``backups.BackupRestored``); ``warning`` is answered
    only when the board's files were not part of the snapshot."""

    given_only: ClassVar[frozenset[str]] = frozenset({"warning"})

    restored_from: str
    board_id: str
    attachments: RestoredFilesOut
    verification: BoardValidationOut
    warning: str | None = None


class BoardListOut(OutModel):
    items: list[BoardOut]
    total: int
    limit: int
    offset: int
    has_more: bool


class BoardDelete(StrictModel):
    confirm_name: Name
