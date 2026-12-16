"""Why an agent's call failed, as a class a reader may be told: never the provider's own words.

A call to an agent's provider that fails reports an error of its own (``runtime``): a timeout, the
status and the provider's sentence (``HTTP 401: invalid key ...``), an answer that could not be
read, or the name of the exception a connection raised. The provider's sentence may hold an
address, an account or a key's start, so what Tralala stores and answers is the class
(``failure_kind``); the words go to the server's log alone, where the caller writes them.

Rows and events stored before that rule still hold a call's own error. ``reader_kind`` reads such
a value again on the way out, so every reader is answered the class whatever was stored: a class
and an error Tralala wrote itself (``OWN_ERRORS``) pass as they are. The module imports nothing
that reads a board, so the activity feed, the event replay and the mentions all take it.
"""

from __future__ import annotations

import re
from typing import Final

from .runtime import CREDENTIAL_UNUSABLE, MALFORMED_ERRORS, TIMEOUT_ERROR
from .runtime_tools import TOOLS_REFUSED

AGENT_MISSING: Final = "agent_missing"
FAILURE_REASONS: Final[dict[str, str]] = {
    "could_not_connect": "its provider could not be reached",
    "timed_out": "its provider did not answer in time",
    "error_status": "its provider answered with an error status",
    "unreadable": "its provider's answer could not be read",
    CREDENTIAL_UNUSABLE: "its stored key could not be used",
    AGENT_MISSING: "the agent no longer exists",
    "failed": "the call to its provider failed",
}
"""Each class of a failed call, with the plain words a person reads for it."""

WORKER_CRASHED: Final = "worker_crashed"
COMMENT_DELETED: Final = "comment_deleted"
PROCESS_RESTART: Final = "process_restart"
EMPTY_ANSWER: Final = "empty_answer"
OWN_ERRORS: Final[dict[str, str]] = {
    WORKER_CRASHED: "the job stopped unexpectedly",
    COMMENT_DELETED: "the comment it answers was deleted",
    PROCESS_RESTART: "the server restarted while it ran",
    EMPTY_ANSWER: "the agent answered with no text",
}
"""The errors a mention job ends with that Tralala writes itself, never a provider; the restart's
is written by the mention job repository when the server starts."""

_HTTP_STATUS = re.compile(rf"^(?:{TOOLS_REFUSED}: )?HTTP \d{{3}}\b")
_EXCEPTION_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def failure_kind(error: str) -> str:
    """The class of a failed call's error, a key of ``FAILURE_REASONS``: a timeout
    (``runtime.timeout_error``), a status the provider answered with (``HTTP 503``, an A2A error
    code), an answer that could not be read, a participant whose agent is gone or whose stored key
    could not be used, or the name of the exception a connection raised; anything else is
    ``failed``."""
    if error.startswith(TIMEOUT_ERROR):
        return "timed_out"
    if _HTTP_STATUS.match(error) or error.startswith("a2a:"):
        return "error_status"
    if error in MALFORMED_ERRORS:
        return "unreadable"
    if error in (AGENT_MISSING, CREDENTIAL_UNUSABLE):
        return error
    if _EXCEPTION_NAME.match(error):
        return "could_not_connect"
    return "failed"


def reader_kind(error: str) -> str:
    """A stored error as a reader is answered it: a class (``FAILURE_REASONS``) or an error
    Tralala wrote itself (``OWN_ERRORS``) as it is, anything else, which a row stored before the
    rule may hold, as its class (``failure_kind``). The same value always reads the same."""
    if error in FAILURE_REASONS or error in OWN_ERRORS:
        return error
    return failure_kind(error)


def reason_words(error: str) -> str:
    """The plain words a person reads for a stored error (``reader_kind`` first)."""
    kind = reader_kind(error)
    return OWN_ERRORS.get(kind) or FAILURE_REASONS[kind]


__all__ = [
    "AGENT_MISSING",
    "COMMENT_DELETED",
    "EMPTY_ANSWER",
    "FAILURE_REASONS",
    "OWN_ERRORS",
    "PROCESS_RESTART",
    "WORKER_CRASHED",
    "failure_kind",
    "reader_kind",
    "reason_words",
]
