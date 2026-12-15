"""Find what a person typed: read the text as an id or as words, and answer in groups.

``read_text`` says what the text is: a Ticket key, a Loop key, a POC decision key (the formats of
``loop_identifiers``), a UUID or the first eight or more hex characters of one, else words. Letter
case never matters. ``FindService.find`` then reads every board ``searchable_boards`` names, with a
handful of exact statements per board and no readiness computed, and answers in four groups:

- ``direct``: the thing an id names, on every board that has it (the same key may exist on two
  boards, and then each row names its own board): a Ticket by its key or its id, a Loop by its key,
  a POC decision by its key, and a discussion by its id when the actor may read discussions and
  that discussion (a private thread only for a signed-in person and its participants,
  ``discussion_privacy``);
- ``boards``: the project boards whose name or description holds the text as typed
  (``board_group``), read from the registry alone, archived ones included, so no board database is
  opened for them and ``MAX_BOARDS`` does not bound them; empty when the caller names one board;
- ``discussions``: the threads that point at the Ticket the id names, are on it, or mention the
  text (``discussion_group``), for an actor who may read discussions, each one the actor may read;
- ``tickets``: the other Tickets whose title, description or a comment holds the text
  (``ticket_group``); the Ticket the id names is never among them on its own board.

What a group looks for on a board is its ``Subject`` (``mention_subject``): the Ticket the id
names there, when it names exactly one, and its key, else the text as read. A group holds at most
``GROUP_LIMIT`` rows over all boards, the newest first, and says when there were more.

A Loop that is completed or cancelled is read like any other; an archived board is never read,
though the group ``boards`` names it when its name or description holds the text.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal, TypedDict

from ..core.context import ActorContext
from ..core.dates import utcnow
from ..core.errors import NotFound, ServiceUnavailable, ValidationFailure
from ..core.identifiers import canonical_board_id
from ..db.generated.board import CardsRow, DiscussionThreadsRow, LoopsRow, PocDecisionsRow
from ..db.generated.registry import BoardsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.discussions import (
    MentioningThread,
    MentionReason,
    ThreadReader,
    ThreadState,
)
from ..repositories.registry import RegistryUnitOfWork
from ..repositories.search import FoundIn, MentioningCard
from .boards_registry import project_boards
from .discussion_privacy import CLOSED, effective, thread_reader
from .loop_identifiers import LOOP_KEY_PATTERN, POC_KEY_PATTERN, TICKET_KEY_PATTERN

MAX_BOARDS: Final = 25
"""The most boards one search across boards reads, as ``GET /api/v1/search`` does."""

ID_PREFIX_MIN: Final = 8
"""The fewest hex characters of an id that are read as the start of one; fewer are words."""

_UUID_GROUPS: Final = (8, 4, 4, 4, 12)
_UUID_LENGTH: Final = 36
_HEX: Final = frozenset("0123456789abcdef")
_TICKET_KEY = re.compile(TICKET_KEY_PATTERN, re.ASCII)
_LOOP_KEY = re.compile(LOOP_KEY_PATTERN, re.ASCII)
_POC_KEY = re.compile(POC_KEY_PATTERN, re.ASCII)

type ReadingKind = Literal["ticket_key", "loop_key", "poc_key", "uuid", "id_prefix", "words"]
type AnswerKind = Literal["id", "words"]
type DirectType = Literal["ticket", "loop", "poc_decision", "discussion"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Reading:
    """What the text is. ``text`` is the text as given, trimmed; ``value`` is what a lookup
    compares: a key upper-cased, an id (whole or its start) lower-case with its hyphens where a
    UUID has them, and words as ``text``."""

    text: str
    kind: ReadingKind
    value: str

    @property
    def answer_kind(self) -> AnswerKind:
        """``words`` for words, ``id`` for every kind of id."""
        return "words" if self.kind == "words" else "id"


def _hyphenated(compact: str) -> str:
    """Hex characters with the hyphens a UUID has between its groups, as far as they reach."""
    parts: list[str] = []
    start = 0
    for size in _UUID_GROUPS:
        part = compact[start : start + size]
        if not part:
            break
        parts.append(part)
        start += size
    return "-".join(parts)


def _id_value(text: str) -> str | None:
    """The id or the start of one the text is, lower-case and hyphenated as a UUID is, or
    ``None``. The text is 8 to 32 hex characters, written without hyphens or with each one where a
    UUID has it."""
    lowered = text.lower()
    compact = lowered.replace("-", "")
    if not ID_PREFIX_MIN <= len(compact) <= sum(_UUID_GROUPS):
        return None
    if not set(compact) <= _HEX:
        return None
    value = _hyphenated(compact)
    return value if lowered in (compact, value) else None


def read_text(text: str) -> Reading:
    """What ``text`` is, letter case ignored: a Ticket key, a POC decision key, a whole UUID or the
    first eight or more hex characters of one, a Loop key, or words. An id comes before a Loop key:
    eight hex characters may also have a Loop key's form (``12345678``), and an id starting with
    digits is common while a Loop sequence of six digits is not."""
    trimmed = text.strip()
    upper = trimmed.upper()
    if _TICKET_KEY.fullmatch(upper):
        return Reading(text=trimmed, kind="ticket_key", value=upper)
    if _POC_KEY.fullmatch(upper):
        return Reading(text=trimmed, kind="poc_key", value=upper)
    value = _id_value(trimmed)
    if value is not None:
        kind: ReadingKind = "uuid" if len(value) == _UUID_LENGTH else "id_prefix"
        return Reading(text=trimmed, kind=kind, value=value)
    if _LOOP_KEY.fullmatch(upper):
        return Reading(text=trimmed, kind="loop_key", value=upper)
    return Reading(text=trimmed, kind="words", value=trimmed)


# --- the boards a search reads -------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class BoardSelection:
    """The boards to read, the most recently updated first, and whether more were left out."""

    boards: list[BoardsRow]
    truncated: bool


def searchable_boards(accounts: RegistryUnitOfWork, *, limit: int) -> BoardSelection:
    """The boards a search across boards reads: the active project boards (an archived board and
    the global one never), the most recently updated first, at most ``limit``, ``truncated`` when
    more were left out. Every search across boards takes its boards here, so a rule that narrows
    them is one change."""
    with accounts.reader() as registry:
        rows, total = project_boards(
            registry.boards, status="active", sort="updated_at", limit=limit
        )
    return BoardSelection(boards=rows, truncated=total > limit)


def named_board(accounts: RegistryUnitOfWork, board_id: str) -> BoardSelection:
    """The one board a caller named, by its id in any case, whatever its status, as a search in
    one board reads it (``SearchService.board``); an unknown board is refused."""
    canonical = canonical_board_id(board_id)
    with accounts.reader() as registry:
        row = registry.boards.get(canonical)
    if row is None:
        raise NotFound("Board not found")
    return BoardSelection(boards=[row], truncated=False)


# --- the answer ----------------------------------------------------------------------------------


class DirectHit(TypedDict):
    """The thing an id names, with what the web needs to open it: its board, and its Loop, Ticket,
    POC decision or discussion as far as it has one."""

    type: DirectType
    board_id: str
    board_name: str
    loop_id: str | None
    loop_key: str | None
    loop_name: str | None
    card_id: str | None
    ticket_key: str | None
    poc_decision_id: str | None
    poc_key: str | None
    discussion_id: str | None
    title: str


class DiscussionHit(TypedDict):
    """A discussion that points at the Ticket, is on it or mentions the text: its board, whether
    it is open or closed, the Ticket it is on (``card_id``, ``ticket_key`` and ``loop_id``, all
    ``None`` for a thread on the board), its latest activity and why it was found."""

    board_id: str
    board_name: str
    discussion_id: str
    title: str
    status: ThreadState
    card_id: str | None
    ticket_key: str | None
    loop_id: str | None
    last_activity_at: str
    reason: MentionReason


class TicketHit(TypedDict):
    """Another Ticket that mentions the text, with its board and Loop and where the text stands:
    its title, its description or a comment."""

    board_id: str
    board_name: str
    loop_id: str
    loop_key: str
    loop_name: str
    card_id: str
    ticket_key: str | None
    title: str
    found_in: FoundIn


class BoardHit(TypedDict):
    """A project board whose name or description holds the text, with its status, so an archived
    board says so."""

    board_id: str
    board_name: str
    description: str
    status: str


class FindResult(TypedDict):
    query: str
    kind: AnswerKind
    direct: list[DirectHit]
    boards: list[BoardHit]
    boards_truncated: bool
    discussions: list[DiscussionHit]
    discussions_truncated: bool
    tickets: list[TicketHit]
    tickets_truncated: bool
    board_count: int
    truncated: bool


def _hit(
    type_: DirectType,
    board: BoardsRow,
    *,
    title: str,
    loop: LoopsRow | None = None,
    card: CardsRow | None = None,
    poc: PocDecisionsRow | None = None,
    discussion: DiscussionThreadsRow | None = None,
) -> DirectHit:
    return {
        "type": type_,
        "board_id": board.id,
        "board_name": board.name,
        "loop_id": loop.id if loop is not None else None,
        "loop_key": loop.key if loop is not None else None,
        "loop_name": loop.name if loop is not None else None,
        "card_id": card.id if card is not None else None,
        "ticket_key": card.ticket_key if card is not None else None,
        "poc_decision_id": poc.id if poc is not None else None,
        "poc_key": poc.key if poc is not None else None,
        "discussion_id": discussion.id if discussion is not None else None,
        "title": title,
    }


class _Named:
    """The Loops and Tickets of one board as the hits on it name them, each read once."""

    def __init__(self, repos: BoardRepositories) -> None:
        self._repos = repos
        self._loops: dict[str, LoopsRow | None] = {}
        self._cards: dict[str, CardsRow | None] = {}

    def loop(self, loop_id: str) -> LoopsRow | None:
        if loop_id not in self._loops:
            self._loops[loop_id] = self._repos.loops.get(loop_id)
        return self._loops[loop_id]

    def card(self, card_id: str | None) -> CardsRow | None:
        if card_id is None:
            return None
        if card_id not in self._cards:
            self._cards[card_id] = self._repos.cards.get(card_id)
        return self._cards[card_id]


def _ticket_hit(board: BoardsRow, named: _Named, card: CardsRow) -> DirectHit:
    return _hit("ticket", board, title=card.title, loop=named.loop(card.loop_id), card=card)


def _poc_hit(board: BoardsRow, named: _Named, poc: PocDecisionsRow) -> DirectHit:
    """A POC decision has no page of its own: its Loop's Decisions tab opens it, so the row names
    the Loop, and the Ticket it was taken on when there is one."""
    return _hit(
        "poc_decision",
        board,
        title=poc.title,
        loop=named.loop(poc.loop_id),
        card=named.card(poc.card_id),
        poc=poc,
    )


def _discussion_hit(board: BoardsRow, named: _Named, thread: DiscussionThreadsRow) -> DirectHit:
    """A discussion on a Ticket names the Ticket and its Loop; one on the board names neither."""
    card = named.card(thread.card_id)
    loop = named.loop(card.loop_id) if card is not None else None
    return _hit("discussion", board, title=thread.title, loop=loop, card=card, discussion=thread)


def direct_hits(
    repos: BoardRepositories,
    board: BoardsRow,
    reading: Reading,
    *,
    discussions: ThreadReader | None,
) -> list[DirectHit]:
    """What the id in ``reading`` names on one board: a Ticket by its key, a Loop by its key, a
    POC decision by its key, or every Ticket and every discussion whose id starts with it, archived
    and closed ones included. ``discussions`` is the reader when the actor may read discussions,
    and only the threads it reads are hits (a private one for a signed-in person and its
    participants); without it a discussion is left out, silently."""
    named = _Named(repos)
    match reading.kind:
        case "ticket_key":
            card = repos.cards.by_key_any_case(reading.value)
            return [] if card is None else [_ticket_hit(board, named, card)]
        case "loop_key":
            loop = repos.loops.by_key_any_case(reading.value)
            return [] if loop is None else [_hit("loop", board, title=loop.name, loop=loop)]
        case "poc_key":
            poc = repos.poc_decisions.by_key_any_case(reading.value)
            return [] if poc is None else [_poc_hit(board, named, poc)]
        case "uuid" | "id_prefix":
            cards = repos.cards.by_id_prefix(reading.value)
            hits = [_ticket_hit(board, named, card) for card in cards]
            if discussions is not None:
                threads = repos.threads.by_id_prefix(reading.value, reader=discussions)
                hits += [_discussion_hit(board, named, thread) for thread in threads]
            return hits
        case "words":
            return []


# --- what the text is mentioned in ---------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class Subject:
    """What the groups look for on one board. ``bearers`` are the Tickets the id names there (a
    Ticket key names at most one, the start of an id may name several); ``card`` is the Ticket
    when they are exactly one, and then ``text`` is its key, else the text as read."""

    text: str
    card: CardsRow | None
    bearers: tuple[CardsRow, ...]


def mention_subject(repos: BoardRepositories, reading: Reading) -> Subject:
    """What the groups look for on the board ``repos`` reads. A Ticket key, an id or the start of
    one that names exactly one Ticket there makes that Ticket the subject: the groups look for
    what points at it and for its key (not its id, which people do not write). The same key on
    another board is that board's own subject. A Loop key, a POC key, an id that names no Ticket
    or several, and words are looked for as text alone."""
    bearers: list[CardsRow]
    match reading.kind:
        case "ticket_key":
            card = repos.cards.by_key_any_case(reading.value)
            bearers = [] if card is None else [card]
        case "uuid" | "id_prefix":
            bearers = repos.cards.by_id_prefix(reading.value)
        case "loop_key" | "poc_key" | "words":
            bearers = []
    card = bearers[0] if len(bearers) == 1 else None
    text = card.ticket_key if card is not None and card.ticket_key else reading.value
    return Subject(text=text, card=card, bearers=tuple(bearers))


GROUP_LIMIT: Final = 8
"""The most rows a group holds, over all boards."""

_PER_BOARD: Final = GROUP_LIMIT + 1
"""What a group reads of one board: one more than it shows, so a board alone can say there was
more."""


@dataclass(frozen=True, slots=True)
class Ranked[H]:
    """A group's row with what orders it: a moment (newest first), then an id."""

    at: str
    id: str
    hit: H


