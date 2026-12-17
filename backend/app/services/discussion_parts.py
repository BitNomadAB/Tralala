"""What the discussion service shares with the parts it hands its work to.

``DiscussionService`` (``discussions``) is the facade every interface calls; the work behind most
of its methods lives in sibling modules (``discussion_creation``, ``discussion_messages``,
``discussion_reading``, ``discussion_thread_changes``), which read the service's own parts
through ``DiscussionHost`` while they run, so a part the service holds is the one they use. The
helpers here record and publish a thread's events, write its activity and check the text a key
writes for people, the same way for the facade and for each part.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Protocol

from ..core.context import ActorContext
from ..core.dates import Clock
from ..core.errors import NotFound, ValidationFailure
from ..db.generated.board import CardsRow, DiscussionThreadsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.registry import RegistryUnitOfWork
from .activity import discussion_activity
from .agents import RoleSnapshot
from .board_work import BoardReach
from .conversation_plain import require_for_you
from .discussion_notices import global_board_id
from .discussion_views import DiscussionEntry
from .events import Event, EventService
from .organisation_overview import OrganisationOverview


class BoardChecks(Protocol):
    def require_row(self, board_id: str) -> object: ...

    def ensure_active(self, board_id: str) -> object: ...


class RoleSnapshots(Protocol):
    def role_snapshot(self, agent_id: str) -> RoleSnapshot: ...


class RoundStarts(Protocol):
    def start(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        *,
        rounds: int | None = None,
        autonomous: bool = False,
        background: bool | None = None,
    ) -> object: ...


class DiscussionHost(Protocol):
    """The discussion service as its parts read it, each time they need it."""

    @property
    def board_service(self) -> BoardChecks: ...

    @property
    def agent(self) -> RoleSnapshots: ...

    @property
    def store(self) -> BoardUnitOfWork: ...

    @property
    def registry(self) -> RegistryUnitOfWork: ...

    @property
    def runs(self) -> RoundStarts: ...

    @property
    def events(self) -> EventService: ...

    @property
    def overview(self) -> Callable[[], OrganisationOverview]: ...

    @property
    def clock(self) -> Clock: ...

    @property
    def new_id(self) -> Callable[[], str]: ...

    def get(
        self, board_id: str, discussion_id: str, *, reader: ActorContext
    ) -> DiscussionEntry: ...

    def write_reach(self, actor: ActorContext, board_id: str) -> BoardReach | None: ...


def record(
    host: DiscussionHost,
    repos: BoardRepositories,
    discussion_id: str,
    type: str,
    payload: Mapping[str, object],
    actor: ActorContext | None = None,
) -> Event:
    """Record one of the thread's events in the transaction that writes it."""
    return host.events.record(
        repos, discussion_id=discussion_id, type=type, payload=payload, actor=actor
    )


def publish(host: DiscussionHost, board_id: str, *events: Event | None) -> None:
    """Publish the recorded events once their transaction committed."""
    for event in events:
        if event is not None:
            host.events.publish(board_id, event)


def log(
    host: DiscussionHost,
    repos: BoardRepositories,
    actor: ActorContext,
    action: str,
    thread: DiscussionThreadsRow,
    changes: Mapping[str, object],
    now: str,
) -> None:
    """Write the thread's activity entry."""
    repos.activity.add(
        discussion_activity(
            actor,
            action=action,
            card_id=thread.card_id,
            discussion_id=thread.id,
            changes=changes,
            entry_id=host.new_id(),
            timestamp=now,
        )
    )


def is_global(host: DiscussionHost, board_id: str) -> bool:
    """Whether the board is the global one, the home of threads that belong to no project."""
    return board_id == global_board_id(host.registry)


def installation_names(host: DiscussionHost) -> list[str]:
    """Board, repository and agent names that ``for_you`` text may use without tripping
    the code-symbol check."""
    with host.registry.reader() as registry:
        return [
            *(row.name for row in registry.boards.all() if row.is_global == 0),
            *(row.name for row in registry.code_repositories.all()),
            *(row.name for row in registry.agents.listing(contains=None, enabled=None)),
        ]


def human_text(actor: ActorContext, text: str | None, *, known: Sequence[str]) -> str | None:
    """Validate ``for_you`` text for AI keys; accept optional text for signed-in people."""
    if actor.credential_id is not None:
        return require_for_you(text, field="for_you", known=known)
    if text is None:
        return None
    return text.strip() or None


def stored_thread(repos: BoardRepositories, discussion_id: str) -> DiscussionThreadsRow:
    """The thread as it is stored; one that does not exist is ``404``."""
    thread = repos.threads.get(discussion_id)
    if thread is None:
        raise NotFound("Discussion not found")
    return thread


def resolve_ticket(repos: BoardRepositories, reference: str) -> CardsRow:
    """The Ticket a message points at, by its id or its key, on this board; unknown is ``422``."""
    card = repos.cards.get(reference) or repos.cards.by_key(reference)
    if card is None:
        raise ValidationFailure(
            "The message points at a Ticket that is not on this board",
            details={"field": "ticket", "ticket": reference},
        )
    return card
