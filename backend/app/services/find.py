"""Find what a person typed: read the text as an id or as words, and answer in groups.

``read_text`` says what the text is: a Ticket key, a Loop key, a POC decision key (the formats of
``loop_identifiers``), a UUID or the first eight or more hex characters of one, else words. Letter
case never matters. ``FindService.find`` then reads every board ``searchable_boards`` names, with a
handful of exact statements per board and no readiness computed, and answers in three groups:

- ``direct``: the thing an id names, on every board that has it (the same key may exist on two
  boards, and then each row names its own board);
- ``discussions`` and ``tickets``: what the text is mentioned in, filled by a later change
  (``discussion_group`` and ``ticket_group``).

A Loop that is completed or cancelled is read like any other; an archived board is never read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Literal, TypedDict

from ..core.context import ActorContext
from ..core.errors import NotFound, ValidationFailure
from ..db.generated.board import CardsRow, LoopsRow
from ..db.generated.registry import BoardsRow
from ..repositories.board import BoardRepositories, BoardUnitOfWork
from ..repositories.registry import RegistryUnitOfWork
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
    """The boards a search across boards reads: the active ones (an archived board never), the most
    recently updated first, at most ``limit``, ``truncated`` when more were left out. Every search
    across boards takes its boards here, so a rule that narrows them is one change."""
    with accounts.reader() as registry:
        rows = registry.boards.most_recent(status="active", limit=limit + 1)
    return BoardSelection(boards=rows[:limit], truncated=len(rows) > limit)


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
    """A discussion the text is mentioned in; the group is filled by a later change."""

    board_id: str
    board_name: str
    discussion_id: str
    title: str


class TicketHit(TypedDict):
    """A Ticket the text is mentioned in; the group is filled by a later change."""

    board_id: str
    board_name: str
    loop_id: str
    loop_key: str
    loop_name: str
    card_id: str
    ticket_key: str | None
    title: str


class FindResult(TypedDict):
    query: str
    kind: AnswerKind
    direct: list[DirectHit]
    discussions: list[DiscussionHit]
    tickets: list[TicketHit]
    board_count: int
    truncated: bool


def _hit(
    type_: DirectType,
    board: BoardsRow,
    *,
    title: str,
    loop: LoopsRow | None = None,
    card: CardsRow | None = None,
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
        "poc_decision_id": None,
        "poc_key": None,
        "discussion_id": None,
        "title": title,
    }


class _Loops:
    """The Loops of one board as the hits on it name them, each read once."""

    def __init__(self, repos: BoardRepositories) -> None:
        self._repos = repos
        self._read: dict[str, LoopsRow | None] = {}

    def get(self, loop_id: str) -> LoopsRow | None:
        if loop_id not in self._read:
            self._read[loop_id] = self._repos.loops.get(loop_id)
        return self._read[loop_id]


def _ticket_hit(board: BoardsRow, loops: _Loops, card: CardsRow) -> DirectHit:
    return _hit("ticket", board, title=card.title, loop=loops.get(card.loop_id), card=card)


def direct_hits(repos: BoardRepositories, board: BoardsRow, reading: Reading) -> list[DirectHit]:
    """What the id in ``reading`` names on one board: a Ticket by its key, or every Ticket whose
    id starts with it, archived ones included."""
    loops = _Loops(repos)
    if reading.kind == "ticket_key":
        card = repos.cards.by_key_any_case(reading.value)
        return [] if card is None else [_ticket_hit(board, loops, card)]
    if reading.kind in ("uuid", "id_prefix"):
        return [_ticket_hit(board, loops, card) for card in repos.cards.by_id_prefix(reading.value)]
    return []


def discussion_group(
    repos: BoardRepositories, board: BoardsRow, reading: Reading, *, discussions: bool
) -> list[DiscussionHit]:
    """The discussions on one board that mention the text; ``discussions`` says whether the actor
    may read discussions. Filled by a later change."""
    del repos, board, reading, discussions
    return []


def ticket_group(repos: BoardRepositories, board: BoardsRow, reading: Reading) -> list[TicketHit]:
    """The Tickets on one board that mention the text. Filled by a later change."""
    del repos, board, reading
    return []


class FindService:
    def __init__(self, store: BoardUnitOfWork, accounts: RegistryUnitOfWork) -> None:
        self.store = store
        self.accounts = accounts

    def find(self, actor: ActorContext, q: str, *, max_boards: int = MAX_BOARDS) -> FindResult:
        """Read ``q`` and answer in groups from every board ``searchable_boards`` names; a board
        whose database is gone by the time it is read is skipped. Blank text is refused, as the
        search across boards refuses it."""
        actor.require("cards:read")
        if not q.strip():
            raise ValidationFailure("Search text must not be blank")
        reading = read_text(q)
        discussions = actor.has_scope("discussions:read")
        selection = searchable_boards(self.accounts, limit=max_boards)
        result: FindResult = {
            "query": reading.text,
            "kind": reading.answer_kind,
            "direct": [],
            "discussions": [],
            "tickets": [],
            "board_count": len(selection.boards),
            "truncated": selection.truncated,
        }
        for board in selection.boards:
            try:
                with self.store.reader(board.id) as repos:
                    result["direct"] += direct_hits(repos, board, reading)
                    result["discussions"] += discussion_group(
                        repos, board, reading, discussions=discussions
                    )
                    result["tickets"] += ticket_group(repos, board, reading)
            except NotFound:
                continue
        return result