def _cut[H](found: list[Ranked[H]]) -> tuple[list[H], bool]:
    """The newest ``GROUP_LIMIT`` rows over all boards (ties by id), and whether there were
    more."""
    found.sort(key=lambda entry: entry.id)
    found.sort(key=lambda entry: entry.at, reverse=True)
    return [entry.hit for entry in found[:GROUP_LIMIT]], len(found) > GROUP_LIMIT


def _discussion_mention(
    board: BoardsRow, found: MentioningThread, now: str
) -> Ranked[DiscussionHit]:
    """The thread as it stands ``now``: a private thread whose silence ran out is closed."""
    thread, card = effective(found.thread, now), found.card
    hit: DiscussionHit = {
        "board_id": board.id,
        "board_name": board.name,
        "discussion_id": thread.id,
        "title": thread.title,
        "status": "closed" if thread.status == CLOSED else "open",
        "card_id": card.id if card is not None else None,
        "ticket_key": card.ticket_key if card is not None else None,
        "loop_id": card.loop_id if card is not None else None,
        "last_activity_at": thread.last_activity_at,
        "reason": found.reason,
    }
    return Ranked(thread.last_activity_at, thread.id, hit)


def discussion_group(
    repos: BoardRepositories,
    board: BoardsRow,
    subject: Subject,
    *,
    discussions: ThreadReader | None,
    now: str,
) -> list[Ranked[DiscussionHit]]:
    """The threads on one board that point at the subject's Ticket, are on it or mention its text,
    closed ones included and cancelled ones not, at most ``_PER_BOARD`` (one statement), each as it
    stands ``now``. ``discussions`` is the reader when the actor may read discussions, and only
    the threads it reads are found; without it there are none, and no error."""
    if discussions is None:
        return []
    card_id = subject.card.id if subject.card is not None else None
    found = repos.threads.mentioning(
        subject.text, card_id=card_id, limit=_PER_BOARD, reader=discussions
    )
    return [_discussion_mention(board, entry, now) for entry in found]


