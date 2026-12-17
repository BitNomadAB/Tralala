"""The discussion threads over SQLAlchemy: finding, listing, opening and changing a thread."""

from __future__ import annotations

from dataclasses import asdict
from typing import Final

from sqlalchemy import text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db import values
from ...db.generated.board import (
    CARDS_COLUMNS,
    DISCUSSION_OUTCOMES_COLUMNS,
    DISCUSSION_ROUNDS_COLUMNS,
    DISCUSSION_THREADS_COLUMNS,
    LOOPS_COLUMNS,
    CardsRow,
    DiscussionOutcomesRow,
    DiscussionRoundsRow,
    DiscussionThreadsRow,
    LoopsRow,
)
from ..discussions import (
    InboxThread,
    MentioningThread,
    MentionReason,
    ThreadReader,
    ThreadState,
)
from .discussions_messages import replies_in_row as _replies
from .discussions_visibility import READABLE as _READABLE
from .discussions_visibility import reading as _reading

_THREADS = sql.column_list(DISCUSSION_THREADS_COLUMNS)
_T_THREADS = sql.column_list(DISCUSSION_THREADS_COLUMNS, "t")
_CARD = "card__"
_LOOP = "loop__"
_ROUND = "round__"
_OUTCOME = "outcome__"


# Whether the thread ``t`` is closed now: closed, or private, neither closed, cancelled nor decided,
# and last active at or before ``:silent_before`` (``discussion_privacy.effective``).
_CLOSED_NOW: Final = (
    "(t.status = 'closed' OR (t.visibility = 'private'"
    " AND t.status NOT IN ('closed', 'cancelled', 'approved', 'vetoed')"
    " AND t.last_activity_at <= :silent_before))"
)

