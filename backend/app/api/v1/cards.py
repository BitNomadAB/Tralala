"""Ticket routes: Loop-scoped Kanban cards plus their Loop-addressed subresources."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from ...core.context import ActorContext
from ...schemas.cards import (
    BoardTicketOut,
    BulkCardCreate,
    BulkCreateResult,
    CardCreate,
    CardMove,
    CardOut,
    CardUpdate,
    TicketReturnCreate,
    TicketWaitClear,
    TicketWaitSet,
    TicketWorkplaceUpdate,
)
from ...schemas.envelope import Envelope
from ...schemas.subresources import (
    CardEventListOut,
    ChecklistCreate,
    ChecklistOut,
    CommentCreate,
    CommentMentionOut,
    CommentOut,
)
from ...services.cards_filters import (
    PRIORITIES,
    SORTS,
    CardFilters,
    assignee_filter,
    card_sort,
    priority_filter,
)
from ..deps import (
    Pagination,
    RequestContext,
    get_context,
    idempotency_key,
    ok,
    pagination,
    request_actor,
)
from .streaming import STREAM_HEADERS, event_stream

router = APIRouter(tags=["cards"])

PREFIX = "/boards/{board_id}/loops/{loop_id}/cards"


@router.get("/boards/{board_id}/tickets", response_model=Envelope[list[BoardTicketOut]])
def list_board_tickets(
    board_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, object]:
    """Aggregate read across every active Loop; each item names its owning Loop."""
    ctx.actor.require("cards:read")
    items = ctx.services.card.list_board_tickets(board_id, q=q, limit=limit)
    return ok(request, items)


def card_filters(
    actor: Annotated[ActorContext, Depends(request_actor)],
    list_id: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    label: Annotated[str | None, Query()] = None,
    priority: Annotated[str | None, Query(description=f"One of {', '.join(PRIORITIES)}")] = None,
    due_before: Annotated[str | None, Query()] = None,
    overdue: Annotated[bool, Query()] = False,
    completed: Annotated[bool | None, Query()] = None,
    assignee: Annotated[
        str | None,
        Query(
            max_length=64,
            description="me (the caller), none or unassigned (nobody), in any letter case; "
            "anything else is an actor id",
        ),
    ] = None,
    include_archived: Annotated[bool, Query()] = False,
    sort: Annotated[str, Query(description=f"One of {', '.join(SORTS)}")] = "position",
    order: Annotated[str, Query(pattern="^(asc|desc)$")] = "asc",
) -> CardFilters:
    """The list's filters as the query gives them (422 for an unknown priority or sort)."""
    return CardFilters(
        list_id=list_id,
        contains=q,
        label=label,
        priority=priority_filter(priority),
        due_before=due_before,
        overdue=overdue,
        completed=completed,
        assignee=assignee_filter(assignee, actor_id=actor.actor_id),
        include_archived=include_archived,
        sort=card_sort(sort),
        descending=order == "desc",
    )


@router.get(PREFIX, response_model=Envelope[list[CardOut]])
def list_cards(
    board_id: str,
    loop_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    page: Annotated[Pagination, Depends(pagination)],
    filters: Annotated[CardFilters, Depends(card_filters)],
) -> dict[str, object]:
    ctx.actor.require("cards:read")
    items, total = ctx.services.card.list(
        board_id, loop_id=loop_id, filters=filters, limit=page.limit, offset=page.offset
    )
    return ok(
        request,
        items,
        {
            "total": total,
            "limit": page.limit,
            "offset": page.offset,
            "has_more": page.offset + page.limit < total,
        },
    )


@router.post(PREFIX, response_model=Envelope[CardOut], status_code=201)
def create_card(
    board_id: str,
    loop_id: str,
    payload: CardCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    key: Annotated[str | None, Depends(idempotency_key)] = None,
) -> dict[str, object]:
    card, replayed = ctx.services.card.create(
        ctx.actor, board_id, loop_id=loop_id, payload=payload, idempotency_key=key
    )
    if replayed:
        request.state.replayed = True
    return ok(request, card)


