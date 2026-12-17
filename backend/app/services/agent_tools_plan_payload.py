"""What a worker hands in with its analysis, RoadMap or brief, parsed for a model: one ``loc:
message`` line per schema error, readable plan ids made stable UUIDs, and errors naming the ids the
model wrote."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping

from pydantic import BaseModel, JsonValue, ValidationError

from ..core.errors import ValidationFailure
from ..schemas.loop_documents import CandidateSubmission, PlanPayload
from .agent_tools_args import ToolArguments

# A schema error answers at most this many lines; the count says how many there were.
MAX_ERROR_LINES = 20


# The ids a model wrote that became UUIDs: ``{"phases": {"p1": ...}, "tickets": {"t1": ...}}``.
type IdMap = dict[str, dict[str, str]]


def payload_errors(argument: str, error: ValidationError) -> list[str]:
    """One ``loc: message`` line per error, the location starting at the argument's name."""
    return [
        ".".join(str(part) for part in (argument, *detail["loc"])) + f": {detail['msg']}"
        for detail in error.errors()[:MAX_ERROR_LINES]
    ]


def parse_payload[Model: BaseModel](
    model: type[Model], args: ToolArguments, argument: str
) -> Model:
    """The argument as the schema model; a JSON object, or the same object written as a string."""
    value = args.get(argument)
    if value is None:
        raise ValidationFailure(f"{argument} is required", details={"argument": argument})
    try:
        if isinstance(value, str):
            return model.model_validate_json(value)
        return model.model_validate(value)
    except ValidationError as error:
        lines = payload_errors(argument, error)
        raise ValidationFailure(
            f"{argument} does not match its schema: " + "; ".join(lines),
            details={"argument": argument, "errors": lines, "error_count": error.error_count()},
        ) from None


def parse_brief[Model: BaseModel](model: type[Model], args: ToolArguments, document: str) -> Model:
    """The brief for people that comes with a worker's document. It is required, so nobody has to
    ask for it, and the human view of a document handed in from outside never comes from a board
    agent instead."""
    if args.get("brief") is None:
        raise ValidationFailure(
            f"brief is required: write the {document}'s brief for people with it "
            "(read_instructions answers its instructions as brief_instructions)",
            details={"argument": "brief"},
        )
    return parse_payload(model, args, "brief")


def parse_submission(fields: Mapping[str, object]) -> CandidateSubmission:
    try:
        return CandidateSubmission.model_validate(fields)
    except ValidationError as error:
        lines = payload_errors("submission", error)
        raise ValidationFailure(
            "The submission does not match its schema: " + "; ".join(lines),
            details={"errors": lines, "error_count": error.error_count()},
        ) from None


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _namespace(loop_id: str) -> uuid.UUID:
    """The Loop's id as the namespace of its plan ids. A loop id that is not a UUID finds no Loop
    in the service, so it only has to give a deterministic namespace."""
    if _is_uuid(loop_id):
        return uuid.UUID(loop_id)
    return uuid.uuid5(uuid.NAMESPACE_URL, f"tralala-loop:{loop_id}")


def map_plan_ids(plan: PlanPayload, loop_id: str) -> tuple[PlanPayload, IdMap]:
    """The plan with every Phase and Ticket id that is not a UUID replaced by ``uuid5(loop,
    "phase:<id>")`` or ``uuid5(loop, "ticket:<id>")``, references included; a UUID is kept."""
    namespace = _namespace(loop_id)
    id_map: IdMap = {"phases": {}, "tickets": {}}

    def mapped(value: str, kind: str) -> str:
        if _is_uuid(value):
            return value
        new = str(uuid.uuid5(namespace, f"{kind}:{value}"))
        id_map["phases" if kind == "phase" else "tickets"][value] = new
        return new

    phases = [
        phase.model_copy(
            update={
                "id": mapped(phase.id, "phase"),
                "prerequisite_phase_ids": [
                    mapped(value, "phase") for value in phase.prerequisite_phase_ids
                ],
                "prerequisite_ticket_ids": [
                    mapped(value, "ticket") for value in phase.prerequisite_ticket_ids
                ],
                "tickets": [
                    ticket.model_copy(
                        update={
                            "id": mapped(ticket.id, "ticket"),
                            "prerequisite_phase_ids": [
                                mapped(value, "phase") for value in ticket.prerequisite_phase_ids
                            ],
                            "prerequisite_ticket_ids": [
                                mapped(value, "ticket")
                                for value in ticket.prerequisite_ticket_ids
                            ],
                        }
                    )
                    for ticket in phase.tickets
                ],
            }
        )
        for phase in plan.phases
    ]
    return plan.model_copy(update={"phases": phases}), id_map


def original_ids(details: Mapping[str, object], id_map: IdMap) -> dict[str, object]:
    """An error's details with each generated UUID replaced by the id the model wrote."""
    written = {new: old for ids in id_map.values() for old, new in ids.items()}
    return {
        key: written.get(value, value) if isinstance(value, str) else value
        for key, value in details.items()
    }


def _written_ids(text: str, id_map: IdMap, *, in_json: bool = False) -> str:
    """``text`` with each generated UUID replaced by the id the model wrote (escaped as a JSON
    string's content, ``in_json``)."""
    for ids in id_map.values():
        for old, new in ids.items():
            text = text.replace(new, json.dumps(old)[1:-1] if in_json else old)
    return text


def original_face_error(error: ValidationFailure, id_map: IdMap) -> ValidationFailure:
    """A refused face with every generated UUID in its messages named by the id the model wrote."""
    written: JsonValue = json.loads(
        _written_ids(json.dumps(dict(error.details or {}), default=str), id_map, in_json=True)
    )
    details = dict(written) if isinstance(written, dict) else {}
    return ValidationFailure(_written_ids(error.message, id_map), code=error.code, details=details)


__all__ = [
    "MAX_ERROR_LINES",
    "IdMap",
    "map_plan_ids",
    "original_face_error",
    "original_ids",
    "parse_brief",
    "parse_payload",
    "parse_submission",
    "payload_errors",
]