_THREAD = text(
    f"SELECT {_THREADS} FROM discussion_threads"  # noqa: S608 - generated
    " WHERE id = :id AND deleted_at IS NULL"
)
_THREADS_BY_ID_PREFIX = text(
    f"SELECT {_T_THREADS} FROM discussion_threads t"  # noqa: S608 - generated
    f" WHERE substr(t.id, 1, length(:prefix)) = :prefix AND {_READABLE} ORDER BY t.id"
)
# The threads ``newest`` lists and ``count_newest`` counts: one condition, so a count never counts
# a thread the list would not show.
_NEWEST_WHERE: Final = (
    " WHERE (:status IS NULL OR t.status = :status)"
    " AND (:card_id IS NULL OR t.card_id = :card_id)"
    " AND (:board_level IS NULL OR (t.card_id IS NULL) = :board_level)"
    f" AND (:state IS NULL OR {_CLOSED_NOW} = (:state = 'closed'))"
    f" AND {_READABLE}"
)
_NEWEST_THREADS = text(
    f"SELECT {_T_THREADS} FROM discussion_threads t"  # noqa: S608 - generated
    f"{_NEWEST_WHERE} ORDER BY t.last_activity_at DESC LIMIT :limit"
)
_COUNT_NEWEST_THREADS = text(
    f"SELECT COUNT(*) AS total FROM discussion_threads t{_NEWEST_WHERE}"  # noqa: S608 - generated
)
_CHILDREN = text(
    f"SELECT {_T_THREADS} FROM discussion_threads t"  # noqa: S608 - generated
    f" WHERE t.parent_discussion_id = :parent AND {_READABLE} ORDER BY t.created_at, t.id"
)
_ALL_CHILDREN = text(
    f"SELECT {_T_THREADS} FROM discussion_threads t"  # noqa: S608 - generated
    " WHERE t.parent_discussion_id = :parent AND t.deleted_at IS NULL"
    " ORDER BY t.created_at, t.id"
)
# The inbox reads a board's threads in one statement: each joined row under its own prefix, the
# newest round and the newest outcome picked by the same order their single reads use.
_INBOX = text(
    f"SELECT {sql.column_list(DISCUSSION_THREADS_COLUMNS, 't')},"  # noqa: S608 - generated
    f" {sql.column_list(CARDS_COLUMNS, 'c', _CARD)},"
    f" {sql.column_list(LOOPS_COLUMNS, 'l', _LOOP)},"
    f" {sql.column_list(DISCUSSION_ROUNDS_COLUMNS, 'r', _ROUND)},"
    f" {sql.column_list(DISCUSSION_OUTCOMES_COLUMNS, 'o', _OUTCOME)},"
    " (SELECT COUNT(*) FROM discussion_participants p WHERE p.discussion_id = t.id"
    "   AND p.participant_type = 'agent') AS participant_count,"
    " (SELECT COUNT(*) FROM discussion_messages rc WHERE rc.discussion_id = t.id"
    "   AND rc.deleted_at IS NULL AND rc.author_actor_id != t.created_by_actor_id)"
    " AS reply_count,"
    " rm.author_name AS last_reply_name, rm.author_type AS last_reply_type"
    " FROM discussion_threads t"
    " LEFT JOIN cards c ON c.id = t.card_id"
    " LEFT JOIN loops l ON l.id = c.loop_id"
    " LEFT JOIN discussion_rounds r ON r.id = (SELECT lr.id FROM discussion_rounds lr"
    "   WHERE lr.discussion_id = t.id ORDER BY lr.created_at DESC, lr.rowid DESC LIMIT 1)"
    " LEFT JOIN discussion_outcomes o ON o.id = (SELECT lo.id FROM discussion_outcomes lo"
    "   WHERE lo.discussion_id = t.id ORDER BY lo.created_at DESC, lo.rowid DESC LIMIT 1)"
    " LEFT JOIN discussion_messages rm ON rm.id = (SELECT nr.id FROM discussion_messages nr"
    "   WHERE nr.discussion_id = t.id AND nr.deleted_at IS NULL"
    "   AND nr.author_actor_id != t.created_by_actor_id"
    "   ORDER BY nr.created_at DESC, nr.rowid DESC LIMIT 1)"
    f" WHERE t.status != 'cancelled' AND {_READABLE}"
    " ORDER BY t.last_activity_at DESC, t.id LIMIT :limit"
)
# The threads found for a Ticket or a text, in one statement: the CTE gives each thread that is not
# cancelled the first reason that holds (a message that is not deleted points at the Ticket, the
# thread is on it, or the title, the question or a message holds the text), NULL when none does;
# the Ticket a thread is on is joined under its prefix. ``:card_id`` NULL compares as unknown, so
# then only the text is looked for. ``:pattern`` is ``sql.like_contains``'s, escaped with ``\``.
_MENTIONING = text(
    "WITH found AS ("  # noqa: S608 - generated
    f" SELECT {sql.column_list(DISCUSSION_THREADS_COLUMNS, 't')}, CASE"
    "  WHEN EXISTS (SELECT 1 FROM discussion_messages r WHERE r.discussion_id = t.id"
    "   AND r.deleted_at IS NULL AND r.ref_card_id = :card_id) THEN 'refers_to_ticket'"
    "  WHEN t.card_id = :card_id THEN 'on_ticket'"
    "  WHEN t.title LIKE :pattern ESCAPE '\\' OR t.goal LIKE :pattern ESCAPE '\\'"
    "   OR EXISTS (SELECT 1 FROM discussion_messages m WHERE m.discussion_id = t.id"
    "   AND m.deleted_at IS NULL AND m.content LIKE :pattern ESCAPE '\\') THEN 'mentions_text'"
    " END AS reason"
    f" FROM discussion_threads t WHERE t.status != 'cancelled' AND {_READABLE})"
    f" SELECT {sql.column_list(DISCUSSION_THREADS_COLUMNS, 'f')},"
    f" {sql.column_list(CARDS_COLUMNS, 'c', _CARD)}, f.reason"
    " FROM found f LEFT JOIN cards c ON c.id = f.card_id"
    " WHERE f.reason IS NOT NULL ORDER BY f.last_activity_at DESC, f.id LIMIT :limit"
)
_REASONS: Final[dict[str, MentionReason]] = {
    "refers_to_ticket": "refers_to_ticket",
    "on_ticket": "on_ticket",
    "mentions_text": "mentions_text",
}
_ADD_THREAD = text(
    "INSERT INTO discussion_threads (id, card_id, title, goal, mode, status, "
    "created_by_actor_id, created_by_type, created_by_name, max_rounds, origin_comment_id, "
    "escalation_depth, created_at, updated_at, last_activity_at, round_count, run_state, "
    "tokens_used, elapsed_ms, closed_at, closed_by_actor_id, route_json, route_source, "
    "route_changed_at, visibility, parent_discussion_id, closed_by_type, deleted_at, human_goal) "
    "VALUES (:id, :card_id, :title, :goal, :mode, :status, :created_by_actor_id, "
    ":created_by_type, :created_by_name, :max_rounds, :origin_comment_id, :escalation_depth, "
    ":created_at, :updated_at, :last_activity_at, :round_count, :run_state, :tokens_used, "
    ":elapsed_ms, :closed_at, :closed_by_actor_id, :route_json, :route_source, "
    ":route_changed_at, :visibility, :parent_discussion_id, :closed_by_type, :deleted_at, "
    ":human_goal)"
)
_DECIDE = text(
    "UPDATE discussion_threads SET status = :status, updated_at = :now, last_activity_at = :now"
    " WHERE id = :id"
)
_CLOSE = text(
    "UPDATE discussion_threads SET status = 'closed', closed_at = :now,"
    " closed_by_actor_id = :actor, closed_by_type = :by_type, updated_at = :now,"
    " last_activity_at = :now WHERE id = :id"
)
_CLOSE_SILENTLY = text(
    "UPDATE discussion_threads SET status = 'closed', closed_at = :closed_at,"
    " closed_by_actor_id = NULL, closed_by_type = NULL WHERE id = :id"
)
_REOPEN = text(
    "UPDATE discussion_threads SET status = 'discussing', closed_at = NULL,"
    " closed_by_actor_id = NULL, closed_by_type = NULL, updated_at = :now,"
    " last_activity_at = :now WHERE id = :id"
)
_EDIT_THREAD = text(
    "UPDATE discussion_threads SET title = :title, goal = :goal, human_goal = :human_goal,"
    " updated_at = :now WHERE id = :id AND deleted_at IS NULL"
)
_SOFT_DELETE_THREAD = text(
    "UPDATE discussion_threads SET deleted_at = :now, updated_at = :now"
    " WHERE id = :id AND deleted_at IS NULL"
)

