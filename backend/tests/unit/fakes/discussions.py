"""In-memory discussion repositories over a ``BoardState``: the rows a test sets up and the
services change. List order stands in for SQLite's rowid order."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, TypeIs

from pydantic import JsonValue

from app.db.generated.board import (
    CommentMentionJobsRow,
    DiscussionMessagesRow,
    DiscussionOutcomesRow,
    DiscussionParticipantsRow,
    DiscussionReadsRow,
    DiscussionRoundsRow,
    DiscussionRunsRow,
    DiscussionThreadsRow,
    DiscussionVotesRow,
)
from app.repositories.discussions import (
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
from tests.unit.fakes.registry import ConstraintError, nocase

if TYPE_CHECKING:
    from tests.unit.fakes.board import BoardState

ACTIVE = ("running", "paused")
# A thread on the board in one of these is no open question any more.
OPEN_QUESTION_ENDS = frozenset({"closed", "cancelled", "approved", "vetoed"})


def _is_object(value: JsonValue) -> TypeIs[dict[str, JsonValue]]:
    return isinstance(value, dict)


def routed_board_ids(route_json: str) -> list[JsonValue]:
    """The SQL's ``json_each(route_json, '$.boards')``: the ``id`` of each entry that is an
    object; nothing for a route that is not valid JSON, has no ``boards`` or holds a scalar."""
    try:
        payload: JsonValue = json.loads(route_json)
    except ValueError:
        return []
    boards = payload.get("boards") if _is_object(payload) else None
    if _is_object(boards):
        entries: list[JsonValue] = list(boards.values())
    elif isinstance(boards, list):
        entries = boards
    else:
        return []
    return [entry.get("id") for entry in entries if _is_object(entry)]


def reads(state: BoardState, reader: ThreadReader, thread: DiscussionThreadsRow) -> bool:
    """The SQL's ``_READABLE``: live (not deleted) and admitted for the reader."""
    if thread.deleted_at is not None:
        return False
    members = {p.participant_id for p in state.participants if p.discussion_id == thread.id}
    return reader.admits(thread, members)


def closed_now(thread: DiscussionThreadsRow, silent_before: str) -> bool:
    """The SQL's ``_CLOSED_NOW``: closed, or private, not finished and silent since
    ``silent_before``."""
    return thread.status == "closed" or (
        thread.visibility == "private"
        and thread.status not in OPEN_QUESTION_ENDS
        and thread.last_activity_at <= silent_before
    )


def replies_in(state: BoardState, thread: DiscussionThreadsRow) -> Replies:
    """The SQL's replies of one thread: the messages that are not deleted, not the opener's and
    not a participant's ``failed`` entry, and the author of the newest by ``created_at``, then by
    insertion order (SQLite's rowid)."""
    mine = [
        (row.created_at, position, row)
        for position, row in enumerate(state.discussion_messages)
        if row.discussion_id == thread.id
        and row.deleted_at is None
        and row.author_actor_id != thread.created_by_actor_id
        and row.status != "failed"
    ]
    if not mine:
        return Replies(count=0, last_by_name=None, last_by_type=None)
    newest = max(mine, key=lambda entry: (entry[0], entry[1]))[2]
    return Replies(
        count=len(mine), last_by_name=newest.author_name, last_by_type=newest.author_type
    )


def _newest(
    state: BoardState,
    status: str | None,
    card_id: str | None,
    reader: ThreadReader,
    silent_before: str,
    board_level: bool | None,
    thread_state: ThreadState | None,
) -> list[DiscussionThreadsRow]:
    """The threads ``newest`` and ``count_newest`` find: the one condition of both statements."""
    return [
        row
        for row in state.discussions.values()
        if (not status or row.status == status)
        and (not card_id or row.card_id == card_id)
        and (board_level is None or (row.card_id is None) == board_level)
        and (thread_state is None or closed_now(row, silent_before) == (thread_state == "closed"))
        and reads(state, reader, row)
    ]


class FakeDiscussionThreadRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, discussion_id: str) -> DiscussionThreadsRow | None:
        row = self._state.discussions.get(discussion_id)
        return None if row is None or row.deleted_at is not None else row

    def by_id_prefix(self, prefix: str, *, reader: ThreadReader) -> list[DiscussionThreadsRow]:
        found = (
            row
            for row in self._state.discussions.values()
            if row.id.startswith(prefix) and reads(self._state, reader, row)
        )
        return sorted(found, key=lambda row: row.id)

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
        rows = _newest(self._state, status, card_id, reader, silent_before, board_level, state)
        return sorted(rows, key=lambda row: row.last_activity_at, reverse=True)[:limit]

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
        return len(_newest(self._state, status, card_id, reader, silent_before, board_level, state))

    def inbox(self, *, limit: int, reader: ThreadReader) -> list[InboxThread]:
        rounds = FakeDiscussionRoundRepository(self._state)
        outcomes = FakeDiscussionOutcomeRepository(self._state)
        rows = sorted(
            (
                row
                for row in self._state.discussions.values()
                if row.status != "cancelled" and reads(self._state, reader, row)
            ),
            key=lambda row: row.id,
        )
        rows.sort(key=lambda row: row.last_activity_at, reverse=True)
        entries: list[InboxThread] = []
        for row in rows[:limit]:
            card = self._state.cards.get(row.card_id) if row.card_id is not None else None
            loop = (
                self._state.loops.get(card.loop_id)
                if card is not None
                else None
            )
            entries.append(
                InboxThread(
                    thread=row,
                    card=card,
                    loop=loop,
                    latest_round=rounds.newest_for_thread(row.id),
                    outcome=outcomes.newest(row.id),
                    participant_count=sum(
                        1
                        for p in self._state.participants
                        if p.discussion_id == row.id and p.participant_type == "agent"
                    ),
                    replies=replies_in(self._state, row),
                )
            )
        return entries

    def _reason(
        self, thread: DiscussionThreadsRow, needle: str, card_id: str | None
    ) -> MentionReason | None:
        live = [
            message
            for message in self._state.discussion_messages
            if message.discussion_id == thread.id and message.deleted_at is None
        ]
        if card_id is not None and any(message.ref_card_id == card_id for message in live):
            return "refers_to_ticket"
        if card_id is not None and thread.card_id == card_id:
            return "on_ticket"
        texts = [thread.title, thread.goal, *(message.content for message in live)]
        if any(needle in nocase(text) for text in texts):
            return "mentions_text"
        return None

    def mentioning(
        self, text: str, *, card_id: str | None, limit: int, reader: ThreadReader
    ) -> list[MentioningThread]:
        needle = nocase(text)
        found: list[MentioningThread] = []
        for thread in self._state.discussions.values():
            if thread.status == "cancelled" or not reads(self._state, reader, thread):
                continue
            reason = self._reason(thread, needle, card_id)
            if reason is None:
                continue
            card = self._state.cards.get(thread.card_id) if thread.card_id is not None else None
            found.append(MentioningThread(thread=thread, card=card, reason=reason))
        found.sort(key=lambda entry: entry.thread.id)
        found.sort(key=lambda entry: entry.thread.last_activity_at, reverse=True)
        return found[:limit]

    def add(self, row: DiscussionThreadsRow) -> None:
        if row.id in self._state.discussions:
            raise ConstraintError(f"discussion_threads.id {row.id} exists")
        if row.card_id is not None and row.card_id not in self._state.cards:
            raise ConstraintError("FOREIGN KEY constraint failed")
        parent = row.parent_discussion_id
        if parent is not None and parent not in self._state.discussions:
            raise ConstraintError("FOREIGN KEY constraint failed")
        if row.visibility not in ("open", "private"):
            raise ConstraintError("CHECK constraint failed: ck_discussion_visibility")
        self._state.discussions[row.id] = row

    def decide(self, discussion_id: str, status: str, *, now: str) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None:
            self._state.discussions[discussion_id] = row.__replace__(
                status=status, updated_at=now, last_activity_at=now
            )

    def close(self, discussion_id: str, *, actor_id: str, by_type: str, now: str) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None:
            self._state.discussions[discussion_id] = row.__replace__(
                status="closed",
                closed_at=now,
                closed_by_actor_id=actor_id,
                closed_by_type=by_type,
                updated_at=now,
                last_activity_at=now,
            )

    def close_silently(self, discussion_id: str, *, closed_at: str) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None:
            self._state.discussions[discussion_id] = row.__replace__(
                status="closed", closed_at=closed_at, closed_by_actor_id=None, closed_by_type=None
            )

    def children(self, parent_id: str, *, reader: ThreadReader) -> list[DiscussionThreadsRow]:
        rows = [
            row
            for row in self._state.discussions.values()
            if row.parent_discussion_id == parent_id and reads(self._state, reader, row)
        ]
        return sorted(rows, key=lambda row: (row.created_at, row.id))

    def all_children(self, parent_id: str) -> list[DiscussionThreadsRow]:
        rows = [
            row
            for row in self._state.discussions.values()
            if row.parent_discussion_id == parent_id and row.deleted_at is None
        ]
        return sorted(rows, key=lambda row: (row.created_at, row.id))

    def edit(
        self,
        discussion_id: str,
        *,
        title: str,
        goal: str,
        human_goal: str | None,
        now: str,
    ) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None and row.deleted_at is None:
            self._state.discussions[discussion_id] = row.__replace__(
                title=title, goal=goal, human_goal=human_goal, updated_at=now
            )

    def soft_delete(self, discussion_id: str, *, now: str) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None and row.deleted_at is None:
            self._state.discussions[discussion_id] = row.__replace__(
                deleted_at=now, updated_at=now
            )

    def reopen(self, discussion_id: str, *, now: str) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None:
            self._state.discussions[discussion_id] = row.__replace__(
                status="discussing",
                closed_at=None,
                closed_by_actor_id=None,
                closed_by_type=None,
                updated_at=now,
                last_activity_at=now,
            )

    def note_message(self, discussion_id: str, *, now: str) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None:
            status = "discussing" if row.status == "open" else row.status
            self._state.discussions[discussion_id] = row.__replace__(
                status=status, updated_at=now, last_activity_at=now
            )

    def set_route(self, discussion_id: str, *, route_json: str, source: str, now: str) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None:
            self._state.discussions[discussion_id] = row.__replace__(
                route_json=route_json, route_source=source, route_changed_at=now, updated_at=now
            )

    def set_run_state(self, discussion_id: str, run_state: str, *, now: str) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None:
            self._state.discussions[discussion_id] = row.__replace__(
                run_state=run_state, updated_at=now
            )

    def record_round(
        self, discussion_id: str, *, status: str, tokens: int, elapsed_ms: int, now: str
    ) -> None:
        row = self._state.discussions.get(discussion_id)
        if row is not None:
            self._state.discussions[discussion_id] = row.__replace__(
                round_count=row.round_count + 1,
                status=status,
                tokens_used=row.tokens_used + tokens,
                elapsed_ms=row.elapsed_ms + elapsed_ms,
                updated_at=now,
                last_activity_at=now,
            )

    def settle_run_states(self) -> None:
        active = {run.discussion_id for run in self._state.runs.values() if run.status in ACTIVE}
        for discussion_id, row in list(self._state.discussions.items()):
            if row.run_state in ACTIVE and discussion_id not in active:
                self._state.discussions[discussion_id] = row.__replace__(run_state="idle")


class FakeDiscussionMessageRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, message_id: str) -> DiscussionMessagesRow | None:
        for row in self._state.discussion_messages:
            if row.id == message_id and row.deleted_at is None:
                return row
        return None

    def _live(self, discussion_id: str) -> list[DiscussionMessagesRow]:
        return [
            row
            for row in self._state.discussion_messages
            if row.discussion_id == discussion_id and row.deleted_at is None
        ]

    def for_thread(self, discussion_id: str) -> list[DiscussionMessagesRow]:
        return sorted(self._live(discussion_id), key=lambda row: row.created_at)

    def newest(self, discussion_id: str, *, limit: int) -> list[DiscussionMessagesRow]:
        return sorted(self._live(discussion_id), key=lambda row: row.created_at, reverse=True)[
            :limit
        ]

    def count(self, discussion_id: str) -> int:
        return len(self._live(discussion_id))

    def agent_answers(self, discussion_id: str) -> int:
        roles = {
            row.participant_id
            for row in self._state.participants
            if row.discussion_id == discussion_id and row.participant_type == "agent"
        }
        return sum(
            1
            for row in self._live(discussion_id)
            if row.author_type == "agent"
            and row.status != "failed"
            and row.author_actor_id in roles
        )

    def replies(self, discussion_ids: Sequence[str]) -> dict[str, Replies]:
        threads = (self._state.discussions.get(discussion_id) for discussion_id in discussion_ids)
        return {thread.id: replies_in(self._state, thread) for thread in threads if thread}

    def last_digest(self, discussion_id: str, author_actor_id: str) -> str | None:
        mine = [
            (row.created_at, position, row)
            for position, row in enumerate(self._state.discussion_messages)
            if row.discussion_id == discussion_id
            and row.author_actor_id == author_actor_id
            and row.deleted_at is None
        ]
        if not mine:
            return None
        return max(mine, key=lambda entry: (entry[0], entry[1]))[2].content_sha256

    def belongs(self, message_id: str, discussion_id: str) -> bool:
        return any(
            row.id == message_id and row.discussion_id == discussion_id and row.deleted_at is None
            for row in self._state.discussion_messages
        )

    def add(self, row: DiscussionMessagesRow) -> None:
        if row.discussion_id not in self._state.discussions:
            raise ConstraintError("FOREIGN KEY constraint failed")
        if row.ref_card_id is not None and row.ref_card_id not in self._state.cards:
            raise ConstraintError("FOREIGN KEY constraint failed")
        self._state.discussion_messages.append(row)

    def edit(
        self, message_id: str, *, content: str, human_content: str | None, edited_at: str
    ) -> None:
        for index, row in enumerate(self._state.discussion_messages):
            if row.id == message_id and row.deleted_at is None:
                self._state.discussion_messages[index] = row.__replace__(
                    content=content, human_content=human_content, edited_at=edited_at
                )
                return

    def soft_delete(self, message_id: str, *, now: str) -> None:
        for index, row in enumerate(self._state.discussion_messages):
            if row.id == message_id and row.deleted_at is None:
                self._state.discussion_messages[index] = row.__replace__(deleted_at=now)
                return


class FakeDiscussionReadRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, discussion_id: str, actor_id: str) -> DiscussionReadsRow | None:
        return self._state.discussion_reads.get((discussion_id, actor_id))

    def mark(self, discussion_id: str, actor_id: str, *, now: str) -> None:
        if discussion_id not in self._state.discussions:
            raise ConstraintError("FOREIGN KEY constraint failed")
        messages = self._messages(discussion_id)
        self._state.discussion_reads[(discussion_id, actor_id)] = DiscussionReadsRow(
            discussion_id=discussion_id,
            actor_id=actor_id,
            last_read_at=now,
            last_read_message_id=messages[-1].id if messages else None,
        )

    def _messages(self, discussion_id: str) -> list[DiscussionMessagesRow]:
        """The thread's messages in the order they were written (the SQL's rowid)."""
        return [m for m in self._state.discussion_messages if m.discussion_id == discussion_id]

    def _written_after(
        self, discussion_id: str, actor_id: str
    ) -> list[DiscussionMessagesRow]:
        """The thread's messages written after the one the actor's marker names: all of them
        without a marker or when it names none, none when the named one is gone (the SQL's NULL
        comparison)."""
        messages = self._messages(discussion_id)
        marker = self._state.discussion_reads.get((discussion_id, actor_id))
        if marker is None or marker.last_read_message_id is None:
            return messages
        ids = [m.id for m in messages]
        if marker.last_read_message_id not in ids:
            return []
        return messages[ids.index(marker.last_read_message_id) + 1 :]

    def unread_ids(self, actor_id: str, discussion_ids: Sequence[str]) -> set[str]:
        return {
            discussion_id
            for discussion_id in dict.fromkeys(discussion_ids)
            if any(
                m.deleted_at is None and m.author_actor_id != actor_id
                for m in self._written_after(discussion_id, actor_id)
            )
        }

    def notices(
        self, reader: ThreadReader, *, limit: int, reach: RouteReach
    ) -> list[NoticeThread]:
        actor_id = reader.actor_id
        found: list[NoticeThread] = []
        for thread in self._state.discussions.values():
            if not reads(self._state, reader, thread):
                continue
            participant = any(
                p.discussion_id == thread.id and p.participant_id == actor_id
                for p in self._state.participants
            )
            routed = routed_board_ids(thread.route_json)
            route_valid = any(board in reach.live for board in routed)
            routed_here = any(board in reach.worked for board in routed)
            marker = self._state.discussion_reads.get((thread.id, actor_id))
            read_at = None if marker is None else marker.last_read_at
            messages = [m for m in self._state.discussion_messages if m.discussion_id == thread.id]
            opened = thread.created_by_actor_id == actor_id
            involved = opened or any(m.author_actor_id == actor_id for m in messages)
            news = [
                (m.created_at, position, m)
                for position, m in enumerate(self._written_after(thread.id, actor_id))
                if m.deleted_at is None and m.author_actor_id != actor_id
            ]
            run_failed = any(
                run.discussion_id == thread.id
                and run.started_by_actor_id == actor_id
                and run.status == "failed"
                and (read_at is None or (run.finished_at or run.created_at) > read_at)
                for run in self._state.runs.values()
            )
            open_question = (
                thread.card_id is None
                and thread.status not in OPEN_QUESTION_ENDS
                and not involved
                and marker is None
                and (
                    participant
                    if thread.visibility == "private"
                    else (routed_here or not route_valid)
                )
            )
            private_news = (
                thread.visibility == "private"
                and participant
                and not opened
                and bool(news)
                and (marker is not None or thread.status not in OPEN_QUESTION_ENDS)
            )
            if (involved and news) or run_failed or private_news or open_question:
                found.append(
                    NoticeThread(
                        thread=thread,
                        involved=involved,
                        marked=marker is not None,
                        news=bool(news),
                        news_after_closed=bool(news) and bool(max(news)[2].after_closed),
                        run_failed=run_failed,
                        route_valid=route_valid,
                        routed_here=routed_here,
                        participant=participant,
                        opened=opened,
                    )
                )
        found.sort(key=lambda entry: entry.thread.id)
        found.sort(key=lambda entry: entry.thread.last_activity_at, reverse=True)
        return found[:limit]


class FakeDiscussionParticipantRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def for_thread(self, discussion_id: str) -> list[DiscussionParticipantsRow]:
        return [row for row in self.members(discussion_id) if row.participant_type == "agent"]

    def count(self, discussion_id: str) -> int:
        return len(self.for_thread(discussion_id))

    def members(self, discussion_id: str) -> list[DiscussionParticipantsRow]:
        # ``sorted`` keeps the insertion order (SQLite's rowid) on a tie of ``joined_at``.
        rows = [row for row in self._state.participants if row.discussion_id == discussion_id]
        return sorted(rows, key=lambda row: row.joined_at)

    def add(self, row: DiscussionParticipantsRow) -> None:
        if row.discussion_id not in self._state.discussions:
            raise ConstraintError("FOREIGN KEY constraint failed")
        if row.participant_type not in ("agent", "key", "person"):
            raise ConstraintError("CHECK constraint failed: ck_discussion_participants_type")
        self._state.participants.append(row)


class FakeDiscussionVoteRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def with_names(self, discussion_id: str) -> list[NamedVote]:
        # The statement joins participants on participant_id alone, so an agent that takes part in
        # several threads answers once per participation; the fake keeps that.
        votes = [
            (row.created_at, position, row)
            for position, row in enumerate(self._state.votes)
            if row.discussion_id == discussion_id
        ]
        named: list[NamedVote] = []
        for _, _, vote in sorted(votes, key=lambda entry: (entry[0], entry[1])):
            matches = [
                p for p in self._state.participants if p.participant_id == vote.participant_id
            ]
            names: list[str | None] = [p.display_name for p in matches] or [None]
            named.extend(
                {
                    "participant_id": vote.participant_id,
                    "display_name": display_name,
                    "position": vote.position,
                    "justification": vote.justification,
                    "round_number": vote.round_number,
                    "created_at": vote.created_at,
                }
                for display_name in names
            )
        return named

    def latest_position(self, discussion_id: str, participant_id: str) -> str | None:
        mine = [
            (row.round_number, position, row.position)
            for position, row in enumerate(self._state.votes)
            if row.discussion_id == discussion_id and row.participant_id == participant_id
        ]
        return max(mine)[2] if mine else None

    def newest_first(self, discussion_id: str) -> list[DiscussionVotesRow]:
        return [row for row in reversed(self._state.votes) if row.discussion_id == discussion_id]

    def add(self, row: DiscussionVotesRow) -> None:
        if row.discussion_id not in self._state.discussions:
            raise ConstraintError("FOREIGN KEY constraint failed")
        self._state.votes.append(row)


class FakeDiscussionRunRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def get(self, run_id: str) -> DiscussionRunsRow | None:
        return self._state.runs.get(run_id)

    def recent(self, discussion_id: str, *, limit: int) -> list[DiscussionRunsRow]:
        rows = [row for row in self._state.runs.values() if row.discussion_id == discussion_id]
        return sorted(rows, key=lambda row: row.created_at, reverse=True)[:limit]

    def active(self, discussion_id: str) -> DiscussionRunsRow | None:
        rows = [row for row in self.recent(discussion_id, limit=1_000) if row.status in ACTIVE]
        return rows[0] if rows else None

    def add(self, row: DiscussionRunsRow) -> None:
        if row.id in self._state.runs:
            raise ConstraintError(f"discussion_runs.id {row.id} exists")
        self._state.runs[row.id] = row

    def _in(self, run_id: str, statuses: tuple[str, ...]) -> DiscussionRunsRow | None:
        row = self._state.runs.get(run_id)
        return row if row is not None and row.status in statuses else None

    def pause(self, run_id: str, reason: str | None) -> None:
        if (row := self._in(run_id, ("running",))) is not None:
            self._state.runs[run_id] = row.__replace__(status="paused", stop_reason=reason)

    def resume(self, run_id: str) -> None:
        row = self._state.runs.get(run_id)
        if row is not None:
            self._state.runs[run_id] = row.__replace__(status="running", stop_reason=None)

    def end(
        self, run_id: str, *, status: str, reason: str | None, now: str, error: str | None = None
    ) -> None:
        if (row := self._in(run_id, ("running",))) is not None:
            self._state.runs[run_id] = row.__replace__(
                status=status, stop_reason=reason, error=error, finished_at=now
            )

    def stop(self, run_id: str, *, now: str) -> None:
        if (row := self._in(run_id, ACTIVE)) is not None:
            self._state.runs[run_id] = row.__replace__(
                status="stopped", stop_reason="human_stop", finished_at=now
            )

    def fail(self, run_id: str, *, error: str, now: str) -> None:
        if (row := self._in(run_id, ACTIVE)) is not None:
            self._state.runs[run_id] = row.__replace__(
                status="failed", stop_reason="error", error=error, finished_at=now
            )

    def fail_interrupted(self, *, now: str) -> int:
        failed = 0
        for run_id, row in list(self._state.runs.items()):
            if row.status in ACTIVE:
                self._state.runs[run_id] = row.__replace__(
                    status="failed",
                    stop_reason="process_restart",
                    error="process_restart",
                    finished_at=now,
                )
                failed += 1
        return failed

    def record_round(self, run_id: str, *, round_number: int, elapsed_ms: int) -> None:
        row = self._state.runs.get(run_id)
        if row is not None:
            self._state.runs[run_id] = row.__replace__(
                rounds_completed=round_number, elapsed_ms=row.elapsed_ms + elapsed_ms
            )

    def add_tokens(self, run_id: str, tokens: int) -> None:
        row = self._state.runs.get(run_id)
        if row is not None:
            self._state.runs[run_id] = row.__replace__(tokens_used=row.tokens_used + tokens)


class FakeDiscussionRoundRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def for_run(self, run_id: str) -> list[DiscussionRoundsRow]:
        rows = [row for row in self._state.rounds if row.run_id == run_id]
        return sorted(rows, key=lambda row: row.round_number)

    def last_for_run(self, run_id: str) -> DiscussionRoundsRow | None:
        rows = self.for_run(run_id)
        return rows[-1] if rows else None

    def newest_for_thread(self, discussion_id: str) -> DiscussionRoundsRow | None:
        # Ties on created_at go to the later insert, as rowid breaks them in SQLite.
        rows = [
            (row.created_at, position, row)
            for position, row in enumerate(self._state.rounds)
            if row.discussion_id == discussion_id
        ]
        return max(rows, key=lambda entry: (entry[0], entry[1]))[2] if rows else None

    def newest_for_threads(self, discussion_ids: Sequence[str]) -> dict[str, DiscussionRoundsRow]:
        found = {key: self.newest_for_thread(key) for key in discussion_ids}
        return {key: row for key, row in found.items() if row is not None}

    def add(self, row: DiscussionRoundsRow) -> None:
        self._state.rounds.append(row)


class FakeMentionJobRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def for_card(self, card_id: str) -> list[CommentMentionJobsRow]:
        rows = [row for row in self._state.mention_jobs.values() if row.card_id == card_id]
        return sorted(rows, key=lambda row: row.created_at)

    def get(self, job_id: str) -> CommentMentionJobsRow | None:
        return self._state.mention_jobs.get(job_id)

    def add_once(self, row: CommentMentionJobsRow) -> bool:
        # uq_comment_mentions_once: one job per comment and agent.
        if any(
            job.comment_id == row.comment_id and job.agent_id == row.agent_id
            for job in self._state.mention_jobs.values()
        ):
            return False
        self._state.mention_jobs[row.id] = row
        return True

    def queued_ids(self) -> list[str]:
        rows = [row for row in self._state.mention_jobs.values() if row.status == "queued"]
        return [row.id for row in sorted(rows, key=lambda row: row.created_at)]

    def requeue(self, job_id: str) -> None:
        row = self._state.mention_jobs.get(job_id)
        if row is not None:
            self._state.mention_jobs[job_id] = row.__replace__(
                status="queued", error=None, started_at=None, finished_at=None
            )

    def start(self, job_id: str, *, now: str) -> None:
        row = self._state.mention_jobs.get(job_id)
        if row is not None:
            self._state.mention_jobs[job_id] = row.__replace__(
                status="running", attempts=row.attempts + 1, error=None, started_at=now
            )

    def complete(
        self, job_id: str, *, tokens: int, model: str | None, role_snapshot_json: str, now: str
    ) -> bool:
        row = self._state.mention_jobs.get(job_id)
        if row is None or row.status != "running" or row.response_comment_id is not None:
            return False
        self._state.mention_jobs[job_id] = row.__replace__(
            status="completed",
            tokens_used=tokens,
            model=model,
            role_snapshot_json=role_snapshot_json,
            error=None,
            finished_at=now,
        )
        return True

    def set_response(self, job_id: str, comment_id: str) -> None:
        row = self._state.mention_jobs.get(job_id)
        if row is not None:
            self._state.mention_jobs[job_id] = row.__replace__(response_comment_id=comment_id)

    def fail(self, job_id: str, *, error: str, now: str) -> bool:
        row = self._state.mention_jobs.get(job_id)
        if row is None or row.status != "running":
            return False
        self._state.mention_jobs[job_id] = row.__replace__(
            status="failed", error=error, finished_at=now
        )
        return True

    def fail_running(self, *, now: str) -> int:
        failed = 0
        for job_id, row in list(self._state.mention_jobs.items()):
            if row.status == "running":
                self._state.mention_jobs[job_id] = row.__replace__(
                    status="failed", error="process_restart", finished_at=now
                )
                failed += 1
        return failed


class FakeDiscussionOutcomeRepository:
    def __init__(self, state: BoardState) -> None:
        self._state = state

    def newest(self, discussion_id: str) -> DiscussionOutcomesRow | None:
        # Ties on created_at go to the later insert, as rowid breaks them in SQLite.
        rows = [
            (row.created_at, position, row)
            for position, row in enumerate(self._state.outcomes)
            if row.discussion_id == discussion_id
        ]
        return max(rows, key=lambda entry: (entry[0], entry[1]))[2] if rows else None

    def add(self, row: DiscussionOutcomesRow) -> None:
        self._state.outcomes.append(row)
