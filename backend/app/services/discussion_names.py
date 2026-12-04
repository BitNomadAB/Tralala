"""The names a discussion answer's sign may use although they look like a code symbol.

``plain_text.code_symbol`` reads a lowercase letter followed by an uppercase one (``loopQuestions``)
or ``snake_case`` as code, and a name such as ``BitNomad``, ``GitHub`` or ``MatchMap`` looks the
same. A participant may write a name that the thread or the installation already uses, so for one
answer the known names are:

- the words people and the other participants wrote in the thread before this answer: its title,
  its question and the text of its earlier messages (the answering participant's own messages do
  not count);
- the names of the installation's project boards, its code repositories and its agents.

``known_names`` gathers them, pure; the round engine reads the thread and the registry
(``orchestrator``) and passes them to the answer's check and its repair alike
(``discussion_ask.ask_participant``). Only the code-symbol checks give way to a known name; every
other plain-text rule holds for it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ..db.generated.board import DiscussionMessagesRow, DiscussionThreadsRow
from ..db.generated.registry import AgentsRow, BoardsRow, RepositoriesRow
from .plain_text import known_words


@dataclass(frozen=True, slots=True)
class InstallationNames:
    """The installation's names a sign may use: its project boards, repositories and agents."""

    boards: tuple[str, ...] = ()
    repositories: tuple[str, ...] = ()
    agents: tuple[str, ...] = ()


def installation_names(
    boards: Iterable[BoardsRow],
    repositories: Iterable[RepositoriesRow],
    agents: Iterable[AgentsRow],
) -> InstallationNames:
    """The names of every project board (not the global board), every code repository and every
    agent, enabled or not."""
    return InstallationNames(
        boards=tuple(row.name for row in boards if row.is_global == 0),
        repositories=tuple(row.name for row in repositories),
        agents=tuple(row.name for row in agents),
    )


def known_names(
    thread: DiscussionThreadsRow,
    messages: Sequence[DiscussionMessagesRow],
    participant_id: str,
    installation: InstallationNames,
) -> frozenset[str]:
    """The words a sign of ``participant_id``'s answer may use as names: the thread's title and
    question, the text of every message in ``messages`` that someone else wrote, and the
    installation's names, each split into its words with letter case folded
    (``plain_text.known_words``)."""
    written = (
        message.content for message in messages if message.author_actor_id != participant_id
    )
    return known_words(
        [
            thread.title,
            thread.goal,
            *written,
            *installation.boards,
            *installation.repositories,
            *installation.agents,
        ]
    )


__all__ = ["InstallationNames", "installation_names", "known_names"]
