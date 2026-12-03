"""The installation's own log, for a signed-in administrator only (the service checks it)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from ...core.responses import page_meta
from ...schemas.envelope import Envelope
from ...schemas.log import LogOutcome, LogPageOut
from ...services.private_log import DEFAULT_SORT, ORDER_DESC, LogFilters
from ..deps import Pagination, RequestContext, get_context, ok, pagination

router = APIRouter(tags=["log"])

From = Annotated[
    str | None,
    Query(alias="from", max_length=64, description="ISO 8601; rows at or after it"),
]
To = Annotated[
    str | None,
    Query(max_length=64, description="ISO 8601; rows at or before it (a date: the whole day)"),
]
Outcome = Annotated[LogOutcome | None, Query()]
Status = Annotated[int | None, Query(ge=100, le=599, description="One HTTP status code")]
Text = Annotated[str | None, Query(max_length=200, description="Free text, taken literally")]


@router.get("/log", response_model=Envelope[LogPageOut])
def read_log(
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    page: Annotated[Pagination, Depends(pagination)],
    since: From = None,
    to: To = None,
    outcome: Outcome = None,
    status: Status = None,
    q: Text = None,
    sort: Annotated[str, Query(max_length=32)] = DEFAULT_SORT,
    order: Annotated[str, Query(max_length=8)] = ORDER_DESC,
) -> dict[str, object]:
    """One page of the log, newest first by default; `meta.total` is how many rows match
    (403 admin_required for anyone but a signed-in administrator, 422 for an unknown sort)."""
    found = ctx.services.private_log.read(
        ctx.actor,
        LogFilters(since=since, until=to, outcome=outcome, status=status, q=q),
        sort=sort,
        order=order,
        limit=page.limit,
        offset=page.offset,
    )
    return ok(
        request,
        {"rows": found["rows"], "log": found["log"]},
        page_meta(found["total"], page.limit, page.offset),
    )
