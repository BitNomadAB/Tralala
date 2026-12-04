"""The names a discussion answer's sign may use although they look like a code symbol.

``plain_text.code_symbol`` reads a lowercase letter followed by an uppercase one (``loopQuestions``)
or ``snake_case`` as code, and a name such as ``BitNomad``, ``GitHub`` or ``MatchMap`` looks the
same. A participant may write a name that the thread or the installation already uses, so for one
answer the known names are:

- the words people and keys wrote in the thread before this answer: its title, its question and
  the text of their messages. A message a role agent of the thread wrote (``role_message``: an
  agent's message whose author is one of the thread's participants) contributes nothing: its sign
  was checked already, and its reasoning is text for the AI that may hold code symbols;
- the names of the installation's project boards, its code repositories and its agents.

``known_names`` gathers them, pure; the round engine reads the thread and the registry
(``orchestrator``) and passes them to the answer's check and its repair alike
(``discussion_ask.ask_participant``). Only the code-symbol checks give way to a known name; every
other plain-text rule holds for it.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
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


def role_message(message: DiscussionMessagesRow, role_ids: Collection[str]) -> bool:
    """Whether a role agent of the thread wrote ``message``: an agent's message whose author is one
    of the thread's participants (``role_ids``, their ``participant_id``). A key also writes as
    ``author_type`` ``agent``, but under its own actor id, which is never a participant's."""
    return message.author_type == "agent" and message.author_actor_id in role_ids


def known_names(
    thread: DiscussionThreadsRow,
    messages: Sequence[DiscussionMessagesRow],
    role_ids: Collection[str],
    installation: InstallationNames,
) -> frozenset[str]:
    """The words a sign may use as names: the thread's title and question, the text of every
    message in ``messages`` that a person or a key wrote (not a role agent of the thread, whose
    ids are ``role_ids``), and the installation's names, each split into its words with letter
    case folded (``plain_text.known_words``)."""
    written = (message.content for message in messages if not role_message(message, role_ids))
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


__all__ = ["InstallationNames", "installation_names", "known_names", "role_message"]
