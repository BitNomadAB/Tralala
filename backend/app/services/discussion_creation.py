"""Opening a thread: on a Ticket, on the board, on the global board, or a private one.

``DiscussionService.create`` and ``create_private`` (``discussions``) check the actor's scope and
hand the rest to ``create_thread`` and ``create_private_thread``, which read the service's parts
through ``DiscussionHost``. Both write the thread row and its question through the one pair of
builders in ``discussion_rows``.
"""

from __future__ import annotations

import logging

from ..core.context import ActorContext
from ..core.errors import ApiError, ValidationFailure
from ..db.generated.board import DiscussionParticipantsRow
from ..db.generated.registry import BoardsRow
from ..repositories.board import BoardRepositories
from ..schemas.discussions import DiscussionCreate, PrivateDiscussionCreate
from .agents import RoleSnapshot
from .board_reference import capture_for_thread
from .discussion_parts import (
    DiscussionHost,
    human_text,
    installation_names,
    is_global,
    log,
    resolve_ticket,
)
from .discussion_privacy import OPEN, PRIVATE, readable
from .discussion_private_threads import (
    PRIVATE_MAX_ROUNDS,
    Member,
    ensure_may_open,
    ensure_parent,
    member_row,
    requested_members,
    resolve_member,
    with_roles,
)
from .discussion_rows import new_thread_row, opening_message_row
from .discussion_titles import checked_title, ticket_title
from .discussion_views import DiscussionEntry
from .global_roles import RolesView, not_started, organisation_agent_ids
from .loops import ensure_ticket_writable

logger = logging.getLogger("tralala.discussions")


def create_thread(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    payload: DiscussionCreate,
    *,
    ticket: str | None,
    start_roles: bool,
) -> DiscussionEntry:
    """``DiscussionService.create`` once the actor's scope is checked."""
    board = host.board_service.ensure_active(board_id)
    board_name = board.name if isinstance(board, BoardsRow) else ""
    install_names = installation_names(host) if actor.credential_id is not None else []
    on_global = is_global(host, board_id)
    participant_ids = list(payload.participant_ids)
    if on_global and start_roles:
        with host.registry.reader() as registry:
            roles = organisation_agent_ids(registry)
        participant_ids = list(dict.fromkeys([*participant_ids, *roles]))
    now = host.clock()
    discussion_id = host.new_id()
    with host.store.writer(board_id) as repos:
        title = _title(repos, payload)
        ref = resolve_ticket(repos, ticket) if ticket else None
        human_goal = human_text(
            actor,
            payload.human_goal,
            known=[board_name, *install_names, title, ref.title if ref is not None else ""],
        )
        snapshots = _snapshots(host, participant_ids)
        thread = new_thread_row(
            actor,
            discussion_id=discussion_id,
            card_id=payload.card_id,
            title=title,
            goal=payload.goal,
            mode=payload.mode,
            max_rounds=payload.max_rounds,
            visibility=OPEN,
            parent_discussion_id=None,
            human_goal=human_goal,
            now=now,
        )
        repos.threads.add(thread)
        # The board's reference material as it stands now holds for the whole thread.
        capture_for_thread(repos, discussion_id, now)
        for snapshot in snapshots:
            repos.participants.add(
                DiscussionParticipantsRow(
                    id=host.new_id(),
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
            opening_message_row(
                actor,
                message_id=host.new_id(),
                discussion_id=discussion_id,
                content=payload.goal,
                ref_card_id=ref.id if ref is not None else None,
                human_content=human_goal,
                now=now,
            )
        )
        log(
            host,
            repos,
            actor,
            "discussion.created",
            thread,
            {"discussion_id": discussion_id, "title": title},
            now,
        )
    refused: RolesView | None = None
    if on_global and start_roles:
        refused = _start_roles(host, actor, board_id, discussion_id, roles=len(snapshots))
    entry = host.get(board_id, discussion_id, reader=actor)
    if refused is not None:
        entry["roles"] = refused
    return entry


def create_private_thread(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    parent_id: str | None,
    payload: PrivateDiscussionCreate,
) -> DiscussionEntry:
    """``DiscussionService.create_private`` once the actor's scope is checked."""
    board = host.board_service.ensure_active(board_id)
    title = checked_title(payload.title, on_ticket=False)
    board_name = board.name if isinstance(board, BoardsRow) else ""
    install_names = installation_names(host) if actor.credential_id is not None else []
    human_goal = human_text(actor, payload.human_goal, known=[board_name, *install_names, title])
    reach = host.write_reach(actor, board_id) if parent_id is not None else None
    requested = requested_members(actor, payload.participants)
    with host.registry.reader() as registry:
        found = [resolve_member(registry, kind, member_id) for kind, member_id in requested[1:]]
    opener = Member(kind=requested[0][0], participant_id=actor.actor_id, name=actor.actor_name)
    members = with_roles([opener, *found], host.agent.role_snapshot)
    now = host.clock()
    discussion_id = host.new_id()
    with host.store.writer(board_id) as repos:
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
        thread = new_thread_row(
            actor,
            discussion_id=discussion_id,
            card_id=None,
            title=title,
            goal=payload.question,
            mode="manual",
            max_rounds=PRIVATE_MAX_ROUNDS,
            visibility=PRIVATE,
            parent_discussion_id=resolved_parent_id,
            human_goal=human_goal,
            now=now,
        )
        repos.threads.add(thread)
        # The board's reference material as it stands now holds for the whole thread.
        capture_for_thread(repos, discussion_id, now)
        for member in members:
            repos.participants.add(member_row(member, discussion_id, row_id=host.new_id(), now=now))
        repos.messages.add(
            opening_message_row(
                actor,
                message_id=host.new_id(),
                discussion_id=discussion_id,
                content=payload.question,
                ref_card_id=None,
                human_content=human_goal,
                now=now,
            )
        )
        log(
            host,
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
    return host.get(board_id, discussion_id, reader=actor)


def _start_roles(
    host: DiscussionHost, actor: ActorContext, board_id: str, discussion_id: str, *, roles: int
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
    try:
        host.runs.start(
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


def _snapshots(host: DiscussionHost, participant_ids: list[str]) -> list[RoleSnapshot]:
    """Each participant's role as it is now; only an enabled agent may take part."""
    snapshots: list[RoleSnapshot] = []
    for participant_id in participant_ids:
        with host.registry.reader() as registry:
            agent = registry.agents.get(participant_id)
        if agent is None or not agent.enabled:
            raise ValidationFailure(
                "Participant must be an enabled agent",
                details={"participant_id": participant_id},
            )
        snapshot = host.agent.role_snapshot(agent.id)
        snapshots.append({**snapshot, "agent_id": agent.id, "agent_name": agent.name})
    return snapshots
