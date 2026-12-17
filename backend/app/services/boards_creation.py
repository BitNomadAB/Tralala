"""What a new board starts with: its description, Loop columns and labels from the request, a
template or the settings, written into its new database, and what its creation records."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from ..core.config import Settings
from ..core.dates import Clock, iso_utc
from ..db.generated.board import BoardLoopDefaultsRow, LabelsRow
from ..repositories.board import BoardRepositories
from ..schemas.boards import BoardCreate
from .templates import TemplateEntry, TemplateLabel, default_labels


@dataclass(frozen=True, slots=True)
class BoardStart:
    description: str
    names: list[str]
    labels: list[TemplateLabel]


def board_start(
    settings: Settings, payload: BoardCreate, template: TemplateEntry | None
) -> BoardStart:
    """The request's own values first, then the template's, then the installation's defaults."""
    description = payload.description or (template["description"] if template else "")
    names = (
        payload.lists
        or (template["lists"] if template and template["lists"] else None)
        or settings.list_names
    )
    labels = list(template["labels"]) if template else default_labels(settings)
    return BoardStart(description, names, labels)


def seed_board(
    board: BoardRepositories, start: BoardStart, *, new_id: Callable[[], str], now: Clock
) -> None:
    board.loop_defaults.add(
        BoardLoopDefaultsRow(
            id=1, column_names_json=json.dumps(start.names), updated_at=iso_utc(now())
        )
    )
    for label in start.labels:
        board.labels.add(LabelsRow(id=new_id(), name=label["name"], color=label["color"]))


def created_changes(
    payload: BoardCreate, names: list[str], template: TemplateEntry | None
) -> dict[str, object]:
    """What the activity entry of a new board records."""
    changes: dict[str, object] = {
        "name": payload.name,
        "loop_columns": names,
        "workflow_mode": payload.workflow_mode,
        "default_execution_policy": payload.default_execution_policy,
    }
    if template is not None:
        changes["template_id"] = template["id"]
        changes["template_name"] = template["name"]
    return changes
