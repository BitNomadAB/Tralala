"""One enabled person per user name.

Sign-in finds a person by user name, so two enabled accounts of one name made it a matter of
which row came first. The name was unique only by a look before the insert, which two requests
at once passed together, and enabling an account again never looked.

An installation may already hold such a pair. Nothing is deleted: of the enabled accounts that
share a name, one stays enabled (an administrator before a member, then the oldest) and the
others are disabled, exactly as an administrator would disable them, with their sessions and the
keys they issued revoked. An administrator sees them under Users and enables one again after
disabling the other. The index compares names as sign-in does, case-sensitively.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0027_unique_enabled_user_names"
down_revision: str | None = "0026_credential_changes"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

logger = logging.getLogger("tralala.migrations")

_SHADOWED = sa.text(
    "SELECT id FROM ("
    " SELECT a.id AS id, ROW_NUMBER() OVER ("
    "  PARTITION BY a.name"
    "  ORDER BY CASE WHEN c.role = 'admin' THEN 0 ELSE 1 END, a.created_at, a.id"
    " ) AS place"
    " FROM actors a LEFT JOIN user_credentials c ON c.actor_id = a.id"
    " WHERE a.type = 'user' AND a.disabled_at IS NULL"
    ") WHERE place > 1"
)
_KEY_ACTORS = sa.text(
    "SELECT actor_id FROM api_credentials WHERE owner_actor_id IN :ids AND revoked_at IS NULL"
).bindparams(sa.bindparam("ids", expanding=True))
_REVOKE_KEYS = sa.text(
    "UPDATE api_credentials SET revoked_at = :now"
    " WHERE owner_actor_id IN :ids AND revoked_at IS NULL"
).bindparams(sa.bindparam("ids", expanding=True))
_REVOKE_SESSIONS = sa.text(
    "UPDATE sessions SET revoked_at = :now WHERE actor_id IN :ids AND revoked_at IS NULL"
).bindparams(sa.bindparam("ids", expanding=True))
_DISABLE = sa.text(
    "UPDATE actors SET disabled_at = :now WHERE id IN :ids AND disabled_at IS NULL"
).bindparams(sa.bindparam("ids", expanding=True))


def _disable_shadowed_accounts() -> None:
    bind = op.get_bind()
    shadowed = [str(row[0]) for row in bind.execute(_SHADOWED)]
    if not shadowed:
        return
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    key_actors = [str(row[0]) for row in bind.execute(_KEY_ACTORS, {"ids": shadowed})]
    bind.execute(_REVOKE_KEYS, {"ids": shadowed, "now": now})
    bind.execute(_REVOKE_SESSIONS, {"ids": shadowed, "now": now})
    bind.execute(_DISABLE, {"ids": shadowed + key_actors, "now": now})
    # The one trace of who was switched off: ids only, never a user name.
    logger.warning(
        "duplicate_user_names_disabled",
        extra={"actor_ids": shadowed, "revoked_key_actors": len(key_actors)},
    )


def upgrade() -> None:
    _disable_shadowed_accounts()
    op.create_index(
        "ux_actors_enabled_user_name",
        "actors",
        ["name"],
        unique=True,
        sqlite_where=sa.text("type = 'user' AND disabled_at IS NULL"),
    )


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
