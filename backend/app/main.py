from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint

from .api import mcp as mcp_routes
from .api.deps import get_context
from .api.v1 import agents as agent_routes
from .api.v1 import attachments as attachment_routes
from .api.v1 import auth as auth_routes
from .api.v1 import board_reference as board_reference_routes
from .api.v1 import boards as board_routes
from .api.v1 import card_notes as card_note_routes
from .api.v1 import cards as card_routes
from .api.v1 import discussions as discussion_routes
from .api.v1 import history as history_routes
from .api.v1 import labels as label_routes
from .api.v1 import lists as list_routes
from .api.v1 import log as log_routes
from .api.v1 import loop_notes as loop_note_routes
from .api.v1 import loops as loop_routes
from .api.v1 import poc_decisions as poc_decision_routes
from .api.v1 import repositories as repository_routes
from .api.v1 import search as search_routes
from .api.v1 import templates as template_routes
from .api.v1 import users as user_routes
from .api.v1 import work_instructions as work_instruction_routes
from .core.config import Settings, get_settings
from .core.errors import ApiError, error_headers
from .core.identifiers import accepted_request_id
from .core.logging import bound_request_id, configure_logging
from .core.ratelimit import LoginThrottle, RateLimiter
from .core.request_log import bounded_message, request_line
from .core.trace import error_fields
from .services import Services
from .storage.sqlite import sqlite_supports_fts5

logger = logging.getLogger("tralala")

# Routes and dependencies are plain functions, so FastAPI runs each in an anyio worker thread and
# the event loop keeps to connections, middleware, request bodies and event streams. This is how
# many run at once. It is anyio's default, set explicitly so the bound is a decision:
# requests to one board already queue on that board's lock, SQLite takes one writer per database,
# the discussion, generation and mention executors have pools of their own, and open event streams
# wait on their own limiter (``EVENT_STREAM_TOKENS`` in ``api/v1/streaming.py``). Forty requests
# in flight is ample for one process serving a team on a private network.
THREADPOOL_TOKENS = 40


