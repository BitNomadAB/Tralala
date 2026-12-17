"""What a Fasttrack decision reads of a tool call's arguments: the flags, and what the person was
shown (the revisions, a version, the ids, each Ticket with its version), each refused with ``422``
naming the argument."""

from __future__ import annotations

from pydantic import JsonValue

from ..core.errors import ValidationFailure
from .agent_tools_args import ToolArguments


def boolean(value: JsonValue, *, name: str, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise ValidationFailure(f"{name} must be a boolean", details={"argument": name})


def string_list(value: JsonValue, *, name: str) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValidationFailure(
            f"{name} must be a list of strings", details={"argument": name}
        )
    return [item for item in value if isinstance(item, str)]


def shown_revisions(value: JsonValue) -> dict[str, str]:
    """``revisions``: the revision of each document the person was shown, by its kind. The review
    refuses a kind that is left out and a revision that is no longer the current one, so the
    approval is of the text the person read and never of one written after they said yes."""
    if not isinstance(value, dict) or not value:
        raise ValidationFailure(
            "revisions is required: the revision id of every document the person was shown, by "
            "its kind, as read_loop gives them under documents",
            details={"argument": "revisions"},
        )
    revisions: dict[str, str] = {}
    for kind, revision_id in value.items():
        if not isinstance(revision_id, str) or not revision_id:
            raise ValidationFailure(
                "revisions maps a document kind to its revision id",
                details={"argument": "revisions", "kind": kind},
            )
        revisions[kind] = revision_id
    return revisions


def shown_version(args: ToolArguments, *, of: str) -> int:
    """``version``: the version of the Ticket or the Loop the person was shown. The server checks
    it (``409 version_conflict``), so a change made after the person looked refuses the call."""
    value = args.get("version")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValidationFailure(
            f"version is required: the version of the {of} the person was shown",
            details={"argument": "version"},
        )
    return value


def shown_ids(args: ToolArguments, name: str, *, what: str) -> list[str]:
    """A required list of the ids the person was shown: the decision applies to these only."""
    ids = string_list(args.get(name), name=name)
    if ids is None:
        raise ValidationFailure(
            f"{name} is required: the ids of the {what} the person was shown",
            details={"argument": name},
        )
    return ids


def shown_tickets(value: JsonValue) -> dict[str, int]:
    """``card_versions``: each Ticket the person was shown, by its id, with the version shown.
    Only these are confirmed, and one whose version is another now refuses the call."""
    if not isinstance(value, dict) or not value:
        raise ValidationFailure(
            "card_versions is required: the version of each Ticket the person was shown, by "
            "its id, as list_tickets and read_ticket give them",
            details={"argument": "card_versions"},
        )
    shown: dict[str, int] = {}
    for card_id, version in value.items():
        if isinstance(version, float) and version.is_integer():
            version = int(version)
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValidationFailure(
                f"card_versions.{card_id} must be the Ticket's version, a whole number from 1",
                details={"argument": "card_versions"},
            )
        shown[card_id] = version
    return shown
