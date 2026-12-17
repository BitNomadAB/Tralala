"""Changing a thread: a person's review, its route and its title and question.

``DiscussionService.review``, ``set_route`` and ``edit`` (``discussions``) check the actor's scope
and hand the rest to the functions of the same name here, which read the service's parts through
``DiscussionHost``. Who may write in a thread is ``discussion_privacy.ensure_may_write``'s and who
may route one ``discussion_routes.ensure_may_route``'s, both checked inside the transaction that
writes.
"""

from __future__ import annotations

import json

from ..core.context import ActorContext
from ..core.dates import iso_utc
from ..core.errors import Conflict, Forbidden, ValidationFailure
from ..db.generated.board import DiscussionOutcomesRow
from ..db.generated.registry import BoardsRow
from ..schemas.discussions import DiscussionRouteSet, DiscussionUpdate
from .conversation_plain import require_for_you
from .discussion_editing import edit_thread as update_thread
from .discussion_parts import (
    DiscussionHost,
    installation_names,
    is_global,
    log,
    publish,
    record,
    stored_thread,
)
from .discussion_privacy import effective, ensure_may_write, is_private, readable
from .discussion_routes import (
    RouteNames,
    checked_or_refused,
    ensure_global,
    ensure_may_route,
    joining,
    reachable_agents,
    route_json,
    route_view,
    source_of,
)
from .discussion_rows import agent_participant_row
from .discussion_views import DiscussionEntry
from .events import HUMAN_REVIEW_COMPLETED, STATUS_CHANGED
from .runs_start import CLOSED_THREAD_STATUSES

REVIEW_DECISIONS = {"approve": "approved", "veto": "vetoed", "rework": "rework_requested"}

ROUTE_PRIVATE = "route_private"
"""The refusal of a route on a private thread: the route belongs to its question."""


def review(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    discussion_id: str,
    *,
    decision: str,
    reason: str,
) -> DiscussionEntry:
    """``DiscussionService.review`` once the actor's scope is checked: only a signed-in person
    decides, and a veto or a call for rework says why."""
    if not actor.is_user:
        raise Forbidden("Only a human reviewer can decide a discussion")
    target = REVIEW_DECISIONS.get(decision)
    if target is None:
        raise ValidationFailure("Unknown review decision", details={"decision": decision})
    if decision in {"veto", "rework"} and not reason.strip():
        raise ValidationFailure(
            "An explanation is required for this decision", details={"field": "reason"}
        )
    host.board_service.ensure_active(board_id)
    reach = host.write_reach(actor, board_id)
    now = iso_utc(host.clock())
    with host.store.writer(board_id) as repos:
        thread = effective(stored_thread(repos, discussion_id), now)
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
                id=host.new_id(),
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
        log(
            host,
            repos,
            actor,
            "discussion.reviewed",
            thread,
            {"discussion_id": discussion_id, "decision": decision},
            now,
        )
        review_event = record(
            host,
            repos,
            discussion_id,
            HUMAN_REVIEW_COMPLETED,
            {"decision": decision, "reason": stated, "status": target},
            actor,
        )
        status_event = record(
            host,
            repos,
            discussion_id,
            STATUS_CHANGED,
            {"status": target, "run_state": "idle"},
            actor,
        )
    publish(host, board_id, review_event, status_event)
    return host.get(board_id, discussion_id, reader=actor)


def set_route(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    discussion_id: str,
    payload: DiscussionRouteSet,
) -> DiscussionEntry:
    """``DiscussionService.set_route`` once the actor's scope is checked."""
    host.board_service.ensure_active(board_id)
    ensure_global(is_global(host, board_id), discussion_id)
    with host.store.reader(board_id) as repos:
        routed = readable(repos, actor, discussion_id)
        ensure_may_route(actor, routed)
        if is_private(routed):
            raise Conflict(
                "A private thread has no route of its own; route the question it came out of",
                code=ROUTE_PRIVATE,
                details={"discussion_id": discussion_id},
            )
        present = [row.participant_id for row in repos.participants.for_thread(discussion_id)]
    overview = host.overview()
    names: RouteNames = {
        "boards": list(payload.boards),
        "repositories": list(payload.repositories),
        "agents": list(payload.agents),
    }
    route = checked_or_refused(names, overview)
    snapshots = joining(reachable_agents(route, overview), present, host.agent.role_snapshot)
    now = iso_utc(host.clock())
    with host.store.writer(board_id) as repos:
        thread = stored_thread(repos, discussion_id)
        ensure_may_route(actor, thread)
        source = source_of(actor)
        stored = route_json(route)
        repos.threads.set_route(discussion_id, route_json=stored, source=source, now=now)
        taken = {row.participant_id for row in repos.participants.for_thread(discussion_id)}
        for snapshot in snapshots:
            if snapshot["agent_id"] not in taken:
                repos.participants.add(
                    agent_participant_row(snapshot, discussion_id, row_id=host.new_id(), now=now)
                )
        view = route_view(
            thread.__replace__(route_json=stored, route_source=source, route_changed_at=now)
        )
        log(
            host,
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
        event = record(
            host,
            repos,
            discussion_id,
            STATUS_CHANGED,
            {"status": thread.status, "run_state": thread.run_state or "idle", "route": view},
            actor,
        )
    publish(host, board_id, event)
    return host.get(board_id, discussion_id, reader=actor)


def edit(
    host: DiscussionHost,
    actor: ActorContext,
    board_id: str,
    discussion_id: str,
    payload: DiscussionUpdate,
) -> DiscussionEntry:
    """``DiscussionService.edit`` once the actor's scope is checked."""
    if (
        payload.title is None
        and payload.goal is None
        and "human_goal" not in payload.model_fields_set
    ):
        raise ValidationFailure(
            "Provide at least one field to edit (title or goal)",
            details={"fields": ["title", "goal"]},
        )
    board = host.board_service.ensure_active(board_id)
    board_name = board.name if isinstance(board, BoardsRow) else ""
    install_names = installation_names(host) if actor.credential_id is not None else []
    reach = host.write_reach(actor, board_id)
    with host.store.writer(board_id) as repos:
        thread = stored_thread(repos, discussion_id)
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
            now=iso_utc(host.clock()),
            new_id=host.new_id,
            events=host.events,
        )
    publish(host, board_id, *recorded)
    return host.get(board_id, discussion_id, reader=actor)
