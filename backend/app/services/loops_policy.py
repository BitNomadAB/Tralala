"""A Loop's execution policy: the one in force on its board, the one a new Loop takes, and the
only one a Strict board allows."""

from __future__ import annotations

from ..core.errors import ValidationFailure
from ..schemas.loops import EXECUTION_POLICIES


def effective_execution_policy(workflow_mode: str, execution_policy: str) -> str:
    """The Loop's policy in force right now: a Strict board always enforces ``gated``, even for a
    Loop created while the board was in Fasttrack mode."""
    if workflow_mode != "fasttrack":
        return "gated"
    return execution_policy if execution_policy in EXECUTION_POLICIES else "gated"


def resolve_execution_policy(
    workflow_mode: str, default_execution_policy: str, requested: str | None
) -> tuple[str, bool]:
    """Policy for a new Loop and whether it differs from the board's default."""
    default_for_board = "gated" if workflow_mode != "fasttrack" else default_execution_policy
    if requested is None:
        return default_for_board, False
    if requested not in EXECUTION_POLICIES:
        raise ValidationFailure(
            "execution_policy must be one of " + ", ".join(EXECUTION_POLICIES),
            details={"execution_policy": requested, "allowed": list(EXECUTION_POLICIES)},
        )
    check_policy_on_board(workflow_mode, requested)
    return requested, requested != default_for_board


def check_policy_on_board(workflow_mode: str, policy: str) -> None:
    """A Strict board takes only the ``gated`` policy."""
    if workflow_mode != "fasttrack" and policy != "gated":
        raise ValidationFailure(
            "Strict boards only allow execution_policy 'gated'",
            details={"workflow_mode": workflow_mode, "execution_policy": policy},
        )