def _ticket_mention(board: BoardsRow, found: MentioningCard) -> Ranked[TicketHit]:
    card, loop = found.card, found.loop
    hit: TicketHit = {
        "board_id": board.id,
        "board_name": board.name,
        "loop_id": loop.id,
        "loop_key": loop.key,
        "loop_name": loop.name,
        "card_id": card.id,
        "ticket_key": card.ticket_key,
        "title": card.title,
        "found_in": found.found_in,
    }
    return Ranked(card.updated_at, card.id, hit)


def ticket_group(
    repos: BoardRepositories, board: BoardsRow, subject: Subject
) -> list[Ranked[TicketHit]]:
    """The other Tickets on one board whose title, description or a comment holds the subject's
    text, at most ``_PER_BOARD`` (one statement, no readiness). The Tickets the id names on this
    board (``Subject.bearers``) are never among them; completed Loops and archived Tickets
    are."""
    exclude = [card.id for card in subject.bearers]
    found = repos.search.mentioning(subject.text, exclude=exclude, limit=_PER_BOARD)
    return [_ticket_mention(board, entry) for entry in found]


def board_group(accounts: RegistryUnitOfWork, reading: Reading) -> tuple[list[BoardHit], bool]:
    """The project boards whose name or description holds the text as typed (``Reading.text``,
    whatever kind it was read as), read as the board list's ``q`` reads them (``project_boards``):
    every status, so an archived board is found too, and never the global board. The most recently
    updated first, at most ``GROUP_LIMIT``, and whether there were more (one more row is read)."""
    with accounts.reader() as registry:
        rows, _ = project_boards(
            registry.boards, contains=reading.text, sort="updated_at", limit=GROUP_LIMIT + 1
        )
    hits: list[BoardHit] = [
        {
            "board_id": row.id,
            "board_name": row.name,
            "description": row.description,
            "status": row.status,
        }
        for row in rows[:GROUP_LIMIT]
    ]
    return hits, len(rows) > GROUP_LIMIT


