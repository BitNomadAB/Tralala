from __future__ import annotations

from collections.abc import Callable
from typing import TypedDict
from uuid import uuid4

from ..core.context import ActorContext
from ..core.dates import utcnow
from ..core.errors import NotFound
from ..db.generated.board import DiscussionThreadsRow
from ..repositories.board import BoardUnitOfWork
from ..repositories.discussions import NO_REPLIES, ThreadState
from ..repositories.registry import RegistryUnitOfWork
from ..schemas.discussions import (
    DiscussionCreate,
    DiscussionMessageCreate,
    DiscussionMessageUpdate,
    DiscussionRouteSet,
    DiscussionScope,
    DiscussionUpdate,
    PrivateDiscussionCreate,
    PrivateDiscussionNamed,
    PrivateParticipantIn,
)
from . import discussion_messages, discussion_reading, discussion_thread_changes
from .board_work import BoardReach, RouteKey
from .boards import GLOBAL_BOARD_MISSING
from .discussion_closing import close_thread, reopen_thread
from .discussion_creation import create_private_thread, create_thread
from .discussion_editing import delete_thread as soft_delete_thread
from .discussion_inbox import InboxPage, read_inbox
from .discussion_notices import Notices, global_board_id, read_global_notices, read_notices
from .discussion_parts import BoardChecks, RoleSnapshots, is_global, publish, stored_thread
from .discussion_privacy import (
    effective,
    ensure_may_write,
    is_private,
    readable,
    signed_in_person,
    silent_before,
    thread_reader,
)
from .discussion_private_names import resolve_named
from .discussion_private_threads import PrivateThreadView
from .discussion_reading import ReadMarker, unread_for
from .discussion_route_access import WriteReach, routed_boards
from .discussion_routes import route_view
from .discussion_views import DiscussionEntry, private_views, round_synthesis, serialize
from .events import EventService
from .global_roles import read_roles
from .organisation_overview import OrganisationOverview
from .runs import RunService


class DiscussionPage(TypedDict):
    """One page of a board's threads and how many the same filters find for the same reader."""

    items: list[DiscussionEntry]
    total: int


def _new_id() -> str:
    return str(uuid4())


