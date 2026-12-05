"""What an error answer tells a client that was only given the installation's address: the
Bearer challenge and the link to the connection text on a 401, the link alone on an address
without a route, and the message of a request without a credential. None of it names a host,
since an installation runs where its owner put it."""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute

from app.api.mcp import router as mcp_router
from app.core.errors import (
    HELP_LINK,
    HELP_PATH,
    NO_CREDENTIAL_MESSAGE,
    UNKNOWN_ROUTE_CODE,
    NotFound,
    Unauthorized,
    error_headers,
)
from app.core.request_log import ERROR_MESSAGE_CHARS, bounded_message


@pytest.mark.parametrize("code", ["unauthorized", "invalid_token", "token_expired"])
def test_a_401_carries_the_bearer_challenge_and_the_link_whatever_its_code(code: str) -> None:
    assert error_headers(Unauthorized.status_code, code) == {
        "WWW-Authenticate": "Bearer",
        "Link": '</llms.txt>; rel="help"; type="text/plain"',
    }


def test_the_challenge_points_at_no_oauth_metadata() -> None:
    headers = error_headers(Unauthorized.status_code, Unauthorized.code)
    assert headers is not None
    assert "resource_metadata" not in headers["WWW-Authenticate"]


def test_an_address_without_a_route_carries_the_link_and_no_challenge() -> None:
    assert error_headers(404, UNKNOWN_ROUTE_CODE) == {"Link": HELP_LINK}


def test_a_missing_board_or_ticket_carries_neither() -> None:
    assert error_headers(NotFound.status_code, NotFound.code) is None


@pytest.mark.parametrize(
    ("status_code", "code"),
    [
        (400, "bad_request"),
        (403, "forbidden"),
        (405, "http_405"),
        (409, "version_conflict"),
        (422, "validation_failed"),
        (429, "rate_limited"),
        (500, "internal_error"),
        (503, "unavailable"),
    ],
)
def test_no_other_error_carries_them(status_code: int, code: str) -> None:
    assert error_headers(status_code, code) is None


def test_the_link_is_a_path_so_it_holds_at_any_address() -> None:
    assert HELP_LINK.startswith(f"<{HELP_PATH}>;")
    assert HELP_PATH.startswith("/")
    assert "://" not in HELP_LINK


def test_the_link_names_the_route_that_serves_the_connection_text() -> None:
    served = {
        route.path
        for route in mcp_router.routes
        if isinstance(route, APIRoute) and "GET" in (route.methods or ())
    }
    assert HELP_PATH in served


def test_a_request_without_a_credential_is_told_the_header_and_where_to_read() -> None:
    assert "Authorization: Bearer <key>" in NO_CREDENTIAL_MESSAGE
    assert HELP_PATH in NO_CREDENTIAL_MESSAGE
    assert "://" not in NO_CREDENTIAL_MESSAGE


def test_the_request_log_keeps_that_message_whole() -> None:
    assert len(NO_CREDENTIAL_MESSAGE) <= ERROR_MESSAGE_CHARS
    assert bounded_message(NO_CREDENTIAL_MESSAGE) == NO_CREDENTIAL_MESSAGE