class FindService:
    def __init__(
        self,
        store: BoardUnitOfWork,
        accounts: RegistryUnitOfWork,
        *,
        clock: Callable[[], str] = utcnow,
    ) -> None:
        self.store = store
        self.accounts = accounts
        self._clock = clock

    def find(
        self,
        actor: ActorContext,
        q: str,
        *,
        max_boards: int = MAX_BOARDS,
        board_id: str | None = None,
    ) -> FindResult:
        """Read ``q`` and answer in groups from every board ``searchable_boards`` names, or from
        the one board ``board_id`` names (``named_board``); a board whose database is gone or
        cannot be read by the time it is read is skipped, as the inbox and the board counters skip
        it, so one broken board never fails the search. The boards themselves are found in the
        registry (``board_group``), and not when one board is named. Blank text is refused, as the
        search across boards refuses it."""
        actor.require("cards:read")
        if not q.strip():
            raise ValidationFailure("Search text must not be blank")
        reading = read_text(q)
        discussions = thread_reader(actor) if actor.has_scope("discussions:read") else None
        now = self._clock()
        if board_id is None:
            selection = searchable_boards(self.accounts, limit=max_boards)
            boards, more_boards = board_group(self.accounts, reading)
        else:
            selection = named_board(self.accounts, board_id)
            boards, more_boards = [], False
        direct: list[DirectHit] = []
        threads: list[Ranked[DiscussionHit]] = []
        tickets: list[Ranked[TicketHit]] = []
        for board in selection.boards:
            try:
                with self.store.reader(board.id) as repos:
                    direct += direct_hits(repos, board, reading, discussions=discussions)
                    subject = mention_subject(repos, reading)
                    threads += discussion_group(
                        repos, board, subject, discussions=discussions, now=now
                    )
                    tickets += ticket_group(repos, board, subject)
            except (NotFound, ServiceUnavailable):
                continue
        shown_threads, more_threads = _cut(threads)
        shown_tickets, more_tickets = _cut(tickets)
        return {
            "query": reading.text,
            "kind": reading.answer_kind,
            "direct": direct,
            "boards": boards,
            "boards_truncated": more_boards,
            "discussions": shown_threads,
            "discussions_truncated": more_threads,
            "tickets": shown_tickets,
            "tickets_truncated": more_tickets,
            "board_count": len(selection.boards),
            "truncated": selection.truncated,
        }
