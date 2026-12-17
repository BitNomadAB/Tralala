"""A planned Ticket stored as a plan item under its identity; a card already published from it
follows the plan."""

from __future__ import annotations

import json

from ..db.generated.board import LoopPhasesRow, LoopPlanItemsRow
from ..repositories.board import BoardRepositories
from .loop_plans_canonical import CanonicalTicket
from .ticket_face import face_to_text, make_face
from .ticket_summaries import summary_basis


def project_item(
    repos: BoardRepositories, phase: LoopPhasesRow, ticket: CanonicalTicket, now: str
) -> None:
    """Store the item under its identity; a card already published from it follows the plan."""
    row = LoopPlanItemsRow(
        id=ticket["id"],
        loop_id=phase.loop_id,
        plan_id=phase.plan_id,
        phase_id=phase.id,
        phase_number=phase.number,
        key=ticket["key"],
        ticket_sequence=ticket["sequence"],
        title=ticket["title"],
        objective=ticket["objective"],
        instructions=ticket["instructions"],
        summary=ticket["summary"],
        required_actor=ticket["required_actor"],
        execution_mode=ticket["execution_mode"],
        priority=ticket["priority"],
        acceptance_criteria_json=json.dumps(ticket["acceptance_criteria"]),
        expected_evidence_json=json.dumps(ticket["expected_evidence"]),
        human_action_reason=ticket["human_action_reason"],
        human_instructions=ticket["human_instructions"],
        created_at=now,
        workplace=ticket["workplace"],
        waiting_for=ticket["waiting_for"],
        waiting_reason=ticket["waiting_reason"],
        face=face_to_text(
            make_face(
                why=ticket["why"],
                if_skipped=ticket["if_skipped"],
                pros=ticket["pros"],
                cons=ticket["cons"],
                steps=ticket["steps"],
            )
        ),
    )
    if repos.plan_items.get(phase.loop_id, ticket["id"]) is None:
        repos.plan_items.add(row)
    else:
        repos.plan_items.update(row)
        repos.cards.sync_plan_item(
            row, now=now, summary_basis=summary_basis(row.title, row.instructions)
        )
