from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from typing import Protocol, TypedDict
from uuid import uuid4

from ..core.context import ActorContext
from ..core.dates import utcnow
from ..core.errors import ApiError, Conflict, Forbidden, NotFound, ValidationFailure
from ..db.generated.board import (
    CardsRow,
    DiscussionMessagesRow,
    DiscussionOutcomesRow,
    DiscussionParticipantsRow,
    DiscussionRoundsRow,
    DiscussionThreadsRow,
)
from ..db.generated.registry import BoardsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.discussions import NO_REPLIES, Replies, ThreadState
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
from .activity import discussion_activity
from .agents import RoleSnapshot
from .board_reference import capture_for_thread
from .board_work import BoardReach, BoardWorkService, RouteKey
from .boards import GLOBAL_BOARD_MISSING
from .conversation_plain import require_for_you
from .discussion_answers import read_answer
from .discussion_closing import CLOSED, close_thread, reopen_thread
from .discussion_editing import (
    delete_message as soft_delete_message,
)
from .discussion_editing import (
    delete_thread as soft_delete_thread,
)
from .discussion_editing import (
    edit_message as update_message,
)
from .discussion_editing import (
    edit_thread as update_thread,
)
from .discussion_inbox import InboxPage, decided_by, last_reply_by, read_inbox, replies_of
from .discussion_notices import Notices, global_board_id, read_global_notices, read_notices
from .discussion_privacy import (
    OPEN,
    PRIVATE,
    closed_by_silence,
    effective,
    ensure_may_write,
    is_private,
    opener_kind,
    readable,
    signed_in_person,
    silent_before,
    silent_close,
    thread_reader,
)
from .discussion_private_names import resolve_named
from .discussion_private_threads import (
    PRIVATE_MAX_ROUNDS,
    Member,
    PrivateThreadView,
    ensure_may_open,
    ensure_parent,
    member_row,
    member_view,
    private_thread_view,
    requested_members,
    resolve_member,
    state_of,
    with_roles,
)
from .discussion_route_access import narrowed, routed_boards
from .discussion_routes import (
    RouteNames,
    checked_or_refused,
    ensure_global,
    ensure_may_route,
    joining,
    participant_row,
    reachable_agents,
    read_routing,
    route_json,
    route_view,
    source_of,
)
from .discussion_synthesis import latest_answers, positions, read_synthesis
from .discussion_titles import checked_title, ticket_title
from .events import HUMAN_REVIEW_COMPLETED, MESSAGE_CREATED, STATUS_CHANGED, Event, EventService
from .global_roles import RolesView, not_started, organisation_agent_ids, read_roles
from .loops import ensure_ticket_writable
from .mentions import extract_mentions
from .organisation_overview import OrganisationOverview
from .runs import CLOSED_THREAD_STATUSES, RunEntry, RunService, recent_runs

logger = logging.getLogger("tralala.discussions")

REVIEW_DECISIONS = {"approve": "approved", "veto": "vetoed", "rework": "rework_requested"}
# A human message starts one round in these modes; manual threads wait for an explicit run.
AUTO_RUN_MODES = frozenset({"roundtable", "autonomous"})
AGENT_TRIGGER = re.compile(r"(?<![\w.-])@agents?\b", re.IGNORECASE)

DiscussionEntry = dict[str, object]
"""A thread as the API answers it: its columns plus counts, the replies anyone but its opener
wrote (``reply_count``, ``last_reply_by``), its ticket and, in detail, its
participants, messages (each with its structured ``answer``), the newest round's ``synthesis``,
each participant's current ``positions``, the votes and the runs. A thread on the global board
also says where the organisation's roles stand (``roles``, a ``global_roles.RolesView``) and where
it is routed (``route``, a ``discussion_routes.RouteView``). Every thread says whether it is
``open`` or ``closed`` now (``state``; a private thread whose silence ran out is closed,
``closed_by_silence``) and its ``visibility``; a private thread names its question
(``parent_discussion_id``, ``parent_title``) and who takes part (``members``), and a question's
detail lists its private threads (``private_threads``) and, for a signed-in person, the keys its
route reaches (``route_keys``)."""

ROUTE_PRIVATE = "route_private"
"""The refusal of a route on a private thread: the route belongs to its question."""


class DiscussionPage(TypedDict):
    """One page of a board's threads and how many the same filters find for the same reader."""

    items: list[DiscussionEntry]
    total: int


class ReadMarker(TypedDict):
    """When an actor last read a thread."""

    discussion_id: str
    actor_id: str
    last_read_at: str


class BoardChecks(Protocol):
    def require_row(self, board_id: str) -> object: ...

    def ensure_active(self, board_id: str) -> object: ...


class RoleSnapshots(Protocol):
    def role_snapshot(self, agent_id: str) -> RoleSnapshot: ...


def requests_agent_reply(content: str, participants: Sequence[Mapping[str, object]]) -> bool:
    """`@agents` or a participant's name asks the thread to answer, whatever the mode."""
    if AGENT_TRIGGER.search(content):
        return True
    names = [
        {"id": str(participant["participant_id"]), "name": str(participant["display_name"])}
        for participant in participants
    ]
    return bool(extract_mentions(content, names))


def _new_id() -> str:
    return str(uuid4())


