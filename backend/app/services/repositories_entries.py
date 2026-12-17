"""A repository as the API returns it: whether it has a token, never the token, and its health only
for a caller that administers boards."""

from __future__ import annotations

from typing import NotRequired, TypedDict

from ..db.generated.registry import RepositoriesRow


class BoardReference(TypedDict):
    id: str
    name: str


class RepositoryEntry(TypedDict):
    """A repository as the API returns it: whether a token exists, never the token.

    Without health (a caller without ``boards:admin``) the hint and the last check are left out.
    """

    id: str
    name: str
    provider: str
    url: str
    branch: str | None
    default_branch: str | None
    token_hint: NotRequired[str | None]
    enabled: bool
    last_checked_at: NotRequired[str | None]
    last_check_status: NotRequired[str | None]
    last_check_detail: NotRequired[str | None]
    last_sha: NotRequired[str | None]
    fetched_at: NotRequired[str | None]
    mirror_bytes: NotRequired[int | None]
    mirror_error: NotRequired[str | None]
    created_at: str
    updated_at: str
    has_token: bool
    boards: list[BoardReference]
    focus_paths: NotRequired[list[str]]
    """With ``exclude_paths``, only in ``for_board``: the board link's globs."""
    exclude_paths: NotRequired[list[str]]


def serialize_repository(
    row: RepositoriesRow,
    boards: list[BoardReference] | None = None,
    *,
    with_health: bool = True,
) -> RepositoryEntry:
    """A repository entry. ``with_health=False`` hides the credential hint and check history.

    A caller without ``boards:admin`` still needs to see which repositories exist and which
    boards use them (board dialogs offer the list), but the token hint and the outcome of the
    last access check are administration detail.
    """
    if with_health:
        return {
            "id": row.id,
            "name": row.name,
            "provider": row.provider,
            "url": row.url,
            "branch": row.branch,
            "default_branch": row.default_branch,
            "token_hint": row.token_hint,
            "enabled": bool(row.enabled),
            "last_checked_at": row.last_checked_at,
            "last_check_status": row.last_check_status,
            "last_check_detail": row.last_check_detail,
            "last_sha": row.last_sha,
            "fetched_at": row.fetched_at,
            "mirror_bytes": row.mirror_bytes,
            "mirror_error": row.mirror_error,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "has_token": bool(row.token_ciphertext),
            "boards": boards or [],
        }
    return {
        "id": row.id,
        "name": row.name,
        "provider": row.provider,
        "url": row.url,
        "branch": row.branch,
        "default_branch": row.default_branch,
        "enabled": bool(row.enabled),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "has_token": bool(row.token_ciphertext),
        "boards": boards or [],
    }