@router.post(f"{PREFIX}/bulk", response_model=Envelope[BulkCreateResult], status_code=201)
def bulk_create_cards(
    board_id: str,
    loop_id: str,
    payload: BulkCardCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    key: Annotated[str | None, Depends(idempotency_key)] = None,
) -> dict[str, object]:
    result, replayed = ctx.services.card.bulk_create(
        ctx.actor, board_id, loop_id=loop_id, payload=payload, idempotency_key=key
    )
    if replayed:
        request.state.replayed = True
    return ok(request, result)


@router.get(f"{PREFIX}/{{card_id}}", response_model=Envelope[CardOut])
def get_card(
    board_id: str,
    loop_id: str,
    card_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    include: Annotated[str | None, Query(description="Comma list: checklists,comments")] = None,
) -> dict[str, object]:
    ctx.actor.require("cards:read")
    card = ctx.services.card.get(board_id, loop_id=loop_id, card_id=card_id)
    requested = {part.strip() for part in (include or "").split(",") if part.strip()}
    if "checklists" in requested:
        card["checklists"] = ctx.services.checklist.list(board_id, card_id=card_id)
    if "comments" in requested:
        card["comments"] = ctx.services.comment.list(board_id, card_id=card_id)
    return ok(request, card)


@router.patch(f"{PREFIX}/{{card_id}}", response_model=Envelope[CardOut])
def update_card(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: CardUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    card = ctx.services.card.update(
        ctx.actor, board_id, loop_id=loop_id, card_id=card_id, payload=payload
    )
    return ok(request, card)


@router.post(f"{PREFIX}/{{card_id}}/move", response_model=Envelope[CardOut])
def move_card(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: CardMove,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    card = ctx.services.card.move(
        ctx.actor, board_id, loop_id=loop_id, card_id=card_id, payload=payload
    )
    return ok(request, card)


@router.post(f"{PREFIX}/{{card_id}}/archive", response_model=Envelope[CardOut])
def archive_card(
    board_id: str,
    loop_id: str,
    card_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request, ctx.services.card.archive(ctx.actor, board_id, loop_id=loop_id, card_id=card_id)
    )


@router.post(f"{PREFIX}/{{card_id}}/restore", response_model=Envelope[CardOut])
def restore_card(
    board_id: str,
    loop_id: str,
    card_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    return ok(
        request, ctx.services.card.restore(ctx.actor, board_id, loop_id=loop_id, card_id=card_id)
    )


@router.patch(f"{PREFIX}/{{card_id}}/workplace", response_model=Envelope[CardOut])
def set_ticket_workplace(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: TicketWorkplaceUpdate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """Where the work is done (codebase, outside, unknown); it describes the work."""
    work = ctx.services.ticket_work
    return ok(
        request,
        work.set_workplace(ctx.actor, board_id, loop_id=loop_id, card_id=card_id, payload=payload),
    )


@router.patch(f"{PREFIX}/{{card_id}}/wait", response_model=Envelope[CardOut])
def set_ticket_wait(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: TicketWaitSet,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """Set what the Ticket waits for, with a reason; replacing another wait is a person's act."""
    work = ctx.services.ticket_work
    return ok(
        request,
        work.set_wait(ctx.actor, board_id, loop_id=loop_id, card_id=card_id, payload=payload),
    )


@router.post(f"{PREFIX}/{{card_id}}/wait/clear", response_model=Envelope[CardOut])
def clear_ticket_wait(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: TicketWaitClear,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """Clear the wait: a person's act (403 human_action_required for a token)."""
    work = ctx.services.ticket_work
    return ok(
        request,
        work.clear_wait(ctx.actor, board_id, loop_id=loop_id, card_id=card_id, payload=payload),
    )


@router.post(f"{PREFIX}/{{card_id}}/return", response_model=Envelope[CardOut])
def return_ticket(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: TicketReturnCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    """Send the Ticket in the Loop's review column back to its first column with a reason: a
    person's act (403 human_action_required for a key, 409 ticket_not_in_review outside the review
    column)."""
    returned = ctx.services.ticket_returns.return_ticket(
        ctx.actor,
        board_id,
        loop_id=loop_id,
        card_id=card_id,
        version=payload.version,
        reason=payload.reason,
    )
    return ok(request, returned)


@router.get(f"{PREFIX}/{{card_id}}/comments", response_model=Envelope[list[CommentOut]])
def list_comments(
    board_id: str,
    loop_id: str,
    card_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("cards:read")
    ctx.services.card.require_membership(board_id, loop_id=loop_id, card_id=card_id)
    return ok(request, ctx.services.comment.list(board_id, card_id=card_id))


@router.post(
    f"{PREFIX}/{{card_id}}/comments",
    response_model=Envelope[CommentOut],
    status_code=201,
)
def add_comment(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: CommentCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    key: Annotated[str | None, Depends(idempotency_key)] = None,
) -> dict[str, object]:
    """A comment; with an ``Idempotency-Key`` the same key and text answer the first one."""
    ctx.services.card.require_membership(board_id, loop_id=loop_id, card_id=card_id)
    comment, replayed = ctx.services.comment.create_once(
        ctx.actor, board_id, card_id=card_id, payload=payload, idempotency_key=key
    )
    if replayed:
        request.state.replayed = True
    return ok(request, comment)


@router.get(
    f"{PREFIX}/{{card_id}}/mentions", response_model=Envelope[list[CommentMentionOut]]
)
def list_mentions(
    board_id: str,
    loop_id: str,
    card_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("cards:read")
    ctx.services.card.require_membership(board_id, loop_id=loop_id, card_id=card_id)
    return ok(request, ctx.services.mention.list(board_id, card_id=card_id))


@router.post(
    f"{PREFIX}/{{card_id}}/mentions/{{job_id}}/retry",
    response_model=Envelope[CommentMentionOut],
    status_code=202,
)
def retry_mention(
    board_id: str,
    loop_id: str,
    card_id: str,
    job_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.services.card.require_membership(board_id, loop_id=loop_id, card_id=card_id)
    return ok(
        request, ctx.services.mention.retry(ctx.actor, board_id, card_id=card_id, job_id=job_id)
    )


@router.get(
    f"{PREFIX}/{{card_id}}/events/history", response_model=Envelope[CardEventListOut]
)
def card_event_history(
    board_id: str,
    loop_id: str,
    card_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, object]:
    ctx.actor.require("cards:read")
    ctx.services.card.require_membership(board_id, loop_id=loop_id, card_id=card_id)
    items = ctx.services.event.replay_card(board_id, card_id=card_id, after=after, limit=limit)
    return ok(request, {"items": items, "total": len(items)})


@router.get(
    f"{PREFIX}/{{card_id}}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "Server-sent events for one ticket (agent mention work).",
        }
    },
)
def card_event_stream(
    board_id: str,
    loop_id: str,
    card_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
    after: Annotated[int, Query(ge=0)] = 0,
) -> StreamingResponse:
    """Replay missed ticket events, then stream live ones; see the discussion stream."""
    ctx.actor.require("cards:read")
    ctx.services.card.require_membership(board_id, loop_id=loop_id, card_id=card_id)
    events = ctx.services.event
    events.ensure_card(board_id, card_id=card_id)
    header_id = request.headers.get("last-event-id", "").strip()
    if header_id.isdigit():
        after = max(after, int(header_id))
    return StreamingResponse(
        event_stream(
            request,
            after=after,
            subscribe=lambda: events.subscribe_card(board_id, card_id=card_id),
            unsubscribe=lambda listener: events.unsubscribe_card(
                board_id, card_id=card_id, target=listener
            ),
            replay=lambda: events.replay_card(board_id, card_id=card_id, after=after),
        ),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )


@router.get(f"{PREFIX}/{{card_id}}/checklists", response_model=Envelope[list[ChecklistOut]])
def list_checklists(
    board_id: str,
    loop_id: str,
    card_id: str,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.actor.require("cards:read")
    ctx.services.card.require_membership(board_id, loop_id=loop_id, card_id=card_id)
    return ok(request, ctx.services.checklist.list(board_id, card_id=card_id))


@router.post(
    f"{PREFIX}/{{card_id}}/checklists",
    response_model=Envelope[ChecklistOut],
    status_code=201,
)
def create_checklist(
    board_id: str,
    loop_id: str,
    card_id: str,
    payload: ChecklistCreate,
    ctx: Annotated[RequestContext, Depends(get_context)],
    request: Request,
) -> dict[str, object]:
    ctx.services.card.require_membership(board_id, loop_id=loop_id, card_id=card_id)
    return ok(
        request,
        ctx.services.checklist.create(ctx.actor, board_id, card_id=card_id, payload=payload),
    )


__all__ = ["router"]
