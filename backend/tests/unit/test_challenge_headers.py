"""What a 401 tells a client that was only given the installation's address: the Bearer
challenge, the link to the connection text and the message of a request without a credential.
None of it names a host, since an installation runs where its owner put it."""

from __future__ import annotations

import pytest

from app.core.errors import (
    HELP_LINK,
    HELP_PATH,
    NO_CREDENTIAL_MESSAGE,
    Unauthorized,
    challenge_headers,
)
from app.core.request_log import ERROR_MESSAGE_CHARS, bounded_message


def test_a_401_carries_the_bearer_challenge_and_the_link_to_the_connection_text() -> None:
    assert challenge_headers(Unauthorized.status_code) == {
        "WWW-Authenticate": "Bearer",
        "Link": '</llms.txt>; rel="help"; type="text/plain"',
    }


@pytest.mark.parametrize("status_code", [200, 400, 403, 404, 409, 422, 429, 500, 503])
def test_no_other_status_carries_them(status_code: int) -> None:
    assert challenge_headers(status_code) is None


def test_the_challenge_points_at_no_oauth_metadata() -> None:
    headers = challenge_headers(Unauthorized.status_code)
    assert headers is not None
    assert "resource_metadata" not in headers["WWW-Authenticate"]


def test_the_link_is_a_path_so_it_holds_at_any_address() -> None:
    assert HELP_LINK.startswith(f"<{HELP_PATH}>;")
    assert HELP_PATH.startswith("/")
    assert "://" not in HELP_LINK


def test_a_request_without_a_credential_is_told_the_header_and_where_to_read() -> None:
    assert "Authorization: Bearer <key>" in NO_CREDENTIAL_MESSAGE
    assert HELP_PATH in NO_CREDENTIAL_MESSAGE
    assert "://" not in NO_CREDENTIAL_MESSAGE


def test_the_request_log_keeps_that_message_whole() -> None:
    assert len(NO_CREDENTIAL_MESSAGE) <= ERROR_MESSAGE_CHARS
    assert bounded_message(NO_CREDENTIAL_MESSAGE) == NO_CREDENTIAL_MESSAGE
