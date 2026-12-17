"""What the discussion run service is handed and what it asks of the one behind a run.

``RunService`` (``runs``) answers a run's rounds through a ``RoundEngine``, reads the boards a route
narrows a writer to through a ``ThreadWriteReach`` and asks the registry through ``Standing``
whether the one behind a run would still be let in with ``WRITE_SCOPE``; a run whose writer was
not is stopped with ``ACCESS_ENDED``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from ..core.context import ActorContext
from .board_work import BoardReach
from .orchestrator_round import RoundOutcome

# The stop reason of a run that ended before a round because the one who set it going may no
# longer write in its thread; the run is ``stopped``.
ACCESS_ENDED = "access_ended"


class RoundEngine(Protocol):
    def run_round(
        self,
        board_id: str,
        *,
        discussion_id: str,
        run_id: str,
        round_number: int,
        token_budget: int | None,
    ) -> RoundOutcome: ...


# The boards as a route reads them for a write by the actor on the board, read from the registry
# (``DiscussionService.write_reach``): ``None`` when no route can narrow the actor there.
ThreadWriteReach = Callable[[ActorContext, str], BoardReach | None]

WRITE_SCOPE = "discussions:write"
"""The right every run action asks of its caller (``actor.require``), and a round with it."""

# Whether the actor would be let in again now and hold the scope, as the registry is now
# (``AuthService.still_stands``).
Standing = Callable[[ActorContext, str], bool]
