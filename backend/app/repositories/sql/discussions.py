"""The discussion repositories over SQLAlchemy."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Final

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from ...core import sql
from ...db import values
from ...db.generated.board import (
    CARDS_COLUMNS,
    DISCUSSION_MESSAGES_COLUMNS,
    DISCUSSION_OUTCOMES_COLUMNS,
    DISCUSSION_PARTICIPANTS_COLUMNS,
    DISCUSSION_READS_COLUMNS,
    DISCUSSION_ROUNDS_COLUMNS,
    DISCUSSION_RUNS_COLUMNS,
    DISCUSSION_THREADS_COLUMNS,
    DISCUSSION_VOTES_COLUMNS,
    LOOPS_COLUMNS,
    CardsRow,
    DiscussionMessagesRow,
    DiscussionOutcomesRow,
    DiscussionParticipantsRow,
    DiscussionReadsRow,
    DiscussionRoundsRow,
    DiscussionRunsRow,
    DiscussionThreadsRow,
    DiscussionVotesRow,
    LoopsRow,
)
from ..discussions import (
    InboxThread,
    MentioningThread,
    MentionReason,
    NamedVote,
    NoticeThread,
    Replies,
    RouteReach,
    ThreadReader,
    ThreadState,
)

_THREADS = sql.column_list(DISCUSSION_THREADS_COLUMNS)
_T_THREADS = sql.column_list(DISCUSSION_THREADS_COLUMNS, "t")
_MESSAGES = sql.column_list(DISCUSSION_MESSAGES_COLUMNS)
_PARTICIPANTS = sql.column_list(DISCUSSION_PARTICIPANTS_COLUMNS)
_READS = sql.column_list(DISCUSSION_READS_COLUMNS)
_VOTES = sql.column_list(DISCUSSION_VOTES_COLUMNS)
_RUNS = sql.column_list(DISCUSSION_RUNS_COLUMNS)
_ROUNDS = sql.column_list(DISCUSSION_ROUNDS_COLUMNS)
_OUTCOMES = sql.column_list(DISCUSSION_OUTCOMES_COLUMNS)
_CARD = "card__"
_LOOP = "loop__"
_ROUND = "round__"
_OUTCOME = "outcome__"


# --- threads -------------------------------------------------------------------------------------

# Whether the reader reads the thread ``t`` (``ThreadReader.admits``): it is not private, the reader
# reads every private thread (``:everyone``), or the reader (``:reader``) takes part in it. Every
# statement that lists threads ends its condition on ``t`` with it.
_READABLE: Final = (
    "t.deleted_at IS NULL AND (t.visibility != 'private' OR :everyone OR EXISTS (SELECT 1 FROM"
    " discussion_participants rp WHERE rp.discussion_id = t.id AND rp.participant_id = :reader))"
)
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


def _reading(reader: ThreadReader) -> dict[str, object]:
    """The parameters ``_READABLE`` binds for the reader."""
    return {"reader": reader.actor_id, "everyone": reader.everyone}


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


def _replies(row: values.ColumnValues) -> Replies:
    """A result row's ``reply_count``, ``last_reply_name`` and ``last_reply_type``."""
    return Replies(
        count=values.integer(row, "reply_count"),
        last_by_name=values.text_or_none(row, "last_reply_name"),
        last_by_type=values.text_or_none(row, "last_reply_type"),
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


# --- messages ------------------------------------------------------------------------------------

_LIVE = "discussion_id = :id AND deleted_at IS NULL"
_FOR_THREAD = text(
    f"SELECT {_MESSAGES} FROM discussion_messages"  # noqa: S608 - generated
    f" WHERE {_LIVE} ORDER BY created_at"
)
_NEWEST_MESSAGES = text(
    f"SELECT {_MESSAGES} FROM discussion_messages"  # noqa: S608 - generated
    f" WHERE {_LIVE} ORDER BY created_at DESC LIMIT :limit"
)
_COUNT_MESSAGES = text(f"SELECT COUNT(*) FROM discussion_messages WHERE {_LIVE}")  # noqa: S608
# An answer is a role agent's: an agent's message whose author is one of the thread's participants
# of kind ``agent`` (a key writes as an agent too, under its own actor id, and a key or a person may
# take part in a private thread); its entry that says it could not answer (status ``failed``) is
# not an answer.
_AGENT_ANSWERS = text(
    f"SELECT COUNT(*) FROM discussion_messages WHERE {_LIVE} AND author_type = 'agent'"  # noqa: S608
    " AND status != 'failed' AND author_actor_id IN (SELECT p.participant_id"
    " FROM discussion_participants p WHERE p.discussion_id = :id AND p.participant_type = 'agent')"
)
# Each thread's replies in one statement: what anyone but its opener wrote, not deleted, and the
# author of the newest such message. The entry a participant that could not answer leaves (status
# ``failed``) is a message, but no reply.
_REPLIES = text(
    "SELECT t.id AS discussion_id,"
    " (SELECT COUNT(*) FROM discussion_messages rc WHERE rc.discussion_id = t.id"
    "   AND rc.deleted_at IS NULL AND rc.author_actor_id != t.created_by_actor_id"
    "   AND rc.status != 'failed')"
    " AS reply_count,"
    " rm.author_name AS last_reply_name, rm.author_type AS last_reply_type"
    " FROM discussion_threads t"
    " LEFT JOIN discussion_messages rm ON rm.id = (SELECT nr.id FROM discussion_messages nr"
    "   WHERE nr.discussion_id = t.id AND nr.deleted_at IS NULL"
    "   AND nr.author_actor_id != t.created_by_actor_id AND nr.status != 'failed'"
    "   ORDER BY nr.created_at DESC, nr.rowid DESC LIMIT 1)"
    " WHERE t.id IN :ids"
).bindparams(bindparam("ids", expanding=True))
_LAST_DIGEST = text(
    "SELECT content_sha256 FROM discussion_messages"
    " WHERE discussion_id = :id AND author_actor_id = :actor AND deleted_at IS NULL"
    " ORDER BY created_at DESC, rowid DESC LIMIT 1"
)
_BELONGS = text(
    "SELECT 1 FROM discussion_messages WHERE id = :id AND discussion_id = :thread"
    " AND deleted_at IS NULL"
)
_GET_MESSAGE = text(
    f"SELECT {_MESSAGES} FROM discussion_messages"  # noqa: S608 - generated
    " WHERE id = :id AND deleted_at IS NULL"
)
_EDIT_MESSAGE = text(
    "UPDATE discussion_messages SET content = :content, human_content = :human_content,"
    " edited_at = :edited_at WHERE id = :id AND deleted_at IS NULL"
)
_SOFT_DELETE_MESSAGE = text(
    "UPDATE discussion_messages SET deleted_at = :now WHERE id = :id AND deleted_at IS NULL"
)
_ADD_MESSAGE = text(
    "INSERT INTO discussion_messages (id, discussion_id, parent_message_id, author_actor_id, "
    "author_type, author_name, author_role, content, status, model, created_at, deleted_at, "
    "round_number, content_sha256, answer_json, after_closed, ref_card_id, human_content, "
    "edited_at) "
    "VALUES (:id, :discussion_id, :parent_message_id, :author_actor_id, :author_type, "
    ":author_name, :author_role, :content, :status, :model, :created_at, :deleted_at, "
    ":round_number, :content_sha256, :answer_json, :after_closed, :ref_card_id, :human_content, "
    ":edited_at)"
)


class SqlDiscussionMessageRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def get(self, message_id: str) -> DiscussionMessagesRow | None:
        row = self._connection.execute(_GET_MESSAGE, {"id": message_id}).mappings().first()
        return None if row is None else DiscussionMessagesRow.from_mapping(row)

    def for_thread(self, discussion_id: str) -> list[DiscussionMessagesRow]:
        result = self._connection.execute(_FOR_THREAD, {"id": discussion_id}).mappings()
        return [DiscussionMessagesRow.from_mapping(row) for row in result]

    def newest(self, discussion_id: str, *, limit: int) -> list[DiscussionMessagesRow]:
        parameters = {"id": discussion_id, "limit": limit}
        result = self._connection.execute(_NEWEST_MESSAGES, parameters).mappings()
        return [DiscussionMessagesRow.from_mapping(row) for row in result]

    def count(self, discussion_id: str) -> int:
        return int(self._connection.execute(_COUNT_MESSAGES, {"id": discussion_id}).scalar_one())

    def agent_answers(self, discussion_id: str) -> int:
        return int(self._connection.execute(_AGENT_ANSWERS, {"id": discussion_id}).scalar_one())

    def replies(self, discussion_ids: Sequence[str]) -> dict[str, Replies]:
        if not discussion_ids:
            return {}
        result = self._connection.execute(_REPLIES, {"ids": list(discussion_ids)}).mappings()
        return {values.text(row, "discussion_id"): _replies(row) for row in result}

    def last_digest(self, discussion_id: str, author_actor_id: str) -> str | None:
        parameters = {"id": discussion_id, "actor": author_actor_id}
        row = self._connection.execute(_LAST_DIGEST, parameters).mappings().first()
        return None if row is None else values.text_or_none(row, "content_sha256")

    def belongs(self, message_id: str, discussion_id: str) -> bool:
        parameters = {"id": message_id, "thread": discussion_id}
        return self._connection.execute(_BELONGS, parameters).first() is not None

    def add(self, row: DiscussionMessagesRow) -> None:
        self._connection.execute(_ADD_MESSAGE, asdict(row))

    def edit(
        self, message_id: str, *, content: str, human_content: str | None, edited_at: str
    ) -> None:
        self._connection.execute(
            _EDIT_MESSAGE,
            {
                "id": message_id,
                "content": content,
                "human_content": human_content,
                "edited_at": edited_at,
            },
        )

    def soft_delete(self, message_id: str, *, now: str) -> None:
        self._connection.execute(_SOFT_DELETE_MESSAGE, {"id": message_id, "now": now})


# --- read markers --------------------------------------------------------------------------------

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


# --- participants and votes ----------------------------------------------------------------------

_PARTICIPANTS_OF = text(
    f"SELECT {_PARTICIPANTS} FROM discussion_participants"  # noqa: S608 - generated
    " WHERE discussion_id = :id AND participant_type = 'agent' ORDER BY joined_at"
)
_MEMBERS_OF = text(
    f"SELECT {_PARTICIPANTS} FROM discussion_participants"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY joined_at, rowid"
)
_COUNT_PARTICIPANTS = text(
    "SELECT COUNT(*) FROM discussion_participants WHERE discussion_id = :id"
    " AND participant_type = 'agent'"
)
_ADD_PARTICIPANT = text(
    "INSERT INTO discussion_participants (id, discussion_id, participant_id, participant_type, "
    "display_name, role_template_id, role_template_name, role_template_updated_at, role_source,"
    " system_prompt, system_prompt_sha256, snapshot_at, joined_at) VALUES (:id, :discussion_id,"
    " :participant_id, :participant_type, :display_name, :role_template_id, "
    ":role_template_name, :role_template_updated_at, :role_source, :system_prompt, "
    ":system_prompt_sha256, :snapshot_at, :joined_at)"
)
_NAMED_VOTES = text(
    "SELECT v.participant_id, p.display_name, v.position, v.justification, v.round_number,"
    " v.created_at FROM discussion_votes v"
    " LEFT JOIN discussion_participants p ON p.participant_id = v.participant_id"
    " WHERE v.discussion_id = :id ORDER BY v.created_at, v.rowid"
)
_LATEST_POSITION = text(
    "SELECT position FROM discussion_votes WHERE discussion_id = :id"
    " AND participant_id = :participant ORDER BY round_number DESC, rowid DESC LIMIT 1"
)
_VOTES_NEWEST_FIRST = text(
    f"SELECT {_VOTES} FROM discussion_votes"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY rowid DESC"
)
_ADD_VOTE = text(
    "INSERT INTO discussion_votes (id, discussion_id, participant_id, position, justification, "
    "created_at, round_number) VALUES (:id, :discussion_id, :participant_id, :position, "
    ":justification, :created_at, :round_number)"
)


class SqlDiscussionParticipantRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def for_thread(self, discussion_id: str) -> list[DiscussionParticipantsRow]:
        result = self._connection.execute(_PARTICIPANTS_OF, {"id": discussion_id}).mappings()
        return [DiscussionParticipantsRow.from_mapping(row) for row in result]

    def count(self, discussion_id: str) -> int:
        result = self._connection.execute(_COUNT_PARTICIPANTS, {"id": discussion_id})
        return int(result.scalar_one())

    def members(self, discussion_id: str) -> list[DiscussionParticipantsRow]:
        result = self._connection.execute(_MEMBERS_OF, {"id": discussion_id}).mappings()
        return [DiscussionParticipantsRow.from_mapping(row) for row in result]

    def add(self, row: DiscussionParticipantsRow) -> None:
        self._connection.execute(_ADD_PARTICIPANT, asdict(row))


class SqlDiscussionVoteRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def with_names(self, discussion_id: str) -> list[NamedVote]:
        result = self._connection.execute(_NAMED_VOTES, {"id": discussion_id}).mappings()
        return [
            {
                "participant_id": values.text(row, "participant_id"),
                "display_name": values.text_or_none(row, "display_name"),
                "position": values.text(row, "position"),
                "justification": values.text(row, "justification"),
                "round_number": values.integer(row, "round_number"),
                "created_at": values.text(row, "created_at"),
            }
            for row in result
        ]

    def latest_position(self, discussion_id: str, participant_id: str) -> str | None:
        parameters = {"id": discussion_id, "participant": participant_id}
        row = self._connection.execute(_LATEST_POSITION, parameters).mappings().first()
        return None if row is None else values.text(row, "position")

    def newest_first(self, discussion_id: str) -> list[DiscussionVotesRow]:
        result = self._connection.execute(_VOTES_NEWEST_FIRST, {"id": discussion_id}).mappings()
        return [DiscussionVotesRow.from_mapping(row) for row in result]

    def add(self, row: DiscussionVotesRow) -> None:
        self._connection.execute(_ADD_VOTE, asdict(row))


# --- runs, rounds, outcomes ----------------------------------------------------------------------

_RUN = text(f"SELECT {_RUNS} FROM discussion_runs WHERE id = :id")  # noqa: S608 - generated
_RECENT_RUNS = text(
    f"SELECT {_RUNS} FROM discussion_runs"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY created_at DESC LIMIT :limit"
)
_ACTIVE_RUN = text(
    f"SELECT {_RUNS} FROM discussion_runs"  # noqa: S608 - generated
    " WHERE discussion_id = :id AND status IN ('running','paused')"
    " ORDER BY created_at DESC LIMIT 1"
)
_ADD_RUN = text(
    "INSERT INTO discussion_runs (id, discussion_id, status, autonomy, rounds_requested, "
    "rounds_completed, token_budget, tokens_used, time_budget_seconds, elapsed_ms, stop_reason,"
    " error, started_by_actor_id, started_by_type, started_by_name, created_at, started_at, "
    "finished_at) VALUES (:id, :discussion_id, :status, :autonomy, :rounds_requested, "
    ":rounds_completed, :token_budget, :tokens_used, :time_budget_seconds, :elapsed_ms, "
    ":stop_reason, :error, :started_by_actor_id, :started_by_type, :started_by_name, "
    ":created_at, :started_at, :finished_at)"
)
_PAUSE = text(
    "UPDATE discussion_runs SET status = 'paused', stop_reason = :reason"
    " WHERE id = :id AND status = 'running'"
)
_RESUME = text("UPDATE discussion_runs SET status = 'running', stop_reason = NULL WHERE id = :id")
_END = text(
    "UPDATE discussion_runs SET status = :status, stop_reason = :reason, error = :error,"
    " finished_at = :now WHERE id = :id AND status IN ('running','paused')"
)
_STOP = text(
    "UPDATE discussion_runs SET status = 'stopped', stop_reason = 'human_stop',"
    " finished_at = :now WHERE id = :id AND status IN ('running','paused')"
)
_FAIL = text(
    "UPDATE discussion_runs SET status = 'failed', stop_reason = 'error', error = :error,"
    " finished_at = :now WHERE id = :id AND status IN ('running','paused')"
)
_FAIL_INTERRUPTED = text(
    "UPDATE discussion_runs SET status = 'failed', stop_reason = 'process_restart',"
    " error = 'process_restart', finished_at = :now WHERE status IN ('running','paused')"
)
_RUN_ROUND = text(
    "UPDATE discussion_runs SET rounds_completed = :round, elapsed_ms = elapsed_ms + :elapsed"
    " WHERE id = :id"
)
_ADD_TOKENS = text("UPDATE discussion_runs SET tokens_used = tokens_used + :tokens WHERE id = :id")
_ROUNDS_OF = text(
    f"SELECT {_ROUNDS} FROM discussion_rounds"  # noqa: S608 - generated
    " WHERE run_id = :id ORDER BY round_number"
)
_LAST_ROUND = text(
    f"SELECT {_ROUNDS} FROM discussion_rounds"  # noqa: S608 - generated
    " WHERE run_id = :id ORDER BY round_number DESC LIMIT 1"
)
_NEWEST_ROUND = text(
    f"SELECT {_ROUNDS} FROM discussion_rounds"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY created_at DESC, rowid DESC LIMIT 1"
)
_NEWEST_ROUNDS = text(
    f"SELECT {_ROUNDS} FROM discussion_rounds r"  # noqa: S608 - generated
    " WHERE r.discussion_id IN :ids AND r.id = (SELECT n.id FROM discussion_rounds n"
    "   WHERE n.discussion_id = r.discussion_id ORDER BY n.created_at DESC, n.rowid DESC LIMIT 1)"
).bindparams(bindparam("ids", expanding=True))
_ADD_ROUND = text(
    "INSERT INTO discussion_rounds (id, discussion_id, run_id, round_number, status, answers, "
    "failures, repeats, tokens_used, elapsed_ms, created_at, finished_at, synthesis_json) VALUES "
    "(:id, :discussion_id, :run_id, :round_number, :status, :answers, :failures, :repeats, "
    ":tokens_used, :elapsed_ms, :created_at, :finished_at, :synthesis_json)"
)
_NEWEST_OUTCOME = text(
    f"SELECT {_OUTCOMES} FROM discussion_outcomes"  # noqa: S608 - generated
    " WHERE discussion_id = :id ORDER BY created_at DESC, rowid DESC LIMIT 1"
)
_ADD_OUTCOME = text(
    "INSERT INTO discussion_outcomes (id, discussion_id, summary, payload_json, created_at)"
    " VALUES (:id, :discussion_id, :summary, :payload_json, :created_at)"
)


class SqlDiscussionRunRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def get(self, run_id: str) -> DiscussionRunsRow | None:
        row = self._connection.execute(_RUN, {"id": run_id}).mappings().first()
        return None if row is None else DiscussionRunsRow.from_mapping(row)

    def recent(self, discussion_id: str, *, limit: int) -> list[DiscussionRunsRow]:
        parameters = {"id": discussion_id, "limit": limit}
        result = self._connection.execute(_RECENT_RUNS, parameters).mappings()
        return [DiscussionRunsRow.from_mapping(row) for row in result]

    def active(self, discussion_id: str) -> DiscussionRunsRow | None:
        row = self._connection.execute(_ACTIVE_RUN, {"id": discussion_id}).mappings().first()
        return None if row is None else DiscussionRunsRow.from_mapping(row)

    def add(self, row: DiscussionRunsRow) -> None:
        self._connection.execute(_ADD_RUN, asdict(row))

    def pause(self, run_id: str, reason: str | None) -> None:
        self._connection.execute(_PAUSE, {"reason": reason, "id": run_id})

    def resume(self, run_id: str) -> None:
        self._connection.execute(_RESUME, {"id": run_id})

    def end(
        self, run_id: str, *, status: str, reason: str | None, now: str, error: str | None = None
    ) -> None:
        parameters = {
            "status": status,
            "reason": reason,
            "error": error,
            "now": now,
            "id": run_id,
        }
        self._connection.execute(_END, parameters)

    def stop(self, run_id: str, *, now: str) -> None:
        self._connection.execute(_STOP, {"now": now, "id": run_id})

    def fail(self, run_id: str, *, error: str, now: str) -> None:
        self._connection.execute(_FAIL, {"error": error, "now": now, "id": run_id})

    def fail_interrupted(self, *, now: str) -> int:
        return int(self._connection.execute(_FAIL_INTERRUPTED, {"now": now}).rowcount or 0)

    def record_round(self, run_id: str, *, round_number: int, elapsed_ms: int) -> None:
        parameters = {"round": round_number, "elapsed": elapsed_ms, "id": run_id}
        self._connection.execute(_RUN_ROUND, parameters)

    def add_tokens(self, run_id: str, tokens: int) -> None:
        self._connection.execute(_ADD_TOKENS, {"tokens": tokens, "id": run_id})


class SqlDiscussionRoundRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def for_run(self, run_id: str) -> list[DiscussionRoundsRow]:
        result = self._connection.execute(_ROUNDS_OF, {"id": run_id}).mappings()
        return [DiscussionRoundsRow.from_mapping(row) for row in result]

    def last_for_run(self, run_id: str) -> DiscussionRoundsRow | None:
        row = self._connection.execute(_LAST_ROUND, {"id": run_id}).mappings().first()
        return None if row is None else DiscussionRoundsRow.from_mapping(row)

    def newest_for_thread(self, discussion_id: str) -> DiscussionRoundsRow | None:
        row = self._connection.execute(_NEWEST_ROUND, {"id": discussion_id}).mappings().first()
        return None if row is None else DiscussionRoundsRow.from_mapping(row)

    def newest_for_threads(self, discussion_ids: Sequence[str]) -> dict[str, DiscussionRoundsRow]:
        if not discussion_ids:
            return {}
        parameters = {"ids": list(discussion_ids)}
        result = self._connection.execute(_NEWEST_ROUNDS, parameters).mappings()
        rows = [DiscussionRoundsRow.from_mapping(row) for row in result]
        return {row.discussion_id: row for row in rows}

    def add(self, row: DiscussionRoundsRow) -> None:
        self._connection.execute(_ADD_ROUND, asdict(row))


class SqlDiscussionOutcomeRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def newest(self, discussion_id: str) -> DiscussionOutcomesRow | None:
        row = self._connection.execute(_NEWEST_OUTCOME, {"id": discussion_id}).mappings().first()
        return None if row is None else DiscussionOutcomesRow.from_mapping(row)

    def add(self, row: DiscussionOutcomesRow) -> None:
        self._connection.execute(_ADD_OUTCOME, asdict(row))