class DiscussionService:
    """Discussions on a Ticket or on the board itself. Participants keep an immutable role
    snapshot."""

    def __init__(
        self,
        board_service: BoardChecks,
        agent_service: RoleSnapshots,
        store: BoardUnitOfWork,
        registry: RegistryUnitOfWork,
        *,
        runs: RunService,
        events: EventService,
        overview: Callable[[], OrganisationOverview],
        reach: WriteReach,
        clock: Callable[[], str] = utcnow,
        new_id: Callable[[], str] = _new_id,
    ) -> None:
        self.board_service = board_service
        self.agent = agent_service
        self.store = store
        self.registry = registry
        self._clock = clock
        self._new_id = new_id
        # Every part is required, so no composition leaves one out: a thread's events are always
        # recorded, a round that should start is always asked for, and a route is always checked.
        # The rounds of a thread (``RunService``), built before this service: it reads the boards
        # through ``reach``, never through this service.
        self.runs = runs
        self.events = events
        # The installation's overview a route is checked against (``organisation_overview``).
        self.overview = overview
        # Which key works with which board: a routed global thread reaches those keys alone
        # (``discussion_route_access``); the same object the run service checks a round with.
        self.reach = reach
        self.board_work = reach.board_work

    @property
    def clock(self) -> Callable[[], str]:
        """The service's clock, as the parts it delegates to read it (``discussion_parts``)."""
        return self._clock

    @property
    def new_id(self) -> Callable[[], str]:
        """The service's id maker, as the parts it delegates to read it."""
        return self._new_id

    def review(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        *,
        decision: str,
        reason: str = "",
    ) -> DiscussionEntry:
        """Human-only final decision. Approving never executes ticket changes."""
        actor.require("discussions:admin")
        return discussion_thread_changes.review(
            self, actor, board_id, discussion_id, decision=decision, reason=reason
        )

    def close(self, actor: ActorContext, board_id: str, discussion_id: str) -> DiscussionEntry:
        """The opener closes the thread, and a signed-in person a private one
        (``discussion_closing``). A private thread the actor may not read is ``404``, as a thread
        that does not exist (``discussion_privacy``)."""
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        with self.store.writer(board_id) as repos:
            readable(repos, actor, discussion_id)
            event = close_thread(
                repos,
                actor,
                discussion_id,
                now=self._clock(),
                new_id=self._new_id,
                events=self.events,
            )
        publish(self, board_id, event)
        return self.get(board_id, discussion_id, reader=actor)

    def reopen(self, actor: ActorContext, board_id: str, discussion_id: str) -> DiscussionEntry:
        """The opener, or a signed-in person, opens a closed thread again
        (``discussion_closing``). A key outside a routed global thread's route is ``403
        routed_elsewhere`` (``discussion_route_access``), and a private thread the actor may not
        read is ``404`` (``discussion_privacy.ensure_may_write``)."""
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        reach = self.write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            ensure_may_write(repos, actor, stored_thread(repos, discussion_id), reach)
            event = reopen_thread(
                repos,
                actor,
                discussion_id,
                now=self._clock(),
                new_id=self._new_id,
                events=self.events,
            )
        publish(self, board_id, event)
        return self.get(board_id, discussion_id, reader=actor)

    def set_route(
        self, actor: ActorContext, board_id: str, discussion_id: str, payload: DiscussionRouteSet
    ) -> DiscussionEntry:
        """The opener or a signed-in person points a global thread at project boards, code
        repositories and registered agents, by name or id (``discussion_routes``); no name at all
        clears the route, so the thread stays global, and the roles' answers no longer set it.
        Anyone else is ``403 not_opener``, a thread elsewhere ``409 route_not_global`` and a name
        the overview does not hold ``422 route_unknown``. A routed agent with an address of its own
        joins the thread, so the next round asks it."""
        actor.require("discussions:write")
        return discussion_thread_changes.set_route(self, actor, board_id, discussion_id, payload)

    # --- queries -------------------------------------------------------------

    def list(
        self,
        board_id: str,
        *,
        status: str | None = None,
        card_id: str | None = None,
        limit: int = 50,
        scope: DiscussionScope | None = None,
        state: ThreadState | None = None,
        reader: ActorContext,
    ) -> list[DiscussionEntry]:
        """The threads of ``list_page`` without their count."""
        return self._list(
            board_id,
            status=status,
            card_id=card_id,
            limit=limit,
            scope=scope,
            state=state,
            reader=reader,
            counted=False,
        )["items"]

    def list_page(
        self,
        board_id: str,
        *,
        status: str | None = None,
        card_id: str | None = None,
        limit: int = 50,
        scope: DiscussionScope | None = None,
        state: ThreadState | None = None,
        reader: ActorContext,
    ) -> DiscussionPage:
        """At most ``limit`` threads as ``list`` reads them, and ``total``: how many the same
        filters find for the same reader, counted in the same reader by the same condition, so a
        private thread the reader may not read is neither listed nor counted."""
        return self._list(
            board_id,
            status=status,
            card_id=card_id,
            limit=limit,
            scope=scope,
            state=state,
            reader=reader,
            counted=True,
        )

    def _list(
        self,
        board_id: str,
        *,
        status: str | None,
        card_id: str | None,
        limit: int,
        scope: DiscussionScope | None,
        state: ThreadState | None,
        reader: ActorContext,
        counted: bool,
    ) -> DiscussionPage:
        """The board's threads by most recent activity, optionally in one status or on one
        Ticket (its Discussions tab); ``scope`` keeps those on the board itself (``board``) or
        those on a Ticket (``ticket``), ``state`` the open or the closed ones. Each row says
        whether it holds something new for ``reader`` (``unread``) and whether the reader opened
        it (``opened_by_me``). Only the threads the reader may read are listed: a private one
        only for a signed-in person and its participants (``discussion_privacy``). Reading never
        moves a marker."""
        self.board_service.require_row(board_id)
        on_global = self._is_global(board_id)
        now = self._clock()
        board_level = None if scope is None else scope == "board"
        with self.store.reader(board_id) as repos:
            threads = repos.threads.newest(
                status=status or None,
                card_id=card_id or None,
                limit=limit,
                board_level=board_level,
                state=state,
                reader=thread_reader(reader),
                silent_before=silent_before(now),
            )
            total = len(threads)
            if counted:
                total = repos.threads.count_newest(
                    status=status or None,
                    card_id=card_id or None,
                    board_level=board_level,
                    state=state,
                    reader=thread_reader(reader),
                    silent_before=silent_before(now),
                )
            unread = unread_for(repos, reader, threads)
            ids = [thread.id for thread in threads]
            replies = repos.messages.replies(ids) if threads else {}
            # Each thread's newest round, read once for the page: the verdict and the sides a
            # Ticket's Discussions tab shows without reading every thread's detail.
            rounds = repos.rounds.newest_for_threads(ids) if threads else {}
            entries: list[DiscussionEntry] = []
            for thread in threads:
                entry = serialize(
                    repos,
                    effective(thread, now),
                    reader=reader,
                    unread=thread.id in unread,
                    replies=replies.get(thread.id, NO_REPLIES),
                )
                entry["synthesis"] = round_synthesis(rounds.get(thread.id))
                if on_global:
                    entry["roles"] = read_roles(repos, thread.id)
                    entry["route"] = route_view(thread)
                entries.append(entry)
            return {"items": entries, "total": total}

    def get(self, board_id: str, discussion_id: str, *, reader: ActorContext) -> DiscussionEntry:
        """One thread with its detail, ``unread`` and ``opened_by_me`` as ``list`` reads them; a
        question also lists the private threads opened out of it that the reader may read
        (``private_threads``). A private thread the reader may not read is ``404``, as a thread
        that does not exist (``discussion_privacy.readable``). A signed-in person also reads the
        keys a routed question reaches (``route_keys``)."""
        self.board_service.require_row(board_id)
        on_global = self._is_global(board_id)
        now = self._clock()
        with self.store.reader(board_id) as repos:
            thread = effective(readable(repos, reader, discussion_id), now)
            unread = thread.id in unread_for(repos, reader, [thread])
            entry = serialize(repos, thread, with_detail=True, reader=reader, unread=unread)
            entry["private_threads"] = private_views(repos, thread, now, reader)
            if on_global:
                entry["roles"] = read_roles(repos, thread.id)
                entry["route"] = route_view(thread)
        entry["route_keys"] = self._route_keys(reader, thread) if on_global else []
        return entry

    def _route_keys(self, reader: ActorContext, thread: DiscussionThreadsRow) -> list[RouteKey]:
        """The keys a question's route reaches, which a person may name in a private thread out of
        it: the keys that worked with one of its routed boards within the window. Only for a
        signed-in person, never for a call through a key, and none for a private thread, a thread
        on a Ticket or a question without a valid route."""
        if not signed_in_person(reader) or is_private(thread) or thread.card_id is not None:
            return []
        boards = routed_boards(thread, self.board_work.reach(None))
        return self.board_work.route_keys({point["id"]: point["name"] for point in boards})

    def private_threads(
        self, board_id: str, discussion_id: str, *, reader: ActorContext
    ) -> list[PrivateThreadView]:
        """The private threads opened out of the question that the reader may read, oldest
        first, each as it stands now with who takes part. A question the reader may not read is
        ``404``."""
        self.board_service.require_row(board_id)
        now = self._clock()
        with self.store.reader(board_id) as repos:
            parent = readable(repos, reader, discussion_id)
            return private_views(repos, parent, now, reader)

    def _is_global(self, board_id: str) -> bool:
        """Whether the board is the global one, the home of threads that belong to no project."""
        return is_global(self, board_id)

    def _reach(self, actor: ActorContext) -> BoardReach:
        """The boards as a route reads them for the actor: what it worked with only when a route
        narrows it (``discussion_route_access.narrowed``)."""
        return self.reach.of(actor)

    def write_reach(self, actor: ActorContext, board_id: str) -> BoardReach | None:
        """The reach a write by the actor on the board is checked against: ``None`` when no route
        can narrow it, for a person or on a board that is not the global one. It is read from the
        registry before the board's transaction opens; the thread, its route and its participants
        are read inside the transaction that writes (``discussion_privacy.ensure_may_write``), and
        so does a round and pausing, resuming or stopping one (``RunService``, which is given the
        same ``WriteReach``)."""
        return self.reach(actor, board_id)

    def inbox(self, actor: ActorContext) -> InboxPage:
        """What waits for the person across every board that is not archived: the threads that
        wait for a decision, the ones the agents are talking in and the decided ones, each with
        what is new for the actor (``discussion_inbox``). It names the boards, so it needs
        ``boards:read`` beside ``discussions:read``."""
        actor.require("boards:read")
        actor.require("discussions:read")
        return read_inbox(self.registry, self.store, actor, now=self._clock())

    def notices(self, actor: ActorContext, board_id: str | None) -> Notices | None:
        """What waits for the actor in the discussions of one board and of the global board, or
        without ``board_id`` of every board that is not archived, which names the boards and so
        needs ``boards:read`` beside ``discussions:read``; ``None`` when nothing waits
        (``discussion_notices``). A routed global thread's open question reaches a key only when
        it works with a routed board (``discussion_route_access``), and a private thread only
        those who may read it (``discussion_privacy``)."""
        actor.require("discussions:read")
        if board_id is None:
            actor.require("boards:read")
        return read_notices(
            self.registry, self.store, actor, board_id, self._reach(actor), now=self._clock()
        )

    def global_notices(self, actor: ActorContext) -> Notices | None:
        """What waits for the actor in the global threads alone, for a call that names no board;
        ``None`` when nothing waits or the global board does not exist yet."""
        actor.require("discussions:read")
        return read_global_notices(self.store, actor, self._reach(actor), now=self._clock())

    def mark_read(self, actor: ActorContext, board_id: str, discussion_id: str) -> ReadMarker:
        """The actor has read the thread now: its marker moves to now and to the thread's newest
        message (made if it is new), so only what someone else writes after that message is new
        for the actor, in the same second too. It is the reader's own bookkeeping, so it needs
        ``discussions:read`` and is kept on an archived board too. A private thread the actor may
        not read is ``404``, as a thread that does not exist."""
        actor.require("discussions:read")
        return discussion_reading.mark_read(self, actor, board_id, discussion_id)

    def handed_over(self, actor: ActorContext, board_id: str, discussion_id: str) -> None:
        """The actor was just handed the thread in an answer (a worker tool that answers the
        whole thread), so what it holds now is read for them. The marker is kept only for an
        actor who may read discussions, and its absence is never a refusal: the answer the
        actor asked for has already been given."""
        return discussion_reading.handed_over(self, actor, board_id, discussion_id)

    # --- commands ------------------------------------------------------------

    def create_global(
        self, actor: ActorContext, payload: DiscussionCreate
    ) -> tuple[str, DiscussionEntry]:
        """Open a thread on the global board, the home of threads that belong to no project, as
        ``create`` opens one; the board's id with the thread. Before a start made the board it is
        ``404 global_board_missing``."""
        actor.require("discussions:write")
        board_id = global_board_id(self.registry)
        if board_id is None:
            raise NotFound("The global board does not exist yet", code=GLOBAL_BOARD_MISSING)
        return board_id, self.create(actor, board_id, payload)

    def create(
        self,
        actor: ActorContext,
        board_id: str,
        payload: DiscussionCreate,
        *,
        ticket: str | None = None,
        start_roles: bool = True,
    ) -> DiscussionEntry:
        """Open a thread with its question as the first message, which may point at a Ticket on
        the board (``ticket``, its id or key; unknown is ``422``). A thread on the global board
        takes every enabled organisation role as a participant and starts their round in the
        background (``discussion_creation``); its answer says where the roles stand (``roles``). A
        caller that names its own agents and starts its own round (``ask_agents``) passes
        ``start_roles=False``, so the thread keeps the agents it named and no second round is
        started beside its own."""
        actor.require("discussions:write")
        return create_thread(self, actor, board_id, payload, ticket=ticket, start_roles=start_roles)

    def create_private(
        self,
        actor: ActorContext,
        board_id: str,
        parent_id: str | None,
        payload: PrivateDiscussionCreate,
    ) -> DiscussionEntry:
        """Open a private thread on the board — either as a follow-up out of the question
        ``parent_id`` or standalone (``parent_id=None``) — with its question as the first message
        and the participants named, the opener always among them (``discussion_private_threads``).
        When ``parent_id`` is given, who may open it is checked by ``ensure_may_open`` (``403
        not_in_question``), the question must be on the board itself (``409 parent_on_ticket``)
        and not private (``409 parent_private``), and a question the actor may not read is
        ``404``; without ``parent_id`` any actor with ``discussions:write`` on the board may open
        a standalone private thread directly. A participant that is no enabled local agent, key or
        person is ``422 participant_unknown``. No round starts and nobody else is signalled; the
        thread is a manual one."""
        actor.require("discussions:write")
        return create_private_thread(self, actor, board_id, parent_id, payload)

    def create_private_named(
        self,
        actor: ActorContext,
        board_id: str,
        parent_id: str | None,
        payload: PrivateDiscussionNamed,
    ) -> DiscussionEntry:
        """``create_private`` with each participant named as a worker names it, by its name or
        its id (``discussion_private_names``): a name that no enabled entry of its kind bears is
        ``422 participant_unknown``, one that more than one bears ``422 participant_ambiguous``.
        Every other rule and refusal is ``create_private``'s."""
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        with self.registry.reader() as registry:
            found = [
                resolve_named(registry, entry.kind, entry.name) for entry in payload.participants
            ]
        resolved = PrivateDiscussionCreate(
            title=payload.title,
            question=payload.question,
            human_goal=payload.human_goal,
            participants=[
                PrivateParticipantIn(kind=member.kind, id=member.participant_id)
                for member in found
            ],
        )
        return self.create_private(actor, board_id, parent_id, resolved)

    def edit(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        payload: DiscussionUpdate,
    ) -> DiscussionEntry:
        """Edit a discussion thread's title and/or opening question."""
        actor.require("discussions:write")
        return discussion_thread_changes.edit(self, actor, board_id, discussion_id, payload)

    def delete(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
    ) -> dict[str, object]:
        """Soft-delete a discussion thread (and its live private follow-up threads)."""
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        reach = self.write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            ensure_may_write(repos, actor, stored_thread(repos, discussion_id), reach)
            recorded = soft_delete_thread(
                repos,
                actor,
                discussion_id,
                now=self._clock(),
                new_id=self._new_id,
                events=self.events,
            )
        for event in recorded:
            publish(self, board_id, event)
        return {"deleted": True, "discussion_id": discussion_id}

    def edit_message(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        message_id: str,
        payload: DiscussionMessageUpdate,
    ) -> DiscussionEntry:
        """Edit one live message in a discussion thread."""
        actor.require("discussions:write")
        return discussion_messages.edit_message(
            self, actor, board_id, discussion_id, message_id, payload
        )

    def delete_message(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        message_id: str,
    ) -> DiscussionEntry:
        """Soft-delete one live message in a discussion thread."""
        actor.require("discussions:write")
        return discussion_messages.delete_message(self, actor, board_id, discussion_id, message_id)

    def add_message(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        payload: DiscussionMessageCreate,
    ) -> DiscussionEntry:
        """Post a message, which may point at a Ticket (``payload.ticket``). A closed thread takes
        it as a comment after the close (``after_closed``), stays closed and never starts a round;
        ``auto_run`` then reads ``thread_closed``. A key outside a routed global thread's route is
        ``403 routed_elsewhere`` (``discussion_route_access``), and a private thread the actor may
        not read is ``404``, as a thread that does not exist (``discussion_privacy``)."""
        actor.require("discussions:write")
        return discussion_messages.add_message(self, actor, board_id, discussion_id, payload)
