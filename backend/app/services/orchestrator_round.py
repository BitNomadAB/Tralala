"""The values of one discussion round: what it is about, what every participant is asked with,
what it gathers on the way, what it reports and whether it agrees."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TypedDict

from ..db.generated.board import DiscussionParticipantsRow, DiscussionThreadsRow
from .discussion_answers import GO
from .discussion_names import InstallationNames
from .discussion_routes import Route
from .organisation_overview import OrganisationOverview


class Failure(TypedDict):
    agent: str
    error: str
    """The class of the failure (``failure_kinds.failure_kind``), never the provider's words."""


class Position(TypedDict):
    participant_id: str
    position: str


class RoundOutcome(TypedDict):
    round_number: int
    answers: int
    repeats: int
    failures: list[Failure]
    tokens: int
    elapsed_ms: int
    interrupted: str | None
    budget_hit: bool
    time_hit: bool
    """The run's time budget was spent before every participant was asked."""
    unanimous: bool
    participants: int
    latest_positions: list[Position]
    card_id: str | None


@dataclass(frozen=True, slots=True)
class RoundPlace:
    """What a round is about and, on the global board, the overview and the roles' ids."""

    briefing: str
    overview: OrganisationOverview | None = None
    roles: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class RoundStep:
    """What every participant of one round is asked with, and the installation's names its
    answers' signs may use (``discussion_names``)."""

    board_id: str
    run_id: str
    round_number: int
    token_budget: int | None
    tokens_before: int
    # The run's time budget and the time it spent before this round, both in milliseconds, and
    # when the round started (the engine's monotonic seconds).
    time_budget_ms: int | None
    elapsed_before_ms: int
    started: float
    thread: DiscussionThreadsRow
    history: str
    place: RoundPlace
    names: InstallationNames
    reference: str | None = None


@dataclass(slots=True)
class Tally:
    """What the round has gathered so far."""

    answers: int = 0
    repeats: int = 0
    tokens: int = 0
    failures: list[Failure] = field(default_factory=list[Failure])
    interrupted: str | None = None
    budget_hit: bool = False
    time_hit: bool = False
    in_round: list[str] = field(default_factory=list[str])
    routes: list[Route] = field(default_factory=list[Route])
    struck: int = 0


def turn_identity(step: RoundStep, participant: DiscussionParticipantsRow) -> dict[str, object]:
    """Who answers in which round, as every event of the participant's turn names it."""
    return {
        "participant_id": participant.participant_id,
        "agent": participant.display_name,
        "round_number": step.round_number,
    }


def is_unanimous(
    latest: Mapping[str, str],
    participants: Sequence[DiscussionParticipantsRow],
    *,
    mode: str,
    prior_answers: int,
    tally: Tally,
) -> bool:
    """Whether the latest positions are a fresh agreement of every participant to go ahead."""
    # In a roundtable the agents are meant to review each other, so agreement in the opening round
    # cannot be consensus: whoever answered first had read nobody.
    needs_review_round = mode == "roundtable" and len(participants) > 1
    # A round in which every agent repeated its previous text produced no new argument, so the
    # existing votes cannot be read as a fresh agreement.
    only_repeats = tally.repeats > 0 and tally.answers == 0
    return (
        bool(latest)
        and set(latest.values()) <= GO
        and set(latest) == {p.participant_id for p in participants}
        and (not needs_review_round or prior_answers > 0)
        and not only_repeats
    )
