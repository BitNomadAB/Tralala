"""The installation's own log, for a signed-in administrator only (the service checks it), and the
one route a member calls too: an error a page of the web caught, from a signed-in session."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from ...core.responses import page_meta
from ...schemas.envelope import Envelope
from ...schemas.log import (
    ClientErrorIn,
    LogOutcome,
    LogPageOut,
    LogSettingsOut,
    LogSettingsUpdate,
)
from ...services.private_log_checks import DEFAULT_SORT, FORM_PUBLIC, ORDER_DESC, LogFilters
from ...services.web_errors import WebErrorReport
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


@router.get(
    "/log/export",
    responses={
        200: {"content": {"application/json": {}}, "description": "The selection as a file"}
    },
)
def export_log(
    ctx: Annotated[RequestContext, Depends(get_context)],
    since: From = None,
    to: To = None,
    outcome: Outcome = None,
    status: Status = None,
    q: Text = None,
    form: Annotated[str, Query(max_length=8, description="public (default) or full")] = (
        FORM_PUBLIC
    ),
) -> Response:
    """The rows the filters match as a JSON file, newest first and at most 50 000 of them, not an
    envelope; `public` leaves out who, the error's text and the extra fields and hides the ids in
    a path (403 admin_required for anyone but a signed-in administrator)."""
    exported = ctx.services.private_log.export(
        ctx.actor,
        LogFilters(since=since, until=to, outcome=outcome, status=status, q=q),
        form=form,
    )
    return Response(
        content=exported.content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{exported.name}"'},
    )


@router.get("/log/settings", response_model=Envelope[LogSettingsOut])
def read_log_settings(
    ctx: Annotated[RequestContext, Depends(get_context)], request: Request
) -> dict[str, object]:
    """How many days the log keeps its rows, the default and the bounds (403 admin_required for
    anyone but a signed-in administrator)."""
    return ok(request, ctx.services.private_log.settings(ctx.actor))


@router.put("/log/settings", response_model=Envelope[LogSettingsOut])
def write_log_settings(
    payload: LogSettingsUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """Set how many days the log keeps its rows, from 1 to 3650 (422 outside them); the next
    hourly cleaning uses it."""
    return ok(request, ctx.services.private_log.save_settings(ctx.actor, payload.keep_days))


@router.post("/log/client-errors", status_code=204, response_class=Response)
def report_client_error(
    payload: ClientErrorIn,
    ctx: Annotated[RequestContext, Depends(get_context)],
) -> Response:
    """Store an error a page of the web caught as a row from the web; answers 204 and reads
    nothing. Only a signed-in person's session, a member too (403 session_required for a key), a
    few per session and minute (429 web_errors_limited, with no row)."""
    ctx.services.web_errors.record(
        ctx.actor,
        WebErrorReport(
            name=payload.name,
            message=payload.message,
            component_stack=payload.component_stack,
            route=payload.route,
            build=payload.build,
        ),
    )
    return Response(status_code=204)
