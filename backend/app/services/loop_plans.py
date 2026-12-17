"""Structured RoadMaps: validation, identity reservation, publication and readiness.

The structured plan revision is authoritative. ``loop_phases``, ``loop_plan_items`` and
``loop_dependencies`` are validated projections that carry stable identities; live cards are the
execution projection of the active plan.

``LoopPlanService`` works inside its caller's reader or writer: every method takes the board
repositories of that unit of work, so a plan is registered, published and read in the caller's
transaction. It is the ``PlanViews`` the Loop, Ticket and search services read, and it takes the
clock and the id source as arguments, so every rule here runs in a unit test without a database.

The canonical plan lives in ``loop_plans_canonical``, validation in ``loop_plans_validation``,
a plan item in ``loop_plans_items``, publishing onto the Kanban in ``loop_plans_publication`` and
readiness in ``loop_plans_readiness``; this module keeps ``LoopPlanService`` and re-exports their
names, so every caller imports them from here.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping

from ..core.context import ActorContext
from ..core.dates import Clock, iso_utc, utc_moment
from ..core.errors import Conflict, NotFound
from ..core.identifiers import new_uuid
from ..db.generated.board import (
    LoopDependenciesRow,
    LoopPhasesRow,
    LoopPlansRow,
    LoopsRow,
)
from ..repositories.board import BoardRepositories
from ..schemas.loop_documents import PlanPayload
from .activity import activity_entry
from .cards_writes import known_label_ids
from .decision_requests import with_asked_through
from .loop_plans_canonical import (
    CanonicalPhase,
    CanonicalPlan,
    CanonicalTicket,
    PlanDraft,
    Publication,
    PublishedTicket,
    Withdrawal,
    canonical_payload,
    canonical_phase,
    canonical_ticket,
    plan_hash,
)
from .loop_plans_items import project_item
from .loop_plans_publication import (
    STORED_PLAN,
    CardPlacement,
    planned_card,
    replace_earlier_cards,
    untouched,
)
from .loop_plans_readiness import (
    Dependencies,
    Prerequisites,
    active_phase_views,
    confirmations_behind,
    dependencies,
    downstream_phase_numbers,
    items_by_phase,
    loop_phase_views,
    phase_views,
    plan_readiness,
)
from .loop_plans_validation import validate_plan
from .plan_views import PlanView, PlanViews, Readiness


class LoopPlanService(PlanViews):
    """Registers, publishes and reads a Loop's plans; subclasses ``PlanViews`` so pyright checks
    the two views against the Protocol the other services take (PEP 544)."""

    def __init__(
        self,
        *,
        clock: Clock = utc_moment,
        new_id: Callable[[], str] = new_uuid,
    ) -> None:
        self._clock = clock
        self._new_id = new_id

    def _now(self) -> str:
        return iso_utc(self._clock())

    def register_draft(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        payload: PlanPayload,
        actor: ActorContext,
        *,
        drop_unknown_labels: bool = False,
    ) -> PlanDraft:
        """Validate a candidate, reserve identities and store it as an unapproved plan revision.

        A planned Ticket's labels are names the board has: an unknown one is refused with the
        names there are, or, for a generated RoadMap (``drop_unknown_labels``) whose model was
        given the names and checked against them, left out at publication.

        Its two RoadMap revisions are written afterwards in the same transaction, so they are
        empty until ``attach_revisions`` links them."""
        validate_plan(payload)
        for phase in payload.phases:
            for ticket in phase.tickets:
                known_label_ids(repos, ticket.labels, drop_unknown=drop_unknown_labels)
        revision = repos.plans.next_revision(loop.id)
        plan_id = self._new_id()
        now = self._now()
        canonical = canonical_payload(repos, loop, payload, plan_id, revision)
        repos.plans.add(
            LoopPlansRow(
                id=plan_id,
                loop_id=loop.id,
                revision_number=revision,
                roadmap_ai_revision_id="",
                roadmap_revision_id="",
                approval_id=None,
                payload_json=json.dumps(canonical),
                content_hash=plan_hash(canonical),
                status="draft",
                created_at=now,
                activated_at=None,
                superseded_at=None,
            )
        )
        self._project(repos, loop_id=loop.id, plan_id=plan_id, canonical=canonical, actor=actor)
        return {"plan_id": plan_id, "revision_number": revision, "payload": canonical}

    def _project(
        self,
        repos: BoardRepositories,
        *,
        loop_id: str,
        plan_id: str,
        canonical: CanonicalPlan,
        actor: ActorContext,
    ) -> None:
        """Project the plan onto its Phases, items and edges, keeping every known identity; the
        Loop's edges are those of its newest plan only."""
        now = self._now()
        repos.dependencies.clear(loop_id)
        for phase in canonical["phases"]:
            row = LoopPhasesRow(
                id=phase["id"],
                loop_id=loop_id,
                plan_id=plan_id,
                number=phase["number"],
                name=phase["name"],
                objective=phase["objective"],
                entry_conditions_json=json.dumps(phase["entry_conditions"]),
                exit_conditions_json=json.dumps(phase["exit_conditions"]),
                is_qa_phase=0,
                created_at=now,
            )
            if repos.phases.get(loop_id, phase["id"]) is None:
                repos.phases.add(row)
            else:
                repos.phases.update(row)
            for reference in phase["prerequisite_phase_ids"]:
                self._add_edge(repos, row, ("phase", phase["id"]), ("phase", reference), now)
            for reference in phase["prerequisite_ticket_ids"]:
                self._add_edge(repos, row, ("phase", phase["id"]), ("ticket", reference), now)
            for ticket in phase["tickets"]:
                project_item(repos, row, ticket, now)
                for reference in ticket["prerequisite_ticket_ids"]:
                    edge = ("ticket", reference)
                    self._add_edge(repos, row, ("ticket", ticket["id"]), edge, now)
                for reference in ticket["prerequisite_phase_ids"]:
                    edge = ("phase", reference)
                    self._add_edge(repos, row, ("ticket", ticket["id"]), edge, now)
        self._log(
            repos,
            actor,
            "loop.plan_registered",
            loop_id,
            {"plan_id": plan_id, "revision": canonical["revision_number"]},
        )

    def _add_edge(
        self,
        repos: BoardRepositories,
        phase: LoopPhasesRow,
        source: tuple[str, str],
        target: tuple[str, str],
        now: str,
    ) -> None:
        """An edge of the plan ``phase`` belongs to: ``source`` waits for ``target``."""
        repos.dependencies.add(
            LoopDependenciesRow(
                id=self._new_id(),
                loop_id=phase.loop_id,
                plan_id=phase.plan_id,
                source_type=source[0],
                source_id=source[1],
                target_type=target[0],
                target_id=target[1],
                created_at=now,
            )
        )

    def attach_revisions(
        self,
        repos: BoardRepositories,
        plan_id: str,
        *,
        roadmap_ai_revision_id: str,
        roadmap_revision_id: str,
    ) -> None:
        repos.plans.attach_revisions(
            plan_id,
            roadmap_ai_revision_id=roadmap_ai_revision_id,
            roadmap_revision_id=roadmap_revision_id,
        )

    def publish(
        self,
        repos: BoardRepositories,
        loop: LoopsRow,
        plan_id: str,
        actor: ActorContext,
        *,
        approval_id: str | None,
    ) -> Publication:
        """Materialise every planned Ticket in one transaction. All or nothing. A card an earlier
        plan published that this one leaves out is removed when nobody has touched it
        (``untouched``), and kept, with what was done on it, otherwise."""
        plan = repos.plans.get(plan_id)
        if plan is None:
            raise NotFound("Plan not found")
        stored = STORED_PLAN.validate_json(plan.payload_json)
        lists = repos.lists.for_loop(loop.id, include_archived=False)
        if not lists:
            raise Conflict(
                "The Loop has no column to publish Tickets into",
                code="loop_required",
                details={"loop_id": loop.id},
            )
        target_list = lists[0].id
        now = self._now()
        created: list[PublishedTicket] = []
        for phase in stored["phases"]:
            for ticket in phase["tickets"]:
                existing = repos.cards.get(ticket["id"])
                if existing is not None:
                    if existing.ticket_key != ticket["key"]:
                        raise Conflict(
                            "A card with this identity already exists with a different key",
                            code="plan_change_required",
                            details={"ticket_id": ticket["id"]},
                        )
                    created.append({"id": existing.id, "key": ticket["key"]})
                    continue
                repos.cards.add(
                    planned_card(
                        ticket,
                        CardPlacement(
                            loop_id=loop.id,
                            list_id=target_list,
                            position=repos.cards.highest_position(target_list) + 1024,
                            phase_id=phase["id"],
                            plan_id=plan_id,
                            now=now,
                            publisher=actor.actor_id,
                        ),
                    )
                )
                # A label removed from the board since the plan was written is left out.
                labels = known_label_ids(repos, ticket.get("labels", []), drop_unknown=True)
                if labels:
                    repos.cards.set_labels(ticket["id"], labels)
                created.append({"id": ticket["id"], "key": ticket["key"]})
        planned = {ticket["id"] for phase in stored["phases"] for ticket in phase["tickets"]}
        removed, kept = replace_earlier_cards(repos, loop.id, planned)
        repos.plans.activate(loop.id, plan_id, approval_id=approval_id, now=now)
        repos.loops.set_current_plan(loop.id, plan_id, now=now)
        changes: dict[str, object] = {"plan_id": plan_id, "tickets": len(created)}
        if removed or kept:
            changes["removed"] = [entry["key"] for entry in removed]
            changes["kept"] = [entry["key"] for entry in kept]
        # A RoadMap approved in the editor through a key publishes its plan the same way, and
        # the row says so as the approval's does.
        self._log(
            repos, actor, "loop.plan_published", loop.id, with_asked_through(changes, [], actor)
        )
        return {"plan_id": plan_id, "tickets": created, "removed": removed, "kept": kept}

    def withdraw(self, repos: BoardRepositories, loop_id: str) -> Withdrawal:
        """Take the plan off the Kanban, as a RoadMap reset does: no plan is in force any more, and
        every card a plan published leaves the Kanban, deleted when nobody has touched it
        (``untouched``) and archived otherwise, so nothing anybody did on it is lost. A card added
        outside the plan stays. The plan items stay stored, so a Ticket key is never used again."""
        now = self._now()
        repos.plans.retire(loop_id, now=now)
        repos.loops.set_current_plan(loop_id, None, now=now)
        cards = repos.cards.planned(loop_id)
        additions = repos.cards.additions([card.id for card in cards])
        removed: list[PublishedTicket] = []
        archived: list[PublishedTicket] = []
        for card in cards:
            entry: PublishedTicket = {"id": card.id, "key": card.ticket_key or card.id}
            if untouched(card, additions.get(card.id, 0)):
                repos.cards.delete(card.id)
                removed.append(entry)
            elif card.archived_at is None:
                repos.cards.archive(card.id, now=now)
                archived.append(entry)
        return {"removed": removed, "archived": archived}

    def plan_view(self, repos: BoardRepositories, loop: LoopsRow) -> PlanView:
        plan = repos.plans.active(loop.id)
        if plan is None:
            return {
                "loop_id": loop.id,
                "plan_id": None,
                "revision_number": None,
                "status": "none",
                "activated_at": None,
                "approved_at": None,
                "phases": [],
                "warnings": [],
            }
        return {
            "loop_id": loop.id,
            "plan_id": plan.id,
            "revision_number": plan.revision_number,
            "status": plan.status,
            "activated_at": plan.activated_at,
            "approved_at": plan.activated_at,
            "phases": active_phase_views(repos, loop),
            "warnings": [],
        }

    def readiness(self, repos: BoardRepositories, loop: LoopsRow) -> Readiness:
        if repos.plans.active(loop.id) is None:
            return plan_readiness(loop, None)
        return plan_readiness(loop, active_phase_views(repos, loop))

    def _log(
        self,
        repos: BoardRepositories,
        actor: ActorContext,
        action: str,
        loop_id: str,
        changes: Mapping[str, object],
    ) -> None:
        repos.activity.add(
            activity_entry(
                actor,
                action=action,
                entity_type="loop",
                entity_id=loop_id,
                changes=changes,
                entry_id=self._new_id(),
                timestamp=self._now(),
            )
        )


__all__ = [
    "CanonicalPhase",
    "CanonicalPlan",
    "CanonicalTicket",
    "Dependencies",
    "LoopPlanService",
    "PlanDraft",
    "Prerequisites",
    "Publication",
    "PublishedTicket",
    "Withdrawal",
    "canonical_phase",
    "canonical_ticket",
    "confirmations_behind",
    "dependencies",
    "downstream_phase_numbers",
    "items_by_phase",
    "loop_phase_views",
    "phase_views",
    "plan_hash",
    "plan_readiness",
    "untouched",
    "validate_plan",
]
