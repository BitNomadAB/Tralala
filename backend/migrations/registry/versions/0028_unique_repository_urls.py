"""One repository per URL.

Adding or editing a repository looked for a taken URL before it wrote, which two administrators
(or a double submit) passed together, so the installation could hold one repository twice: two
sealed tokens, two mirrors, and boards linking either one. The unique index
``ux_repositories_url`` compares URLs exactly, as the service's look does.

An installation may already hold such rows, and a registry revision must not stop the
installation from starting, so they are resolved and nothing is deleted. Of the repositories that
share a URL, one stays as it is (an enabled one before a disabled one, then the oldest); each other
one is disabled and its URL gets ``#duplicate-<id>`` appended, so it stays in the list with its
name, token and links until an administrator deletes it. A Git-over-HTTPS repository with such a
URL is refused before any fetch, and a disabled one is offered to no board. A board that linked
only a duplicate is linked to the repository that stays, with the same paths. The log line names
the ids.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0028_unique_repository_urls"
down_revision: str | None = "0027_unique_enabled_user_names"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

logger = logging.getLogger("tralala.migrations")

# Every repository that shares its URL with one ranked before it, with the one that stays.
_SHADOWED = sa.text(
    "SELECT id, kept FROM ("
    " SELECT id, FIRST_VALUE(id) OVER same AS kept, ROW_NUMBER() OVER same AS place"
    " FROM repositories"
    " WINDOW same AS (PARTITION BY url ORDER BY enabled DESC, created_at, id)"
    ") WHERE place > 1 ORDER BY id"
)
_COPY_LINKS = sa.text(
    "INSERT OR IGNORE INTO board_repositories"
    " (board_id, repository_id, created_at, focus_paths, exclude_paths)"
    " SELECT board_id, :kept, created_at, focus_paths, exclude_paths FROM board_repositories"
    " WHERE repository_id = :duplicate"
)
_SET_ASIDE = sa.text(
    "UPDATE repositories SET url = url || '#duplicate-' || id, enabled = 0, updated_at = :now"
    " WHERE id IN :ids"
).bindparams(sa.bindparam("ids", expanding=True))


def _set_aside_duplicates() -> None:
    bind = op.get_bind()
    shadowed = [(str(row[0]), str(row[1])) for row in bind.execute(_SHADOWED)]
    if not shadowed:
        return
    linked = 0
    for duplicate, kept in shadowed:
        linked += bind.execute(_COPY_LINKS, {"kept": kept, "duplicate": duplicate}).rowcount
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    bind.execute(_SET_ASIDE, {"ids": [duplicate for duplicate, _kept in shadowed], "now": now})
    # The one trace of what was set aside: ids only, never a URL, which may name a private host.
    logger.warning(
        "duplicate_repository_urls_set_aside",
        extra={
            "repository_ids": [duplicate for duplicate, _kept in shadowed],
            "kept_repository_ids": sorted({kept for _duplicate, kept in shadowed}),
            "board_links_added": linked,
        },
    )


def upgrade() -> None:
    _set_aside_duplicates()
    op.create_index("ux_repositories_url", "repositories", ["url"], unique=True)


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
