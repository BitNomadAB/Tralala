"""A board's settings on its registry row: the workflow mode and default execution policy, the
pair a board may hold, and what an update changes."""

from __future__ import annotations

from ..core.errors import ValidationFailure
from ..db.generated.registry import BoardsRow
from ..repositories.board_rows import BoardChanges
from ..schemas.boards import BoardUpdate

WORKFLOW_MODES: tuple[str, ...] = ("strict", "fasttrack")
DEFAULT_EXECUTION_POLICIES: tuple[str, ...] = ("analysis_gate", "autopilot")


def board_workflow_mode(row: object) -> str:
    """The board's governance mode from its registry row, defaulting to ``strict``."""
    return row.workflow_mode if isinstance(row, BoardsRow) else "strict"


def board_default_execution_policy(row: object) -> str:
    """The board's default Loop execution policy for Fasttrack boards."""
    if isinstance(row, BoardsRow) and row.workflow_mode == "fasttrack":
        return row.default_execution_policy
    return "analysis_gate"


def check_policy_fits_mode(workflow_mode: str, policy: str | None) -> None:
    """An autopilot default belongs to a Fasttrack board only."""
    if workflow_mode == "strict" and policy == "autopilot":
        raise ValidationFailure(
            "Autopilot default execution policy requires Fasttrack workflow mode",
            details={"field": "default_execution_policy", "workflow_mode": workflow_mode},
        )


def row_changes(row: BoardsRow, payload: BoardUpdate) -> tuple[BoardChanges, dict[str, str]]:
    """What an update changes on the board's row, and what each changed field held before. A
    board that is or becomes strict keeps the ``analysis_gate`` default."""
    changes: BoardChanges = {}
    before: dict[str, str] = {}
    if payload.name is not None:
        changes["name"] = payload.name
        before["name"] = row.name
    if payload.description is not None:
        changes["description"] = payload.description
        before["description"] = row.description
    target_mode = (
        payload.workflow_mode if payload.workflow_mode is not None else row.workflow_mode
    )
    check_policy_fits_mode(target_mode, payload.default_execution_policy)
    if payload.workflow_mode is not None and payload.workflow_mode != row.workflow_mode:
        changes["workflow_mode"] = payload.workflow_mode
        before["workflow_mode"] = row.workflow_mode
    if target_mode == "strict":
        if row.default_execution_policy != "analysis_gate":
            changes["default_execution_policy"] = "analysis_gate"
            before["default_execution_policy"] = row.default_execution_policy
    elif (
        payload.default_execution_policy is not None
        and payload.default_execution_policy != row.default_execution_policy
    ):
        changes["default_execution_policy"] = payload.default_execution_policy
        before["default_execution_policy"] = row.default_execution_policy
    return changes, before
