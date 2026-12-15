"""An edited discussion message is marked, and a deleted one's text leaves the event log.

Adds nullable ``edited_at`` to ``discussion_messages``: NULL until the message is edited, then the
time of its latest edit, so every reader sees that the text changed. A message edited before this
revision takes the time of its latest ``discussion.message_updated`` entry in ``activity_log``.

``discussion_events`` keeps every ``message_created`` payload with the message's text, and the
history and the stream's replay give it to anyone who reads the thread. From now on an edit
rewrites that text and a delete removes it, in the edit's own transaction. This revision does the
same for the messages edited or deleted before it: a deleted message's events lose ``content`` and
``human_content`` and say ``deleted`` (with its ``deleted_at``), and a live message's events whose
text differs from the message take its current text. The message rows are not touched: a deleted
message keeps its row, text included, as it did before.

Revision ID: 0035_discussion_message_edits
Revises: 0032_review_column_and_returns
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035_discussion_message_edits"
down_revision: str | None = "0032_review_column_and_returns"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

# The newest logged edit of each message, as ``discussion_editing.edit_message`` logs it.
_EDITED_AT = (
    "UPDATE discussion_messages SET edited_at = ("
    " SELECT MAX(a.timestamp) FROM activity_log a"
    " WHERE a.action = 'discussion.message_updated' AND json_valid(a.changes_json)"
    " AND json_extract(a.changes_json, '$.message_id') = discussion_messages.id)"
    " WHERE edited_at IS NULL AND EXISTS ("
    " SELECT 1 FROM activity_log a"
    " WHERE a.action = 'discussion.message_updated' AND json_valid(a.changes_json)"
    " AND json_extract(a.changes_json, '$.message_id') = discussion_messages.id)"
)

# A deleted message's text leaves every stored event that still holds it.
_FORGET_DELETED = (
    "UPDATE discussion_events SET payload_json = json_set("
    " json_remove(payload_json, '$.content', '$.human_content'),"
    " '$.deleted', json('true'),"
    " '$.deleted_at', (SELECT m.deleted_at FROM discussion_messages m"
    "   WHERE m.id = json_extract(discussion_events.payload_json, '$.message_id')))"
    " WHERE type = 'message_created' AND json_valid(payload_json)"
    " AND (json_type(payload_json, '$.content') IS NOT NULL"
    "   OR json_type(payload_json, '$.human_content') IS NOT NULL)"
    " AND json_extract(payload_json, '$.message_id') IN ("
    "   SELECT id FROM discussion_messages WHERE deleted_at IS NOT NULL)"
)

# A live message's events take its current text where they hold another (it was edited).
_TAKE_CURRENT_TEXT = (
    "UPDATE discussion_events SET payload_json = json_set(payload_json,"
    " '$.content', (SELECT m.content FROM discussion_messages m"
    "   WHERE m.id = json_extract(discussion_events.payload_json, '$.message_id')),"
    " '$.human_content', (SELECT m.human_content FROM discussion_messages m"
    "   WHERE m.id = json_extract(discussion_events.payload_json, '$.message_id')),"
    " '$.edited_at', (SELECT m.edited_at FROM discussion_messages m"
    "   WHERE m.id = json_extract(discussion_events.payload_json, '$.message_id')))"
    " WHERE type = 'message_created' AND json_valid(payload_json) AND EXISTS ("
    " SELECT 1 FROM discussion_messages m"
    " WHERE m.id = json_extract(discussion_events.payload_json, '$.message_id')"
    " AND m.deleted_at IS NULL"
    " AND (m.content IS NOT json_extract(discussion_events.payload_json, '$.content')"
    "   OR m.human_content IS NOT json_extract(discussion_events.payload_json, '$.human_content')))"
)


def upgrade() -> None:
    op.add_column("discussion_messages", sa.Column("edited_at", sa.Text(), nullable=True))
    op.execute(_EDITED_AT)
    op.execute(_FORGET_DELETED)
    op.execute(_TAKE_CURRENT_TEXT)


def downgrade() -> None:
    raise RuntimeError("Downgrades are not supported; restore a backup instead")