def _thread(repos: BoardRepositories, discussion_id: str) -> DiscussionThreadsRow:
    thread = repos.threads.get(discussion_id)
    if thread is None:
        raise NotFound("Discussion not found")
    return thread


def ref_ticket(card: CardsRow | None) -> dict[str, object] | None:
    """The Ticket a message points at, as the message answers it."""
    if card is None:
        return None
    return {
        "card_id": card.id,
        "ticket_key": card.ticket_key,
        "title": card.title,
        "loop_id": card.loop_id,
    }


def message_entry(row: DiscussionMessagesRow, ref: CardsRow | None = None) -> dict[str, object]:
    """A message as the API answers it: its columns, with the stored answer read as ``answer``
    (and, for an organisation role's answer on a global thread, its guidance and checked route as
    ``routing``), ``after_closed`` as a boolean and the Ticket it points at (``ref``) as
    ``ref_ticket``."""
    entry: dict[str, object] = dict(asdict(row))
    entry.pop("answer_json", None)
    entry.pop("ref_card_id", None)
    entry["answer"] = read_answer(row.answer_json)
    entry["routing"] = read_routing(row.answer_json)
    entry["after_closed"] = bool(row.after_closed)
    entry["ref_ticket"] = ref_ticket(ref)
    return entry


class ParticipantEntry(TypedDict):
    """A participant as a thread's detail answers it: who it is and which role it ran with, by
    name and by digest. The role text itself (``system_prompt``) never leaves the board: it may be
    an agent's private override, and reading a thread needs only ``discussions:read``."""

    id: str
    participant_id: str
    participant_type: str
    display_name: str
    role_template_id: str | None
    role_template_name: str | None
    role_source: str
    system_prompt_sha256: str
    snapshot_at: str


def participant_entry(row: DiscussionParticipantsRow) -> ParticipantEntry:
    """A participant row as the detail answers it: the fields ``DiscussionParticipantOut``
    declares, taken one by one, never the whole row."""
    return {
        "id": row.id,
        "participant_id": row.participant_id,
        "participant_type": row.participant_type,
        "display_name": row.display_name,
        "role_template_id": row.role_template_id,
        "role_template_name": row.role_template_name,
        "role_source": row.role_source,
        "system_prompt_sha256": row.system_prompt_sha256,
        "snapshot_at": row.snapshot_at,
    }


def resolve_ticket(repos: BoardRepositories, reference: str) -> CardsRow:
    """The Ticket a message points at, by its id or its key, on this board; unknown is ``422``."""
    card = repos.cards.get(reference) or repos.cards.by_key(reference)
    if card is None:
        raise ValidationFailure(
            "The message points at a Ticket that is not on this board",
            details={"field": "ticket", "ticket": reference},
        )
    return card


def round_synthesis(newest: DiscussionRoundsRow | None) -> dict[str, object] | None:
    """The decision support of a thread's newest round (the suggested verdict and who stands on
    which side), with the round's id; ``None`` before a round or without a stored synthesis."""
    if newest is None:
        return None
    stored = read_synthesis(newest.synthesis_json)
    return None if stored is None else {**stored, "round_id": newest.id}


def detail(
    repos: BoardRepositories,
    thread: DiscussionThreadsRow,
    messages: Sequence[DiscussionMessagesRow],
) -> DiscussionEntry:
    """What a thread's detail adds to its columns: who takes part, what was said (``messages``,
    the thread's own, oldest first) and where each participant stands, the decision support of
    the newest round, and the runs."""
    participants = repos.participants.for_thread(thread.id)
    synthesis = round_synthesis(repos.rounds.newest_for_thread(thread.id))
    runs: list[RunEntry] = recent_runs(repos, thread.id)
    refs = {
        card_id: repos.cards.get(card_id)
        for card_id in {row.ref_card_id for row in messages if row.ref_card_id is not None}
    }
    return {
        "participants": [participant_entry(row) for row in participants],
        "messages": [
            message_entry(row, refs.get(row.ref_card_id) if row.ref_card_id else None)
            for row in messages
        ],
        "positions": positions(participants, latest_answers(messages, participants)),
        "synthesis": synthesis,
        "votes": repos.votes.with_names(thread.id),
        "runs": runs,
        "active_run": next((run for run in runs if run["status"] in {"running", "paused"}), None),
    }


def unread_for(
    repos: BoardRepositories, reader: ActorContext | None, threads: Sequence[DiscussionThreadsRow]
) -> set[str]:
    """Which of the threads hold something new for the reader, in one read for all of them; a
    caller without a reader reads nothing as new."""
    if reader is None or not threads:
        return set()
    return repos.reads.unread_ids(reader.actor_id, [thread.id for thread in threads])


def opened_by(reader: ActorContext | None, thread: DiscussionThreadsRow) -> bool:
    """Whether the reader opened the thread; a caller without a reader opened none."""
    return reader is not None and reader.actor_id == thread.created_by_actor_id


def parent_title(repos: BoardRepositories, thread: DiscussionThreadsRow) -> str | None:
    """The title of the question a private thread came out of; ``None`` for any other thread. The
    question is open to every reader (``discussion_private_threads.ensure_parent``), so whoever
    reads the private thread may read its title."""
    if thread.parent_discussion_id is None:
        return None
    parent = repos.threads.get(thread.parent_discussion_id)
    return None if parent is None else parent.title


