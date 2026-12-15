"""The organisation's roles on a global thread: which agents answer it and what the thread says
about them.

Opening a global thread (from the web or with ``ask_globally``) makes every enabled agent whose
role has the scope ``organisation`` a participant (``organisation_agent_ids``; they need not be
selected for the global board) and starts one round in the background
(``DiscussionService.create``). The thread then always says where its roles stand
(``roles_view``), read from what the thread holds, so no column records it:

- ``no_roles``: no organisation role is set up. That is not an error: the thread stays open, and
  people and other keys answer it.
- ``answering``: a round is running (or paused).
- ``answered``: the newest round ended and an agent has answered. When some roles could not
  answer while others did (the run failed with ``participant_failed``), the message says so and
  ``reason`` carries each failed call's kind of failure (``failure_error``); each such role has an
  entry in the thread under its name.
- ``failed``: the newest round ended without an answer; ``reason`` says why (each failed call's
  kind of failure, else why the run stopped).
- ``not_started``: roles take part but no round ran; the answer to the opening call carries the
  reason when the start was refused.
"""

from __future__ import annotations

from typing import Final, Literal, TypedDict

from ..db.generated.board import DiscussionRunsRow
from ..repositories.board import BoardRepositories
from ..repositories.registry import RegistryRepositories
from .discussion_ask import FAILURE_REASONS, failure_kind

type RolesState = Literal["no_roles", "answering", "answered", "failed", "not_started"]

NO_ROLE_REASON: Final = "no_organisation_role"

_ACTIVE_RUNS: Final = frozenset({"running", "paused"})


class RolesView(TypedDict):
    """Where the organisation's roles stand on a global thread, with a plain sentence for people."""

    state: RolesState
    reason: str | None
    message: str


def organisation_agent_ids(repos: RegistryRepositories) -> list[str]:
    """The enabled agents whose role template has the scope ``organisation``, by name."""
    scopes = {row.id: row.scope for row in repos.role_templates.all()}
    return [
        agent.id
        for agent in repos.agents.listing(contains=None, enabled=True)
        if agent.role_template_id is not None
        and scopes.get(agent.role_template_id) == "organisation"
    ]


def no_roles() -> RolesView:
    return {
        "state": "no_roles",
        "reason": NO_ROLE_REASON,
        "message": "No organisation role is set up, so no agent answers here. The thread stays "
        "open for everyone.",
    }


def not_started(reason: str | None) -> RolesView:
    return {
        "state": "not_started",
        "reason": reason,
        "message": "The organisation's roles take part but no round has run.",
    }


PARTLY_FAILED: Final = "participant_failed"
"""The stop reason of a run in which some participants could not answer and others did."""

FAILED_REASONS = frozenset({"all_participants_failed", PARTLY_FAILED})
"""The reasons a round fails its run because a participant could not answer."""


def failure_error(stop_reason: str | None, error: str | None) -> str | None:
    """A run's error as a reader is answered it: for a run a participant's failure ended
    (``FAILED_REASONS``), each failed call as ``agent: kind`` (``discussion_ask.failure_kind``),
    never the provider's words; any other error as stored, since Tralala wrote it.

    A run ended since the change stores the kinds already, and they pass unchanged. One stored
    before it holds each call's own error (``Beta: HTTP 503: down at 10.0.0.9``); that is read
    again here, and a piece without ``agent: `` in front, which the provider's words held, is left
    out.
    """
    if error is None or stop_reason not in FAILED_REASONS:
        return error
    calls: list[str] = []
    for part in error.split("; "):
        agent, separator, said = part.partition(": ")
        if not separator or not agent:
            continue
        kind = said if said in FAILURE_REASONS else failure_kind(said)
        calls.append(f"{agent}: {kind}")
    return "; ".join(calls) or None


def _failed(reason: str) -> RolesView:
    return {
        "state": "failed",
        "reason": reason,
        "message": "The organisation's roles could not answer. The thread stays open for everyone.",
    }


def roles_view(participants: int, run: DiscussionRunsRow | None, agent_answers: int) -> RolesView:
    """Where the roles stand, from how many take part, the thread's newest run and how many
    answers agents wrote."""
    if participants == 0:
        return no_roles()
    if run is None:
        return not_started(None)
    if run.status in _ACTIVE_RUNS:
        return {
            "state": "answering",
            "reason": None,
            "message": "The organisation's roles are answering.",
        }
    if run.status == "failed":
        reason = failure_error(run.stop_reason, run.error) or run.stop_reason or "failed"
        if run.stop_reason == PARTLY_FAILED and agent_answers > 0:
            return {
                "state": "answered",
                "reason": reason,
                "message": "The organisation's roles answered. Some could not; the thread says "
                "which.",
            }
        return _failed(reason)
    if agent_answers == 0:
        return _failed(run.stop_reason or run.status)
    return {"state": "answered", "reason": None, "message": "The organisation's roles answered."}


def read_roles(repos: BoardRepositories, discussion_id: str) -> RolesView:
    """``roles_view`` for one thread, read inside the caller's board unit of work."""
    newest = repos.runs.recent(discussion_id, limit=1)
    return roles_view(
        repos.participants.count(discussion_id),
        newest[0] if newest else None,
        repos.messages.agent_answers(discussion_id),
    )