def _error_response(
    request: Request, status_code: int, code: str, message: str, **extra: object
) -> JSONResponse:
    # The request log names the error: its code and the start of its message, never the details.
    request.state.error_code = code
    request.state.error_message = bounded_message(message)
    body = {
        "success": False,
        "error": {"code": code, "message": message, "retryable": False, **extra},
        "request_id": getattr(request.state, "request_id", ""),
    }
    return JSONResponse(
        status_code=status_code, content=body, headers=error_headers(status_code, code)
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)
    app = FastAPI(
        title="Tralala API",
        version="1.0.0",
        description=(
            "REST interface for the Tralala application. Every operation exposed to "
            "the React UI and to WebMCP is available here. Responses use a stable envelope: "
            "`{success, data, request_id, meta}`; errors use `{success:false, error, request_id}`."
        ),
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.services = Services(settings)
    app.state.rate_limiter = RateLimiter(settings.rate_limit_per_minute)
    app.state.login_throttle = LoginThrottle()
    if not settings.cookie_secure:
        logger.warning(
            "TRALALA_COOKIE_SECURE is off; session cookies will be sent over plain HTTP. "
            "Enable it wherever the app is reachable over a network."
        )

    if settings.enable_docs:
        # Served locally so the schema and Swagger UI can require a session instead of being
        # publicly enumerable. Bearer-only agents can fetch /openapi.json with their token.
        @app.get("/openapi.json", include_in_schema=False)
        def openapi_schema(request: Request) -> JSONResponse:
            if settings.docs_require_auth:
                get_context(request)
            return JSONResponse(app.openapi())

        @app.get("/docs", include_in_schema=False)
        def swagger_docs(request: Request) -> HTMLResponse:
            if settings.docs_require_auth:
                get_context(request)
            return get_swagger_ui_html(
                openapi_url="/openapi.json", title=f"{app.title} - API documentation"
            )

    if settings.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.allowed_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "Authorization", "Idempotency-Key", "X-CSRF-Token"],
            expose_headers=["X-Request-ID"],
        )

    @app.middleware("http")
    async def observability(request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if accepted_request_id(incoming) else str(uuid.uuid4())
        request.state.request_id = request_id
        # Every line logged while this request is served carries its id, threads included.
        with bound_request_id(request_id):
            content_length = request.headers.get("content-length")
            if (
                content_length
                and content_length.isdigit()
                and int(content_length) > settings.max_request_bytes
            ):
                return _error_response(
                    request, 413, "payload_too_large", "Request body exceeds the configured limit"
                )
            started = time.perf_counter()
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            response.headers["X-Request-ID"] = request_id
            if request.url.path.startswith("/api/") or request.url.path == "/mcp":
                response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            logger.info(
                "http_request",
                extra=request_line(
                    method=request.method,
                    path=request.url.path,
                    status=response.status_code,
                    duration_ms=duration_ms,
                    actor_id=getattr(request.state, "actor_id", None),
                    replayed=getattr(request.state, "replayed", False),
                    error_code=getattr(request.state, "error_code", None),
                    error_message=getattr(request.state, "error_message", None),
                    tool=getattr(request.state, "tool", None),
                    answer_status=getattr(request.state, "answer_status", None),
                ),
            )
            return response

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(
            request,
            exc.status_code,
            exc.code,
            exc.message,
            retryable=exc.retryable,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "loc": [str(part) for part in error.get("loc", [])],
                "msg": str(error.get("msg", "")),
                "type": str(error.get("type", "")),
            }
            for error in exc.errors()
        ]
        return _error_response(
            request, 422, "validation_failed", "Request validation failed", details=details
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(
            request,
            exc.status_code,
            f"http_{exc.status_code}",
            str(exc.detail),
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        # The type and the frames (file, line, function) say where it happened; the message, the
        # source lines and the local values never reach the line, since they can carry SQL values.
        # This handler runs outside the observability middleware, so it binds the request id again,
        # and its line is the only one such a request gets: it names the tool a call to /mcp ran.
        tool = getattr(request.state, "tool", None)
        with bound_request_id(getattr(request.state, "request_id", "")):
            logger.error(
                "unhandled_exception",
                extra={
                    "path": request.url.path,
                    **({"tool": tool} if isinstance(tool, str) else {}),
                    **error_fields(exc),
                },
            )
        return _error_response(
            request, 500, "internal_error", "An unexpected error occurred", retryable=True
        )

    @app.get("/api/v1/health", response_model=dict, tags=["system"])
    def health() -> dict[str, object]:
        return {"success": True, "data": {"status": "ok"}}

    @app.get("/api/v1/meta", response_model=dict, tags=["system"])
    def meta(request: Request) -> dict[str, object]:
        ctx = get_context(request)
        auth = ctx.services.auth
        # Only an administrator is told whether the generated password is still on disk.
        bootstrap_file = auth.bootstrap_password_file_present(ctx.actor)
        return {
            "success": True,
            "data": {
                "api_version": "v1",
                # scopes, token_scopes (what a token may hold, from the token schema),
                # member_token_scopes and member_token_limits (what a person gives their own key),
                # and editor_decisions (whether a person may give a key the right to decide in the
                # editor), so the Settings page keeps no copy of them.
                **auth.grant_vocabulary(),
                "can_issue_tokens": ctx.actor.is_user,
                "features": {
                    "webmcp": "client-side capability detection",
                    "fts5": sqlite_supports_fts5(),
                    "idempotency": True,
                    "optimistic_concurrency": True,
                },
                # The schema revisions say which upgrade the installation is on: an
                # administrator's to know, and nobody else needs them to work.
                **(
                    {"migrations": request.app.state.services.migrations.status()}
                    if ctx.actor.is_admin
                    else {}
                ),
                **(
                    {}
                    if bootstrap_file is None
                    else {"bootstrap_password_file_present": bootstrap_file}
                ),
            },
        }

    for router in (
        auth_routes.router,
        board_routes.router,
        board_reference_routes.router,
        loop_routes.router,
        loop_note_routes.router,
        poc_decision_routes.router,
        work_instruction_routes.router,
        work_instruction_routes.mine,
        history_routes.router,
        list_routes.router,
        card_routes.router,
        card_note_routes.router,
        label_routes.router,
        label_routes.checklists,
        label_routes.comments,
        search_routes.router,
        template_routes.router,
        repository_routes.router,
        agent_routes.router,
        attachment_routes.router,
        discussion_routes.router,
        user_routes.router,
        log_routes.router,
    ):
        app.include_router(router, prefix="/api/v1")
    # The worker surface sits at the origin, not under /api/v1: `/mcp` is where an MCP client
    # looks, and `/llms.txt` is the convention a URL-only agent tries first.
    app.include_router(mcp_routes.router)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # anyio keeps one default limiter per event loop, so it is sized here, inside the loop.
        anyio.to_thread.current_default_thread_limiter().total_tokens = THREADPOOL_TOKENS
        app.state.services.initialize()
        purged = app.state.services.auth.purge_expired_sessions()
        # The log's rows older than its number of days or over its ceiling; never stops the start.
        purged_log = app.state.services.log_store.purge_safely()
        logger.info(
            "startup",
            extra={
                "data_dir": str(settings.data_dir),
                "build": settings.build,
                "purged_sessions": purged,
                "purged_log_rows": None
                if purged_log is None
                else purged_log["older"] + purged_log["over_ceiling"],
            },
        )
        try:
            yield
        finally:
            app.state.services.shutdown()
            logger.info("shutdown")

    app.router.lifespan_context = lifespan

    return app