def serialize(
    repos: BoardRepositories,
    thread: DiscussionThreadsRow,
    *,
    with_detail: bool = False,
    reader: ActorContext | None = None,
    unread: bool = False,
    replies: Replies | None = None,
) -> DiscussionEntry:
    """A thread as the API answers it, as it stands now (the caller passes it through
    ``discussion_privacy.effective``); ``unread`` (from ``unread_for``) and ``opened_by_me`` are
    the reader's. ``reply_count`` and ``last_reply_by`` say what anyone but the opener wrote:
    from ``replies`` when a list read them for all its threads at once, from the messages the
    detail loads, else read for this thread."""
    messages = repos.messages.for_thread(thread.id) if with_detail else None
    if messages is not None:
        replies = replies_of(thread.created_by_actor_id, messages)
    elif replies is None:
        replies = repos.messages.replies([thread.id]).get(thread.id, NO_REPLIES)
    entry: DiscussionEntry = dict(asdict(thread))
    # The route is a global thread's and is answered as ``route`` there (``on_global``).
    for column in ("route_json", "route_source", "route_changed_at"):
        entry.pop(column, None)
    members = repos.participants.members(thread.id) if is_private(thread) else []
    entry["created_by_type"] = opener_kind(thread, members)
    entry["state"] = state_of(thread)
    entry["closed_by_silence"] = closed_by_silence(thread)
    entry["members"] = [member_view(row) for row in members]
    entry["parent_title"] = parent_title(repos, thread)
    entry["unread"] = unread
    entry["opened_by_me"] = opened_by(reader, thread)
    entry["participant_count"] = repos.participants.count(thread.id)
    entry["message_count"] = repos.messages.count(thread.id)
    entry["reply_count"] = replies.count
    entry["last_reply_by"] = last_reply_by(replies)
    card = repos.cards.get(thread.card_id) if thread.card_id is not None else None
    loop = repos.loops.get(card.loop_id) if card is not None and card.loop_id else None
    # The ticket is read with its Loop joined, so a card without a Loop reads as no ticket.
    joined = card is not None and loop is not None
    entry["card_title"] = card.title if joined and card else None
    entry["ticket_key"] = card.ticket_key if joined and card else None
    entry["loop_id"] = card.loop_id if joined and card else None
    entry["loop_key"] = loop.key if joined and loop else None
    entry["loop_name"] = loop.name if joined and loop else None
    entry["round_count"] = thread.round_count
    entry["tokens_used"] = thread.tokens_used
    entry["elapsed_ms"] = thread.elapsed_ms
    entry["run_state"] = thread.run_state or "idle"
    entry["decided_by_name"] = decided_by(repos.outcomes.newest(thread.id))
    if messages is not None:
        entry.update(detail(repos, thread, messages))
    return entry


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
        clock: Callable[[], str] = utcnow,
        new_id: Callable[[], str] = _new_id,
        board_work: BoardWorkService | None = None,
    ) -> None:
        self.board_service = board_service
        self.agent = agent_service
        self.store = store
        self.registry = registry
        self._clock = clock
        self._new_id = new_id
        # Which key works with which board: a routed global thread reaches those keys alone
        # (``discussion_route_access``).
        self.board_work = board_work if board_work is not None else BoardWorkService(registry)
        self.runs: RunService | None = None
        self.events: EventService | None = None
        # The installation's overview a route is checked against (``organisation_overview``).
        self.overview: Callable[[], OrganisationOverview] | None = None

    def _record(
        self,
        repos: BoardRepositories,
        discussion_id: str,
        type: str,
        payload: Mapping[str, object],
        actor: ActorContext | None = None,
    ) -> Event | None:
        if self.events is None:
            return None
        return self.events.record(
            repos, discussion_id=discussion_id, type=type, payload=payload, actor=actor
        )

    def _publish(self, board_id: str, *events: Event | None) -> None:
        if self.events is None:
            return
        for event in events:
            if event is not None:
                self.events.publish(board_id, event)

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        action: str,
        thread: DiscussionThreadsRow,
        changes: Mapping[str, object],
        now: str,
    ) -> None:
        repos.activity.add(
            discussion_activity(
                actor,
                action=action,
                card_id=thread.card_id,
                discussion_id=thread.id,
                changes=changes,
                entry_id=self._new_id(),
                timestamp=now,
            )
        )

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
        if not actor.is_user:
            raise Forbidden("Only a human reviewer can decide a discussion")
        target = REVIEW_DECISIONS.get(decision)
        if target is None:
            raise ValidationFailure("Unknown review decision", details={"decision": decision})
        if decision in {"veto", "rework"} and not reason.strip():
            raise ValidationFailure(
                "An explanation is required for this decision", details={"field": "reason"}
            )
        self.board_service.ensure_active(board_id)
        reach = self._write_reach(actor, board_id)
        now = self._clock()
        with self.store.writer(board_id) as repos:
            thread = effective(_thread(repos, discussion_id), now)
            ensure_may_write(repos, actor, thread, reach)
            if thread.status in CLOSED_THREAD_STATUSES:
                raise Conflict("Discussion is already closed", details={"status": thread.status})
            if repos.runs.active(discussion_id) is not None:
                raise Conflict("A run is still active; stop it before reviewing")
            if thread.status not in {"consensus_proposed", "human_review", "discussing"}:
                raise Conflict(
                    "Discussion is not ready for review", details={"status": thread.status}
                )
            repos.threads.decide(discussion_id, target, now=now)
            stated = reason.strip()
            repos.outcomes.add(
                DiscussionOutcomesRow(
                    id=self._new_id(),
                    discussion_id=discussion_id,
                    summary=f"{decision} by {actor.actor_name}" + (f": {stated}" if stated else ""),
                    payload_json=json.dumps(
                        {
                            "decision": decision,
                            "reason": stated,
                            "actor_id": actor.actor_id,
                            "actor_name": actor.actor_name,
                        }
                    ),
                    created_at=now,
                )
            )
            self._log(
                repos,
                actor,
                "discussion.reviewed",
                thread,
                {"discussion_id": discussion_id, "decision": decision},
                now,
            )
            review_event = self._record(
                repos,
                discussion_id,
                HUMAN_REVIEW_COMPLETED,
                {"decision": decision, "reason": stated, "status": target},
                actor,
            )
            status_event = self._record(
                repos, discussion_id, STATUS_CHANGED, {"status": target, "run_state": "idle"}, actor
            )
        self._publish(board_id, review_event, status_event)
        return self.get(board_id, discussion_id, reader=actor)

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
        self._publish(board_id, event)
        return self.get(board_id, discussion_id, reader=actor)

    def reopen(self, actor: ActorContext, board_id: str, discussion_id: str) -> DiscussionEntry:
        """The opener, or a signed-in person, opens a closed thread again
        (``discussion_closing``). A key outside a routed global thread's route is ``403
        routed_elsewhere`` (``discussion_route_access``), and a private thread the actor may not
        read is ``404`` (``discussion_privacy.ensure_may_write``)."""
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        reach = self._write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            ensure_may_write(repos, actor, _thread(repos, discussion_id), reach)
            event = reopen_thread(
                repos,
                actor,
                discussion_id,
                now=self._clock(),
                new_id=self._new_id,
                events=self.events,
            )
        self._publish(board_id, event)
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
        self.board_service.ensure_active(board_id)
        ensure_global(self._is_global(board_id), discussion_id)
        with self.store.reader(board_id) as repos:
            routed = readable(repos, actor, discussion_id)
            ensure_may_route(actor, routed)
            if is_private(routed):
                raise Conflict(
                    "A private thread has no route of its own; route the question it came out of",
                    code=ROUTE_PRIVATE,
                    details={"discussion_id": discussion_id},
                )
            present = [row.participant_id for row in repos.participants.for_thread(discussion_id)]
        overview = self.overview() if self.overview is not None else OrganisationOverview((), (), 0)
        names: RouteNames = {
            "boards": list(payload.boards),
            "repositories": list(payload.repositories),
            "agents": list(payload.agents),
        }
        route = checked_or_refused(names, overview)
        snapshots = joining(reachable_agents(route, overview), present, self.agent.role_snapshot)
        now = self._clock()
        with self.store.writer(board_id) as repos:
            thread = _thread(repos, discussion_id)
            ensure_may_route(actor, thread)
            source = source_of(actor)
            stored = route_json(route)
            repos.threads.set_route(discussion_id, route_json=stored, source=source, now=now)
            taken = {row.participant_id for row in repos.participants.for_thread(discussion_id)}
            for snapshot in snapshots:
                if snapshot["agent_id"] not in taken:
                    repos.participants.add(
                        participant_row(snapshot, discussion_id, row_id=self._new_id(), now=now)
                    )
            view = route_view(
                thread.__replace__(route_json=stored, route_source=source, route_changed_at=now)
            )
            self._log(
                repos,
                actor,
                "discussion.routed",
                thread,
                {
                    "discussion_id": discussion_id,
                    "boards": [point["name"] for point in route["boards"]],
                    "repositories": [point["name"] for point in route["repositories"]],
                    "agents": [point["name"] for point in route["agents"]],
                },
                now,
            )
            event = self._record(
                repos,
                discussion_id,
                STATUS_CHANGED,
                {"status": thread.status, "run_state": thread.run_state or "idle", "route": view},
                actor,
            )
        self._publish(board_id, event)
        return self.get(board_id, discussion_id, reader=actor)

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
            entry["private_threads"] = self._private_views(repos, thread, now, reader)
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
            return self._private_views(repos, parent, now, reader)

    @staticmethod
    def _private_views(
        repos: BoardRepositories, parent: DiscussionThreadsRow, now: str, reader: ActorContext
    ) -> list[PrivateThreadView]:
        if is_private(parent) or parent.card_id is not None:
            return []
        children = repos.threads.children(parent.id, reader=thread_reader(reader))
        replies = repos.messages.replies([child.id for child in children]) if children else {}
        return [
            private_thread_view(
                repos,
                effective(child, now),
                reply_count=replies.get(child.id, NO_REPLIES).count,
            )
            for child in children
        ]

    def _is_global(self, board_id: str) -> bool:
        """Whether the board is the global one, the home of threads that belong to no project."""
        return board_id == global_board_id(self.registry)

    def _reach(self, actor: ActorContext) -> BoardReach:
        """The boards as a route reads them for the actor: what it worked with only when a route
        narrows it (``discussion_route_access.narrowed``)."""
        return self.board_work.reach(actor.actor_id if narrowed(actor) else None)

    def _write_reach(self, actor: ActorContext, board_id: str) -> BoardReach | None:
        """The reach a write by the actor on the board is checked against: ``None`` when no route
        can narrow it, for a person or on a board that is not the global one."""
        if not narrowed(actor):
            return None
        reach = self._reach(actor)
        return reach if reach.global_id == board_id else None

    def ensure_may_write(self, actor: ActorContext, board_id: str, discussion_id: str) -> None:
        """Whether the actor may write in the thread (``discussion_privacy.ensure_may_write``): a
        private thread the actor may not read is ``404``, as a thread that does not exist, and a
        key outside a routed global thread's route is ``403 routed_elsewhere``, naming the routed
        boards (``discussion_route_access``). A round, and pausing, resuming or stopping one
        (``RunService``), asks this first."""
        reach = self._write_reach(actor, board_id)
        with self.store.reader(board_id) as repos:
            ensure_may_write(repos, actor, _thread(repos, discussion_id), reach)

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
        return self._mark(actor, board_id, discussion_id)

    def handed_over(self, actor: ActorContext, board_id: str, discussion_id: str) -> None:
        """The actor was just handed the thread in an answer (a worker tool that answers the
        whole thread), so what it holds now is read for them. The marker is kept only for an
        actor who may read discussions, and its absence is never a refusal: the answer the
        actor asked for has already been given."""
        if actor.has_scope("discussions:read"):
            self._mark(actor, board_id, discussion_id)

    def _mark(self, actor: ActorContext, board_id: str, discussion_id: str) -> ReadMarker:
        self.board_service.require_row(board_id)
        now = self._clock()
        with self.store.writer(board_id) as repos:
            readable(repos, actor, discussion_id)
            repos.reads.mark(discussion_id, actor.actor_id, now=now)
        return {"discussion_id": discussion_id, "actor_id": actor.actor_id, "last_read_at": now}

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

    def _installation_names(self) -> list[str]:
        """Board, repository and agent names that ``for_you`` text may use without tripping
        the code-symbol check."""
        with self.registry.reader() as registry:
            return [
                *(row.name for row in registry.boards.all() if row.is_global == 0),
                *(row.name for row in registry.code_repositories.all()),
                *(row.name for row in registry.agents.listing(contains=None, enabled=None)),
            ]

    @staticmethod
    def _human_text(
        actor: ActorContext, text: str | None, *, known: Sequence[str]
    ) -> str | None:
        """Validate ``for_you`` text for AI keys; accept optional text for signed-in people."""
        if actor.credential_id is not None:
            return require_for_you(text, field="for_you", known=known)
        if text is None:
            return None
        return text.strip() or None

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
        background (``_start_roles``); its answer says where the roles stand (``roles``). A
        caller that names its own agents and starts its own round (``ask_agents``) passes
        ``start_roles=False``, so the thread keeps the agents it named and no second round is
        started beside its own."""
        actor.require("discussions:write")
        board = self.board_service.ensure_active(board_id)
        board_name = board.name if isinstance(board, BoardsRow) else ""
        install_names = self._installation_names() if actor.credential_id is not None else []
        on_global = self._is_global(board_id)
        participant_ids = list(payload.participant_ids)
        if on_global and start_roles:
            with self.registry.reader() as registry:
                roles = organisation_agent_ids(registry)
            participant_ids = list(dict.fromkeys([*participant_ids, *roles]))
        now = self._clock()
        discussion_id = self._new_id()
        with self.store.writer(board_id) as repos:
            title = self._title(repos, payload)
            ref = resolve_ticket(repos, ticket) if ticket else None
            human_goal = self._human_text(
                actor,
                payload.human_goal,
                known=[board_name, *install_names, title, ref.title if ref is not None else ""],
            )
            snapshots = self._snapshots(participant_ids)
            thread = DiscussionThreadsRow(
                id=discussion_id,
                card_id=payload.card_id,
                title=title,
                goal=payload.goal,
                mode=payload.mode,
                status="open",
                created_by_actor_id=actor.actor_id,
                created_by_type=actor.actor_type,
                created_by_name=actor.actor_name,
                max_rounds=payload.max_rounds,
                origin_comment_id=None,
                escalation_depth=0,
                created_at=now,
                updated_at=now,
                last_activity_at=now,
                round_count=0,
                run_state="idle",
                tokens_used=0,
                elapsed_ms=0,
                closed_at=None,
                closed_by_actor_id=None,
                route_json="{}",
                route_source=None,
                route_changed_at=None,
                visibility=OPEN,
                parent_discussion_id=None,
                closed_by_type=None,
                deleted_at=None,
                human_goal=human_goal,
            )
            repos.threads.add(thread)
            # The board's reference material as it stands now holds for the whole thread.
            capture_for_thread(repos, discussion_id, now)
            for snapshot in snapshots:
                repos.participants.add(
                    DiscussionParticipantsRow(
                        id=self._new_id(),
                        discussion_id=discussion_id,
                        participant_id=snapshot["agent_id"],
                        participant_type="agent",
                        display_name=snapshot["agent_name"],
                        role_template_id=snapshot["role_template_id"],
                        role_template_name=snapshot["role_template_name"],
                        role_template_updated_at=snapshot["role_template_updated_at"],
                        role_source=snapshot["role_source"],
                        system_prompt=snapshot["system_prompt"],
                        system_prompt_sha256=snapshot["system_prompt_sha256"],
                        snapshot_at=now,
                        joined_at=now,
                    )
                )
            repos.messages.add(
                DiscussionMessagesRow(
                    id=self._new_id(),
                    discussion_id=discussion_id,
                    parent_message_id=None,
                    author_actor_id=actor.actor_id,
                    author_type=actor.actor_type,
                    author_name=actor.actor_name,
                    author_role=None,
                    content=payload.goal,
                    status="posted",
                    model=None,
                    created_at=now,
                    deleted_at=None,
                    round_number=0,
                    content_sha256=None,
                    answer_json="{}",
                    after_closed=0,
                    ref_card_id=ref.id if ref is not None else None,
                    human_content=human_goal,
                    edited_at=None,
                )
            )
            self._log(
                repos,
                actor,
                "discussion.created",
                thread,
                {"discussion_id": discussion_id, "title": title},
                now,
            )
        refused: RolesView | None = None
        if on_global and start_roles:
            refused = self._start_roles(actor, board_id, discussion_id, roles=len(snapshots))
        entry = self.get(board_id, discussion_id, reader=actor)
        if refused is not None:
            entry["roles"] = refused
        return entry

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
        board = self.board_service.ensure_active(board_id)
        title = checked_title(payload.title, on_ticket=False)
        board_name = board.name if isinstance(board, BoardsRow) else ""
        install_names = self._installation_names() if actor.credential_id is not None else []
        human_goal = self._human_text(
            actor, payload.human_goal, known=[board_name, *install_names, title]
        )
        reach = self._write_reach(actor, board_id) if parent_id is not None else None
        requested = requested_members(actor, payload.participants)
        with self.registry.reader() as registry:
            found = [resolve_member(registry, kind, member_id) for kind, member_id in requested[1:]]
        opener = Member(kind=requested[0][0], participant_id=actor.actor_id, name=actor.actor_name)
        members = with_roles([opener, *found], self.agent.role_snapshot)
        now = self._clock()
        discussion_id = self._new_id()
        with self.store.writer(board_id) as repos:
            resolved_parent_id: str | None = None
            if parent_id is not None:
                parent = readable(repos, actor, parent_id)
                ensure_parent(parent)
                ensure_may_open(
                    actor,
                    parent,
                    wrote_in_parent=any(
                        message.author_actor_id == actor.actor_id
                        for message in repos.messages.for_thread(parent.id)
                    ),
                    agent_in_parent=any(
                        row.participant_id == actor.actor_id
                        for row in repos.participants.for_thread(parent.id)
                    ),
                    reach=reach,
                )
                resolved_parent_id = parent.id
            thread = DiscussionThreadsRow(
                id=discussion_id,
                card_id=None,
                title=title,
                goal=payload.question,
                mode="manual",
                status="open",
                created_by_actor_id=actor.actor_id,
                created_by_type=actor.actor_type,
                created_by_name=actor.actor_name,
                max_rounds=PRIVATE_MAX_ROUNDS,
                origin_comment_id=None,
                escalation_depth=0,
                created_at=now,
                updated_at=now,
                last_activity_at=now,
                round_count=0,
                run_state="idle",
                tokens_used=0,
                elapsed_ms=0,
                closed_at=None,
                closed_by_actor_id=None,
                route_json="{}",
                route_source=None,
                route_changed_at=None,
                visibility=PRIVATE,
                parent_discussion_id=resolved_parent_id,
                closed_by_type=None,
                deleted_at=None,
                human_goal=human_goal,
            )
            repos.threads.add(thread)
            # The board's reference material as it stands now holds for the whole thread.
            capture_for_thread(repos, discussion_id, now)
            for member in members:
                repos.participants.add(
                    member_row(member, discussion_id, row_id=self._new_id(), now=now)
                )
            repos.messages.add(
                DiscussionMessagesRow(
                    id=self._new_id(),
                    discussion_id=discussion_id,
                    parent_message_id=None,
                    author_actor_id=actor.actor_id,
                    author_type=actor.actor_type,
                    author_name=actor.actor_name,
                    author_role=None,
                    content=payload.question,
                    status="posted",
                    model=None,
                    created_at=now,
                    deleted_at=None,
                    round_number=0,
                    content_sha256=None,
                    answer_json="{}",
                    after_closed=0,
                    ref_card_id=None,
                    human_content=human_goal,
                    edited_at=None,
                )
            )
            self._log(
                repos,
                actor,
                "discussion.created",
                thread,
                {
                    "discussion_id": discussion_id,
                    "title": title,
                    "visibility": PRIVATE,
                    "parent_discussion_id": resolved_parent_id,
                },
                now,
            )
        return self.get(board_id, discussion_id, reader=actor)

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

    def _start_roles(
        self, actor: ActorContext, board_id: str, discussion_id: str, *, roles: int
    ) -> RolesView | None:
        """Start the round of a new thread on the global board in the background, with the
        organisation roles that take part. The run keeps the round's budgets and refuses a second
        active run (``RunService.start``). Without a role there is nothing to start, which is not
        an error: the thread stays open for everyone. The thread is already open, so a start that
        is refused never fails the question: it is logged, and the answer says the roles did not
        start and why. None when the round started or there was nothing to start."""
        where = {"board_id": board_id, "discussion_id": discussion_id}
        if not roles:
            logger.info("global_thread_without_roles", extra=where)
            return None
        if self.runs is None:
            return None
        try:
            self.runs.start(
                actor, board_id, discussion_id, rounds=1, autonomous=False, background=True
            )
        except Exception as error:  # noqa: BLE001 - the question is open whatever the round does
            reason = error.code if isinstance(error, ApiError) else type(error).__name__
            logger.warning(
                "global_thread_roles_not_started",
                extra={**where, "error": type(error).__name__},
            )
            return not_started(reason)
        logger.info("global_thread_roles_started", extra={**where, "roles": roles})
        return None

    @staticmethod
    def _title(repos: BoardRepositories, payload: DiscussionCreate) -> str:
        """The thread's title. On a Ticket: the one given, held to the length of a title, or one
        named after the Ticket (``discussion_titles.ticket_title``), which must exist and whose
        Loop must take writes. On the board: the one given, which the schema requires and which
        is a short title for people (``422 title_invalid``)."""
        if payload.card_id is None:
            if payload.title is None or not payload.title.strip():
                raise ValidationFailure(
                    "A discussion on the board needs a title", details={"field": "title"}
                )
            return checked_title(payload.title, on_ticket=False)
        card = repos.cards.get(payload.card_id)
        if card is None or card.archived_at is not None:
            raise ValidationFailure(
                "Discussion must reference an existing ticket",
                details={"card_id": payload.card_id},
            )
        ensure_ticket_writable(repos, payload.card_id)
        if payload.title is None or not payload.title.strip():
            return ticket_title(card.title)
        return checked_title(payload.title, on_ticket=True)

    def _snapshots(self, participant_ids: list[str]) -> list[RoleSnapshot]:
        """Each participant's role as it is now; only an enabled agent may take part."""
        snapshots: list[RoleSnapshot] = []
        for participant_id in participant_ids:
            with self.registry.reader() as registry:
                agent = registry.agents.get(participant_id)
            if agent is None or not agent.enabled:
                raise ValidationFailure(
                    "Participant must be an enabled agent",
                    details={"participant_id": participant_id},
                )
            snapshot = self.agent.role_snapshot(agent.id)
            snapshots.append({**snapshot, "agent_id": agent.id, "agent_name": agent.name})
        return snapshots

    def edit(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        payload: DiscussionUpdate,
    ) -> DiscussionEntry:
        """Edit a discussion thread's title and/or opening question."""
        actor.require("discussions:write")
        if (
            payload.title is None
            and payload.goal is None
            and "human_goal" not in payload.model_fields_set
        ):
            raise ValidationFailure(
                "Provide at least one field to edit (title or goal)",
                details={"fields": ["title", "goal"]},
            )
        board = self.board_service.ensure_active(board_id)
        board_name = board.name if isinstance(board, BoardsRow) else ""
        install_names = self._installation_names() if actor.credential_id is not None else []
        reach = self._write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            thread = _thread(repos, discussion_id)
            ensure_may_write(repos, actor, thread, reach)
            known = [board_name, *install_names, payload.title or thread.title]
            human_set = "human_goal" in payload.model_fields_set
            if actor.credential_id is not None:
                if payload.goal is not None or human_set:
                    human_goal: str | None = require_for_you(
                        payload.human_goal, field="for_you", known=known
                    )
                    keep_human_goal = False
                else:
                    human_goal = None
                    keep_human_goal = True
            elif human_set:
                human_goal = (
                    (payload.human_goal.strip() or None)
                    if payload.human_goal is not None
                    else None
                )
                keep_human_goal = False
            elif payload.goal is not None:
                human_goal = None
                keep_human_goal = False
            else:
                human_goal = None
                keep_human_goal = True
            recorded = update_thread(
                repos,
                actor,
                discussion_id,
                title=payload.title,
                goal=payload.goal,
                human_goal=human_goal,
                keep_human_goal=keep_human_goal,
                now=self._clock(),
                new_id=self._new_id,
                events=self.events,
            )
        self._publish(board_id, *recorded)
        return self.get(board_id, discussion_id, reader=actor)

    def delete(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
    ) -> dict[str, object]:
        """Soft-delete a discussion thread (and its live private follow-up threads)."""
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        reach = self._write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            ensure_may_write(repos, actor, _thread(repos, discussion_id), reach)
            recorded = soft_delete_thread(
                repos,
                actor,
                discussion_id,
                now=self._clock(),
                new_id=self._new_id,
                events=self.events,
            )
        for event in recorded:
            self._publish(board_id, event)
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
        board = self.board_service.ensure_active(board_id)
        board_name = board.name if isinstance(board, BoardsRow) else ""
        install_names = self._installation_names() if actor.credential_id is not None else []
        reach = self._write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            thread = _thread(repos, discussion_id)
            ensure_may_write(repos, actor, thread, reach)
            human_content = self._human_text(
                actor,
                payload.human_content,
                known=[board_name, *install_names, thread.title],
            )
            recorded = update_message(
                repos,
                actor,
                discussion_id,
                message_id,
                content=payload.content,
                human_content=human_content,
                keep_human_content=False,
                now=self._clock(),
                new_id=self._new_id,
                events=self.events,
            )
        self._publish(board_id, *recorded)
        return self.get(board_id, discussion_id, reader=actor)

    def delete_message(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        message_id: str,
    ) -> DiscussionEntry:
        """Soft-delete one live message in a discussion thread."""
        actor.require("discussions:write")
        self.board_service.ensure_active(board_id)
        reach = self._write_reach(actor, board_id)
        with self.store.writer(board_id) as repos:
            ensure_may_write(repos, actor, _thread(repos, discussion_id), reach)
            recorded = soft_delete_message(
                repos,
                actor,
                discussion_id,
                message_id,
                now=self._clock(),
                new_id=self._new_id,
                events=self.events,
            )
        self._publish(board_id, *recorded)
        return self.get(board_id, discussion_id, reader=actor)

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
        board = self.board_service.ensure_active(board_id)
        board_name = board.name if isinstance(board, BoardsRow) else ""
        install_names = self._installation_names() if actor.credential_id is not None else []
        reach = self._write_reach(actor, board_id)
        now = self._clock()
        with self.store.writer(board_id) as repos:
            thread = _thread(repos, discussion_id)
            ensure_may_write(repos, actor, thread, reach)
            # A private thread whose silence ran out is closed from then on: the close is written
            # now, before the message, so the message is a comment after it and the thread stays
            # closed although the message makes it active again.
            silenced = silent_close(thread, now)
            if silenced is not None:
                repos.threads.close_silently(discussion_id, closed_at=silenced)
                thread = effective(thread, now)
            if payload.parent_message_id and not repos.messages.belongs(
                payload.parent_message_id, discussion_id
            ):
                raise ValidationFailure("Parent message does not belong to this discussion")
            ref = resolve_ticket(repos, payload.ticket) if payload.ticket else None
            human_content = self._human_text(
                actor,
                payload.human_content,
                known=[
                    board_name,
                    *install_names,
                    thread.title,
                    ref.title if ref is not None else "",
                ],
            )
            closed = thread.status == CLOSED
            message_id = self._new_id()
            repos.messages.add(
                DiscussionMessagesRow(
                    id=message_id,
                    discussion_id=discussion_id,
                    parent_message_id=payload.parent_message_id,
                    author_actor_id=actor.actor_id,
                    author_type=actor.actor_type,
                    author_name=actor.actor_name,
                    author_role=None,
                    content=payload.content,
                    status="posted",
                    model=None,
                    created_at=now,
                    deleted_at=None,
                    round_number=0,
                    content_sha256=None,
                    answer_json="{}",
                    after_closed=int(closed),
                    ref_card_id=ref.id if ref is not None else None,
                    human_content=human_content,
                    edited_at=None,
                )
            )
            # A closed thread keeps its status: only an open one becomes ``discussing``.
            repos.threads.note_message(discussion_id, now=now)
            self._log(
                repos,
                actor,
                "discussion.message_posted",
                thread,
                {"discussion_id": discussion_id, "message_id": message_id},
                now,
            )
            participants: list[Mapping[str, object]] = [
                {"participant_id": row.participant_id, "display_name": row.display_name}
                for row in repos.participants.for_thread(discussion_id)
            ]
            message_event = self._record(
                repos,
                discussion_id,
                MESSAGE_CREATED,
                {
                    "message_id": message_id,
                    "parent_message_id": payload.parent_message_id,
                    "author_actor_id": actor.actor_id,
                    "author_type": actor.actor_type,
                    "author_name": actor.actor_name,
                    "content": payload.content,
                    "human_content": human_content,
                    "after_closed": closed,
                    "ref_ticket": ref_ticket(ref),
                },
                actor,
            )
        self._publish(board_id, message_event)
        auto_run = (
            "thread_closed"
            if closed
            else self._auto_run(
                actor, board_id, discussion_id, thread.mode, payload.content, participants
            )
        )
        detail = self.get(board_id, discussion_id, reader=actor)
        detail["auto_run"] = auto_run
        return detail

    def _auto_run(
        self,
        actor: ActorContext,
        board_id: str,
        discussion_id: str,
        mode: str,
        content: str,
        participants: Sequence[Mapping[str, object]],
    ) -> str | None:
        """Answer a human message automatically when the thread asks for it.

        In roundtable/autonomous threads every human message starts one background round. In a
        manual thread the message must opt in with `@agents` or a participant's name. One round is
        the least surprising spend; a thread that is closed or already running keeps the message,
        and the post itself never fails because no run could be started. Returns what happened so
        the client can explain a skipped answer.
        """
        if self.runs is None or not actor.is_user:
            return None
        if mode not in AUTO_RUN_MODES and not requests_agent_reply(content, participants):
            return None
        try:
            self.runs.start(
                actor, board_id, discussion_id, rounds=1, autonomous=False, background=True
            )
        except Conflict as exc:
            details: Mapping[str, object] = exc.details or {}
            return "already_running" if details.get("run_id") else "thread_closed"
        except ValidationFailure:
            return "no_participants"
        return "started"
