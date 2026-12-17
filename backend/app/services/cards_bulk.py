"""Adding many Tickets in one request: the configured limit, and each Ticket's failure reported by
its index while the others are kept."""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager

from ..core.config import Settings
from ..core.errors import Conflict, ValidationFailure
from ..schemas.cards import BulkCardCreate
from .cards_views import BulkResult

logger = logging.getLogger("tralala.cards")


def check_bulk_size(settings: Settings, payload: BulkCardCreate) -> None:
    if len(payload.cards) > settings.bulk_limit:
        raise ValidationFailure(
            "Bulk request exceeds the configured limit",
            details={"limit": settings.bulk_limit},
        )


@contextmanager
def failure_recorded(result: BulkResult, index: int) -> Generator[None]:
    """A Ticket that fails to be created is reported under its index, and the request goes on."""
    try:
        yield
    except (ValidationFailure, Conflict) as exc:
        result["failed"].append(
            {"index": index, "code": "card_create_failed", "message": exc.message}
        )
    except Exception:  # partial failure is the contract here
        logger.exception("bulk_card_create_failed", extra={"index": index})
        result["failed"].append(
            {
                "index": index,
                "code": "card_create_failed",
                "message": "Card could not be created",
            }
        )
