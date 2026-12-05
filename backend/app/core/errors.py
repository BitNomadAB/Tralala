from __future__ import annotations

from collections.abc import Mapping


class ApiError(Exception):
    """Structured application error rendered as a machine-readable envelope."""

    status_code = 400
    code = "bad_request"
    retryable = False

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: Mapping[str, object] | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        if retryable is not None:
            self.retryable = retryable
        self.details = details


class Unauthorized(ApiError):
    status_code = 401
    code = "unauthorized"


UNAUTHORIZED_STATUS = 401

HELP_PATH = "/llms.txt"
"""The public text that says how a client connects with a key (``api/mcp.py`` renders it)."""

HELP_LINK = f'<{HELP_PATH}>; rel="help"; type="text/plain"'
"""The ``Link`` header of a 401 (RFC 8288, relation ``help``). The target is a path, so it
resolves against the address the client called and names no host: an installation runs where
its owner put it."""

NO_CREDENTIAL_MESSAGE = (
    "Authentication required: send a key as 'Authorization: Bearer <key>'. "
    f"{HELP_PATH} at this address says how to connect and where a key comes from."
)
"""What a request that carried neither a key nor a session is told. A client that was only given
the address reads here where to go next; the answer says nothing about the installation."""


UNKNOWN_ROUTE_CODE = "http_404"
"""The code of a 404 for an address that has no route, as the handler of Starlette's own
errors names it (``http_<status>``). A missing board or Ticket is ``not_found`` instead."""


def error_headers(status_code: int, code: str) -> dict[str, str] | None:
    """The headers an error answer carries beside its envelope, None for most.

    A 401 carries the Bearer challenge (RFC 6750) and the link to the connection text. There is
    no OAuth here, so the challenge names no ``resource_metadata`` for a client to follow. An
    address without a route carries the link alone: a client that guesses its way reads where
    the real addresses are written."""
    if status_code == UNAUTHORIZED_STATUS:
        return {"WWW-Authenticate": "Bearer", "Link": HELP_LINK}
    if code == UNKNOWN_ROUTE_CODE:
        return {"Link": HELP_LINK}
    return None


class Forbidden(ApiError):
    status_code = 403
    code = "forbidden"


class NotFound(ApiError):
    status_code = 404
    code = "not_found"


class Conflict(ApiError):
    status_code = 409
    code = "conflict"


class VersionConflict(Conflict):
    code = "version_conflict"


class ValidationFailure(ApiError):
    status_code = 422
    code = "validation_failed"


class PayloadTooLarge(ApiError):
    status_code = 413
    code = "payload_too_large"


class RateLimited(ApiError):
    status_code = 429
    code = "rate_limited"
    retryable = True


class ServiceUnavailable(ApiError):
    status_code = 503
    code = "unavailable"
    retryable = True


class BoardUnreadable(ServiceUnavailable):
    """SQLite cannot read a board's database file: it is not a database, or it is damaged.

    A retry gets the same answer, so it is not retryable: the file has to be replaced. Every
    path that steps past a board it cannot open (``ServiceUnavailable``) steps past this one too.
    """

    code = "board_database_unreadable"
    retryable = False