_NOTE_MESSAGE = text(
    "UPDATE discussion_threads SET updated_at = :now, last_activity_at = :now,"
    " status = CASE WHEN status = 'open' THEN 'discussing' ELSE status END WHERE id = :id"
)
_SET_RUN_STATE = text(
    "UPDATE discussion_threads SET run_state = :state, updated_at = :now WHERE id = :id"
)
_SET_ROUTE = text(
    "UPDATE discussion_threads SET route_json = :route, route_source = :source,"
    " route_changed_at = :now, updated_at = :now WHERE id = :id"
)
_THREAD_ROUND = text(
    "UPDATE discussion_threads SET round_count = round_count + 1, status = :status,"
    " tokens_used = tokens_used + :tokens, elapsed_ms = elapsed_ms + :elapsed,"
    " updated_at = :now, last_activity_at = :now WHERE id = :id"
)
_SETTLE = text(
    "UPDATE discussion_threads SET run_state = 'idle'"
    " WHERE run_state IN ('running','paused')"
    " AND NOT EXISTS (SELECT 1 FROM discussion_runs r"
    "   WHERE r.discussion_id = discussion_threads.id AND r.status IN ('running','paused'))"
)


def _inbox_thread(row: values.ColumnValues) -> InboxThread:
    """One inbox result row as its rows; a joined row whose ``id`` is NULL was not there."""

    def joined(prefix: str) -> values.ColumnValues | None:
        return None if row[f"{prefix}id"] is None else values.prefixed(row, prefix)

    card, loop, latest, outcome = (joined(p) for p in (_CARD, _LOOP, _ROUND, _OUTCOME))
    return InboxThread(
        thread=DiscussionThreadsRow.from_mapping(row),
        card=None if card is None else CardsRow.from_mapping(card),
        loop=None if loop is None else LoopsRow.from_mapping(loop),
        latest_round=None if latest is None else DiscussionRoundsRow.from_mapping(latest),
        outcome=None if outcome is None else DiscussionOutcomesRow.from_mapping(outcome),
        participant_count=values.integer(row, "participant_count"),
        replies=_replies(row),
    )


def _mentioning_thread(row: values.ColumnValues) -> MentioningThread:
    """One found thread as its rows; the Ticket is ``None`` for a thread on the board."""
    reason = values.text(row, "reason")
    if reason not in _REASONS:
        raise ValueError(f"reason: {reason!r} is not a reason a thread is found for")
    card = None if row[f"{_CARD}id"] is None else values.prefixed(row, _CARD)
    return MentioningThread(
        thread=DiscussionThreadsRow.from_mapping(row),
        card=None if card is None else CardsRow.from_mapping(card),
        reason=_REASONS[reason],
    )


class SqlDiscussionThreadRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def get(self, discussion_id: str) -> DiscussionThreadsRow | None:
        row = self._connection.execute(_THREAD, {"id": discussion_id}).mappings().first()
        return None if row is None else DiscussionThreadsRow.from_mapping(row)

    def by_id_prefix(self, prefix: str, *, reader: ThreadReader) -> list[DiscussionThreadsRow]:
        parameters = {"prefix": prefix, **_reading(reader)}
        result = self._connection.execute(_THREADS_BY_ID_PREFIX, parameters).mappings()
        return [DiscussionThreadsRow.from_mapping(row) for row in result]

    def newest(
        self,
        *,
        status: str | None,
        card_id: str | None,
        limit: int,
        reader: ThreadReader,
        silent_before: str,
        board_level: bool | None = None,
        state: ThreadState | None = None,
    ) -> list[DiscussionThreadsRow]:
        parameters = {
            "status": status or None,
            "card_id": card_id or None,
            "limit": limit,
            "board_level": board_level,
            "state": state,
            "silent_before": silent_before,
            **_reading(reader),
        }
        result = self._connection.execute(_NEWEST_THREADS, parameters)
        return [DiscussionThreadsRow.from_mapping(row) for row in result.mappings()]

    def count_newest(
        self,
        *,
        status: str | None,
        card_id: str | None,
        reader: ThreadReader,
        silent_before: str,
        board_level: bool | None = None,
        state: ThreadState | None = None,
    ) -> int:
        parameters = {
            "status": status or None,
            "card_id": card_id or None,
            "board_level": board_level,
            "state": state,
            "silent_before": silent_before,
            **_reading(reader),
        }
        row = self._connection.execute(_COUNT_NEWEST_THREADS, parameters).mappings().one()
        return values.integer(row, "total")

    def inbox(self, *, limit: int, reader: ThreadReader) -> list[InboxThread]:
        result = self._connection.execute(_INBOX, {"limit": limit, **_reading(reader)})
        return [_inbox_thread(row) for row in result.mappings()]

    def mentioning(
        self, text: str, *, card_id: str | None, limit: int, reader: ThreadReader
    ) -> list[MentioningThread]:
        parameters = {
            "card_id": card_id,
            "pattern": sql.like_contains(text),
            "limit": limit,
            **_reading(reader),
        }
        result = self._connection.execute(_MENTIONING, parameters)
        return [_mentioning_thread(row) for row in result.mappings()]

    def add(self, row: DiscussionThreadsRow) -> None:
        self._connection.execute(_ADD_THREAD, asdict(row))

    def decide(self, discussion_id: str, status: str, *, now: str) -> None:
        self._connection.execute(_DECIDE, {"status": status, "now": now, "id": discussion_id})

    def close(self, discussion_id: str, *, actor_id: str, by_type: str, now: str) -> None:
        parameters = {"now": now, "actor": actor_id, "by_type": by_type, "id": discussion_id}
        self._connection.execute(_CLOSE, parameters)

    def close_silently(self, discussion_id: str, *, closed_at: str) -> None:
        self._connection.execute(_CLOSE_SILENTLY, {"closed_at": closed_at, "id": discussion_id})

    def children(self, parent_id: str, *, reader: ThreadReader) -> list[DiscussionThreadsRow]:
        parameters = {"parent": parent_id, **_reading(reader)}
        result = self._connection.execute(_CHILDREN, parameters).mappings()
        return [DiscussionThreadsRow.from_mapping(row) for row in result]

    def all_children(self, parent_id: str) -> list[DiscussionThreadsRow]:
        result = self._connection.execute(_ALL_CHILDREN, {"parent": parent_id}).mappings()
        return [DiscussionThreadsRow.from_mapping(row) for row in result]

    def edit(
        self,
        discussion_id: str,
        *,
        title: str,
        goal: str,
        human_goal: str | None,
        now: str,
    ) -> None:
        self._connection.execute(
            _EDIT_THREAD,
            {
                "id": discussion_id,
                "title": title,
                "goal": goal,
                "human_goal": human_goal,
                "now": now,
            },
        )

    def soft_delete(self, discussion_id: str, *, now: str) -> None:
        self._connection.execute(_SOFT_DELETE_THREAD, {"id": discussion_id, "now": now})

    def reopen(self, discussion_id: str, *, now: str) -> None:
        self._connection.execute(_REOPEN, {"now": now, "id": discussion_id})

    def note_message(self, discussion_id: str, *, now: str) -> None:
        self._connection.execute(_NOTE_MESSAGE, {"now": now, "id": discussion_id})

    def set_run_state(self, discussion_id: str, run_state: str, *, now: str) -> None:
        self._connection.execute(
            _SET_RUN_STATE, {"state": run_state, "now": now, "id": discussion_id}
        )

    def set_route(self, discussion_id: str, *, route_json: str, source: str, now: str) -> None:
        self._connection.execute(
            _SET_ROUTE, {"route": route_json, "source": source, "now": now, "id": discussion_id}
        )

    def record_round(
        self, discussion_id: str, *, status: str, tokens: int, elapsed_ms: int, now: str
    ) -> None:
        self._connection.execute(
            _THREAD_ROUND,
            {
                "status": status,
                "tokens": tokens,
                "elapsed": elapsed_ms,
                "now": now,
                "id": discussion_id,
            },
        )

    def settle_run_states(self) -> None:
        self._connection.execute(_SETTLE)
