"""What ``GET /api/v1/meta`` answers, and to whom: a pure function the route calls.

Every caller learns the API version, the grant vocabulary (the Settings page keeps no copy of it),
whether it may issue keys, the attachment limit and allowlist (the browser keeps no copy of them)
and the features. Two facts describe the inside of the installation and
are an administrator's alone (a signed-in person with the role admin; ``ActorContext.is_admin``,
never a key): the schema revisions the installation is on (``migrations``), which the route reads
only for them, and whether the generated first password is still on disk
(``AuthService.bootstrap_password_file_present``, ``None`` for anyone else).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from ..core.context import ActorContext
from .attachments import AttachmentRules
from .auth_tokens_scopes import GrantVocabulary


def meta_data(
    actor: ActorContext,
    *,
    vocabulary: GrantVocabulary,
    fts5: bool,
    migrations: Callable[[], Mapping[str, str | int]],
    bootstrap_file: bool | None,
    attachments: AttachmentRules,
) -> dict[str, object]:
    """The ``data`` of ``/meta`` for ``actor``. ``migrations`` is called only for an administrator,
    and ``bootstrap_file`` is left out when it is ``None``."""
    return {
        "api_version": "v1",
        # scopes, token_scopes (what a token may hold, from the token schema),
        # member_token_scopes and member_token_limits (what a person gives their own key),
        # and editor_decisions (whether a person may give a key the right to decide in the
        # editor), so the Settings page keeps no copy of them.
        **vocabulary,
        "can_issue_tokens": actor.is_user,
        # What a file may be (``attachment_rules``), so the browser checks the server's rule.
        "attachments": attachments,
        "features": {
            "webmcp": "client-side capability detection",
            "fts5": fts5,
            "idempotency": True,
            "optimistic_concurrency": True,
        },
        # The schema revisions say which upgrade the installation is on: an administrator's to
        # know, and nobody else needs them to work.
        **({"migrations": dict(migrations())} if actor.is_admin else {}),
        **({} if bootstrap_file is None else {"bootstrap_password_file_present": bootstrap_file}),
    }


__all__ = ["meta_data"]
