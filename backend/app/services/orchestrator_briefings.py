"""What a discussion round reads of its thread before anyone is asked, and what its prompt quotes:
what the thread is about (a Ticket or the board), its reference material and its transcript."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..core.errors import NotFound
from ..db.generated.board import DiscussionParticipantsRow, DiscussionThreadsRow
from ..db.generated.registry import BoardsRow
from ..repositories.board import BoardRepositories
from .board_reference import material_block, thread_material
from .discussion_answers import answer_line, read_answer


def board_lines(board: BoardsRow | None) -> str:
    """The board's name and description (cut as a Ticket's is), as a prompt names them."""
    name = board.name if board is not None and board.name else "(unknown)"
    description = board.description if board is not None else ""
    return f"Board: {name}\nBoard description:\n{(description or '(empty)')[:4000]}"


def ticket_briefing(
    repos: BoardRepositories, card_id: str | None, board: BoardsRow | None = None
) -> str:
    """Which ticket the thread is about, as the prompt names it, after the board it is on.

    A card gets its key when a plan is published, so a thread on an unplanned ticket names the id
    instead. Either way the agent is told which ticket it is looking at.
    """
    card = repos.cards.get(card_id) if card_id is not None else None
    if card is None:
        return f"{board_lines(board)}\nTicket: (missing)"
    loop = repos.loops.get(card.loop_id)
    loop_name = loop.name if loop is not None and loop.name else "(unknown)"
    loop_key = loop.key if loop is not None and loop.key else "no key"
    return (
        f"{board_lines(board)}\n"
        f"Loop: {loop_name} ({loop_key})\n"
        f"Ticket: {card.title}\n"
        f"Ticket id: {card.id} (key: {card.ticket_key or 'not keyed yet'})\n"
        f"Priority: {card.priority}\n"
        f"Description:\n{(card.description or '(empty)')[:4000]}"
    )


def board_briefing(board: BoardsRow | None, title: str) -> str:
    """What a thread on the board itself is about, as the prompt names it in place of a Ticket:
    the board's name and description (cut as a Ticket's is) and the thread's title."""
    return f"{board_lines(board)}\nDiscussion on the board, not on a Ticket: {title}"


def quoted(author: str, author_type: str, line: str, content: str) -> str:
    """One message as a prompt quotes it: the answer's one line first, then the prose."""
    lead = f"[{author} · {author_type}]"
    return f"{lead} {line}\n{content[:1500]}" if line else f"{lead} {content[:1500]}"


def transcript(repos: BoardRepositories, discussion_id: str, limit: int = 20) -> str:
    """The thread's latest messages, oldest first, as the prompt quotes them."""
    history = list(reversed(repos.messages.newest(discussion_id, limit=limit)))
    return "\n\n".join(
        quoted(
            entry.author_name,
            entry.author_type,
            answer_line(read_answer(entry.answer_json)),
            entry.content,
        )
        for entry in history
    )


@dataclass(frozen=True, slots=True)
class RoundMaterial:
    """What a round reads of its thread before anyone is asked: the thread, its participants, the
    Ticket's briefing (None on the board itself), its reference material, its transcript and how
    many agent answers earlier rounds produced."""

    thread: DiscussionThreadsRow
    participants: Sequence[DiscussionParticipantsRow]
    ticket: str | None
    reference: str | None
    history: str
    prior_answers: int


def read_round(
    repos: BoardRepositories, discussion_id: str, board: BoardsRow | None
) -> RoundMaterial:
    thread = repos.threads.get(discussion_id)
    if thread is None:
        raise NotFound("Discussion not found")
    participants = repos.participants.for_thread(discussion_id)
    ticket = ticket_briefing(repos, thread.card_id, board) if thread.card_id is not None else None
    # The material the thread was opened with, whatever was approved since.
    reference = material_block(thread_material(repos, thread.id))
    history = transcript(repos, thread.id)
    # Counted before the round runs: a roundtable may only conclude once some earlier round
    # produced answers, otherwise a unanimous first round means everyone guessed alike.
    prior_answers = repos.messages.agent_answers(discussion_id)
    return RoundMaterial(thread, participants, ticket, reference, history, prior_answers)
