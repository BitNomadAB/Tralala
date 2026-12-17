"""What a request to the installation's log asks for, checked before the repository sees it: the
filters, the sort and order, the file's form and the number of days the log keeps its rows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Final

from ..core.dates import is_date, parse_moment_filter
from ..core.errors import ValidationFailure
from ..repositories.log_entries import LOG_SORTS, LogQuery
from .log_rows import OUTCOMES, timestamp

DEFAULT_SORT: Final = "ts"
ORDER_ASC: Final = "asc"
ORDER_DESC: Final = "desc"
ORDERS: Final = (ORDER_ASC, ORDER_DESC)

_LAST_MILLISECOND: Final = timedelta(days=1, milliseconds=-1)

FORM_PUBLIC: Final = "public"
FORM_FULL: Final = "full"
FORMS: Final = (FORM_PUBLIC, FORM_FULL)
MIN_KEEP_DAYS: Final = 1
MAX_KEEP_DAYS: Final = 3650
"""The number of days a person may set: from one day up to ten years."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LogFilters:
    """The filters as a request gives them, before they are checked: ``since`` is the parameter
    ``from`` and ``until`` the parameter ``to``."""

    since: str | None = None
    until: str | None = None
    outcome: str | None = None
    status: int | None = None
    q: str | None = None



def _bound(name: str, value: str | None, *, end: bool) -> str | None:
    """A ``from`` or ``to`` in a row's ``ts`` form, to the millisecond; a date alone stands for its
    whole day, so a ``to`` that is a date reaches the day's last millisecond."""
    moment = parse_moment_filter(name, value)
    if moment is None or value is None:
        return None
    if end and is_date(value.strip()):
        moment = moment + _LAST_MILLISECOND
    return timestamp(moment)


def selection(filters: LogFilters) -> LogQuery:
    """The rows the filters ask for. ``from`` and ``to`` are ISO 8601 and both included; the
    outcome is one of ``error``, ``refused`` and ``ok``; blank text asks for nothing. Anything
    else is ``422 validation_failed`` naming the parameter."""
    if filters.outcome is not None and filters.outcome not in OUTCOMES:
        raise ValidationFailure(
            f"outcome must be one of {', '.join(OUTCOMES)}",
            details={"outcome": filters.outcome, "allowed": list(OUTCOMES)},
        )
    text = (filters.q or "").strip()
    return LogQuery(
        since=_bound("from", filters.since, end=False),
        until=_bound("to", filters.until, end=True),
        outcome=filters.outcome,
        status=filters.status,
        contains=text or None,
    )


def sort_column(sort: str) -> str:
    """``sort`` when the log may be sorted by it (:data:`LOG_SORTS`); otherwise 422."""
    if sort not in LOG_SORTS:
        raise ValidationFailure(
            f"sort must be one of {', '.join(LOG_SORTS)}",
            details={"sort": sort, "allowed": list(LOG_SORTS)},
        )
    return sort


def is_descending(order: str) -> bool:
    """``desc`` or ``asc``; otherwise 422."""
    if order not in ORDERS:
        raise ValidationFailure(
            "order must be asc or desc", details={"order": order, "allowed": list(ORDERS)}
        )
    return order == ORDER_DESC


def export_form(form: str) -> str:
    """``public`` or ``full``; otherwise 422."""
    if form not in FORMS:
        raise ValidationFailure(
            "form must be public or full", details={"form": form, "allowed": list(FORMS)}
        )
    return form


def checked_keep_days(keep_days: int) -> int:
    """``keep_days`` when it is from :data:`MIN_KEEP_DAYS` to :data:`MAX_KEEP_DAYS`; otherwise
    422."""
    if not MIN_KEEP_DAYS <= keep_days <= MAX_KEEP_DAYS:
        raise ValidationFailure(
            f"keep_days must be from {MIN_KEEP_DAYS} to {MAX_KEEP_DAYS}",
            details={"keep_days": keep_days, "min_days": MIN_KEEP_DAYS, "max_days": MAX_KEEP_DAYS},
        )
    return keep_days
