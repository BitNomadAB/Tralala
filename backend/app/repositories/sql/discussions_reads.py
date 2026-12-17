"""What a reader has read of the discussions, and the threads that wait for the reader, over
SQLAlchemy."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db import values
from ...db.generated.board import (
    DISCUSSION_READS_COLUMNS,
    DISCUSSION_THREADS_COLUMNS,
    DiscussionReadsRow,
    DiscussionThreadsRow,
)
from ..discussions import (
    NoticeThread,
    RouteReach,
    ThreadReader,
)
from .discussions_visibility import READABLE as _READABLE
from .discussions_visibility import reading as _reading

_THREADS = sql.column_list(DISCUSSION_THREADS_COLUMNS)
_READS = sql.column_list(DISCUSSION_READS_COLUMNS)

_READ = text(
    f"SELECT {_READS} FROM discussion_reads"  # noqa: S608 - generated
    " WHERE discussion_id = :id AND actor_id = :actor"
)
# The marker names the thread's newest message (by rowid, the order the messages were written in),
# taken in the transaction that writes it, so what was there when the actor read is read and
# anything written later is new, in the same second too.
_MARK_READ = text(
    "INSERT INTO discussion_reads (discussion_id, actor_id, last_read_at, last_read_message_id)"
    " VALUES (:id, :actor, :now, (SELECT k.id FROM discussion_messages k"
    "   WHERE k.discussion_id = :id ORDER BY k.rowid DESC LIMIT 1))"
    " ON CONFLICT(discussion_id, actor_id) DO UPDATE SET last_read_at = excluded.last_read_at,"
    " last_read_message_id = excluded.last_read_message_id"
)
# A thread is unread for the actor when someone else wrote a message in it, not deleted, after the
# newest message the actor's marker names (every message when it names none), or when the actor
# has no marker for it at all.
_UNREAD = text(
    "SELECT DISTINCT m.discussion_id FROM discussion_messages m"
    " LEFT JOIN discussion_reads r ON r.discussion_id = m.discussion_id AND r.actor_id = :actor"
    " WHERE m.discussion_id IN :ids AND m.deleted_at IS NULL AND m.author_actor_id != :actor"
    " AND (r.last_read_message_id IS NULL"
    "   OR m.rowid > (SELECT k.rowid FROM discussion_messages k"
    "     WHERE k.id = r.last_read_message_id))"
).bindparams(bindparam("ids", expanding=True))
# What may wait for the actor, in one statement over the board's threads (one row each; who opened
# one has no index, so they are scanned). The candidates are the threads the actor opened or wrote
# in (``ix_discussion_messages_thread``), those with a run the actor started that failed
# (``ix_discussion_runs_status``), and the open questions: threads on the board in a status that
# still takes answers for which the actor holds no marker (``ix_discussion_reads_actor``). Each
# candidate carries its marker (the reads' key), whether the actor is involved, the
# ``after_closed`` of the newest message by someone else after the marker (NULL when there is
# none) and whether a run the actor started failed after the marker; only the rows with a reason
# are kept. A global thread's route (``route_json``, ``{"boards": [{"id", "name"}], ...}``) narrows
# its open question: one whose route names a board of ``:live`` (``route_valid``) is kept only when
# it names one of ``:worked`` (``routed_here``). A route that cannot be read, or an entry that is
# not an object, names nothing, as ``discussion_routes.read_route`` reads it. A private thread is
# a candidate only when the reader reads it (``_READABLE``), and is an open question only for its
# participants (``participant``), whatever its route says; a participant that did not open it
# (``opened``) is also kept when someone else wrote in it after its marker, and without a marker
# while the thread is in a status that still takes answers.
# The board ids a thread's route names: the source and condition of a correlated subquery over
# ``t`` (``SELECT 1 FROM`` before it), which a caller ends with ``IN :list``.
_ROUTED_BOARDS: Final = (
    "json_each(CASE WHEN json_valid(t.route_json) THEN t.route_json ELSE '{}' END, '$.boards') rb"
    " WHERE (CASE WHEN rb.type = 'object' THEN json_extract(rb.value, '$.id') END)"
)
_NOTICES = text(
    "WITH facts AS ("  # noqa: S608 - generated
    f" SELECT {sql.column_list(DISCUSSION_THREADS_COLUMNS, 't')},"
    " r.last_read_at AS marker,"
    " (t.created_by_actor_id = :actor OR EXISTS (SELECT 1 FROM discussion_messages w"
    "   WHERE w.discussion_id = t.id AND w.author_actor_id = :actor)) AS involved,"
    " (SELECT n.after_closed FROM discussion_messages n"
    "   WHERE n.discussion_id = t.id AND n.deleted_at IS NULL AND n.author_actor_id != :actor"
    "   AND (r.last_read_message_id IS NULL"
    "     OR n.rowid > (SELECT k.rowid FROM discussion_messages k"
    "       WHERE k.id = r.last_read_message_id))"
    "   ORDER BY n.created_at DESC, n.rowid DESC LIMIT 1) AS news_after_closed,"
    " EXISTS (SELECT 1 FROM discussion_runs f"
    "   WHERE f.discussion_id = t.id AND f.started_by_actor_id = :actor AND f.status = 'failed'"
    "   AND (r.last_read_at IS NULL OR COALESCE(f.finished_at, f.created_at) > r.last_read_at))"
    " AS run_failed,"
    f" EXISTS (SELECT 1 FROM {_ROUTED_BOARDS} IN :live) AS route_valid,"
    f" EXISTS (SELECT 1 FROM {_ROUTED_BOARDS} IN :worked) AS routed_here,"
    " EXISTS (SELECT 1 FROM discussion_participants pp"
    "   WHERE pp.discussion_id = t.id AND pp.participant_id = :actor) AS participant,"
    " (t.created_by_actor_id = :actor) AS opened"
    " FROM discussion_threads t"
    " LEFT JOIN discussion_reads r ON r.discussion_id = t.id AND r.actor_id = :actor"
    f" WHERE {_READABLE} AND (t.created_by_actor_id = :actor"
    " OR EXISTS (SELECT 1 FROM discussion_messages m"
    "   WHERE m.discussion_id = t.id AND m.author_actor_id = :actor)"
    " OR t.id IN (SELECT u.discussion_id FROM discussion_runs u"
    "   WHERE u.status = 'failed' AND u.started_by_actor_id = :actor)"
    " OR (t.visibility = 'private' AND t.id IN (SELECT q.discussion_id"
    "   FROM discussion_participants q WHERE q.participant_id = :actor))"
    " OR (t.card_id IS NULL AND t.status NOT IN ('closed', 'cancelled', 'approved', 'vetoed')"
    "   AND t.id NOT IN (SELECT o.discussion_id FROM discussion_reads o"
    "     WHERE o.actor_id = :actor)))"
    f") SELECT {_THREADS}, marker, involved, news_after_closed, run_failed, route_valid,"
    " routed_here, participant, opened FROM facts"
    " WHERE (involved AND news_after_closed IS NOT NULL) OR run_failed"
    " OR (visibility = 'private' AND participant AND NOT opened"
    "   AND news_after_closed IS NOT NULL AND (marker IS NOT NULL"
    "     OR status NOT IN ('closed', 'cancelled', 'approved', 'vetoed')))"
    " OR (card_id IS NULL AND status NOT IN ('closed', 'cancelled', 'approved', 'vetoed')"
    "   AND NOT involved AND marker IS NULL AND CASE WHEN visibility = 'private'"
    "   THEN participant ELSE (routed_here OR NOT route_valid) END)"
    " ORDER BY last_activity_at DESC, id LIMIT :limit"
).bindparams(bindparam("live", expanding=True), bindparam("worked", expanding=True))


def _notice_thread(row: values.ColumnValues) -> NoticeThread:
    after_closed = values.integer_or_none(row, "news_after_closed")
    return NoticeThread(
        thread=DiscussionThreadsRow.from_mapping(row),
        involved=values.flag(row, "involved"),
        marked=values.text_or_none(row, "marker") is not None,
        news=after_closed is not None,
        news_after_closed=bool(after_closed),
        run_failed=values.flag(row, "run_failed"),
        route_valid=values.flag(row, "route_valid"),
        routed_here=values.flag(row, "routed_here"),
        participant=values.flag(row, "participant"),
        opened=values.flag(row, "opened"),
    )


class SqlDiscussionReadRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def get(self, discussion_id: str, actor_id: str) -> DiscussionReadsRow | None:
        parameters = {"id": discussion_id, "actor": actor_id}
        row = self._connection.execute(_READ, parameters).mappings().first()
        return None if row is None else DiscussionReadsRow.from_mapping(row)

    def mark(self, discussion_id: str, actor_id: str, *, now: str) -> None:
        parameters = {"id": discussion_id, "actor": actor_id, "now": now}
        self._connection.execute(_MARK_READ, parameters)

    def unread_ids(self, actor_id: str, discussion_ids: Sequence[str]) -> set[str]:
        if not discussion_ids:
            return set()
        parameters = {"actor": actor_id, "ids": list(discussion_ids)}
        result = self._connection.execute(_UNREAD, parameters).mappings()
        return {values.text(row, "discussion_id") for row in result}

    def notices(
        self, reader: ThreadReader, *, limit: int, reach: RouteReach
    ) -> list[NoticeThread]:
        parameters = {
            "actor": reader.actor_id,
            "limit": limit,
            "live": sorted(reach.live),
            "worked": sorted(reach.worked),
            **_reading(reader),
        }
        result = self._connection.execute(_NOTICES, parameters)
        return [_notice_thread(row) for row in result.mappings()]
