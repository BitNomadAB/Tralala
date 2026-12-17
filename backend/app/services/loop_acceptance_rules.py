"""What an acceptance of a Loop's implementation may carry when it came through a key
(AGENTS.md rule 11a).

A pure rule: it reads the actor, the board's mode, whether the Loop has a plan and the acceptance,
and refuses or returns. ``LoopQaService.accept_implementation`` asks it inside its writer, once it
has read the Loop."""

from __future__ import annotations

from ..core.context import ActorContext
from ..core.errors import Forbidden
from ..schemas.loop_qa import ImplementationAcceptance

ACCEPTING = "Accepting implementation as complete"
FINALIZING = "Finalizing a Loop"
# An acceptance with one of these also decides the Loop's QA, which closes the Loop.
CLOSING_QA_STATUSES = frozenset({"passed", "fasttrack_verified"})


def check_key_channel(
    actor: ActorContext,
    payload: ImplementationAcceptance,
    *,
    workflow_mode: str,
    plan_less: bool,
) -> None:
    """Refuse (``403 human_action_required``) what the key the acceptance came through may not
    carry.

    - A signed-in person's own session (no key) carries anything: this rule passes it and the
      service's other checks decide.
    - A Fasttrack key on a Fasttrack board carries a close and nothing else: of a Loop without a
      plan, or ``fasttrack_verified`` of a Loop with one. Formal QA (``passed``) and the plain
      acceptance that hands the Loop to its QA stay a signed-in person's.
    - Every other context that came through a key (the editor form) carries only the plain
      acceptance that hands a Loop with a plan to its QA: closing a Loop without a plan, deciding
      its QA with the acceptance, leaving Tickets unfinished and accepting POC decisions are
      refused to it."""
    if actor.credential_id is None:
        return
    granted = actor.editor_decision
    fasttrack_key = (
        granted is not None and granted.channel == "fasttrack_key" and workflow_mode == "fasttrack"
    )
    if fasttrack_key:
        if not (plan_less or payload.qa_status == "fasttrack_verified"):
            raise Forbidden(
                "Formal QA and external attestations are decided in Tralala",
                code="human_action_required",
                details={"action": ACCEPTING, "actor_type": actor.actor_type},
            )
        return
    if (
        plan_less
        or payload.qa_status in CLOSING_QA_STATUSES
        or payload.accept_unfinished
        or payload.accept_open_poc_decisions
    ):
        raise Forbidden(
            "Closing a Loop, passing its QA or leaving Tickets unfinished is decided in Tralala",
            code="human_action_required",
            details={"action": FINALIZING, "actor_type": actor.actor_type},
        )
