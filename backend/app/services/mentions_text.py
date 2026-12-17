"""The text side of a mention: which agents a comment mentions, and an agent's answer held to what
a comment may be."""

from __future__ import annotations

from ..schemas.common import COMMENT_MAX_CHARS

CUT_NOTE = "\n\n[Cut: the agent's answer had {chars} characters; a comment holds at most {limit}.]"
"""The end of an answer cut to fit a comment, so a reader sees that its end is missing."""


def extract_mentions(content: str, agents: list[dict[str, str]]) -> list[dict[str, str]]:
    """Return the mentioned agents in order of appearance, without duplicates.

    ``@[Agent Name]`` is the unambiguous form the UI inserts; bare ``@Name`` also works when it
    matches an enabled agent name exactly (longest name wins). An ``@`` inside a word, as in an
    e-mail address, is not a mention.
    """
    by_name = {str(agent["name"]).casefold(): agent for agent in agents}
    ordered = sorted(agents, key=lambda agent: len(str(agent["name"])), reverse=True)
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    index = 0
    while True:
        index = content.find("@", index)
        if index < 0:
            break
        before = content[index - 1] if index else ""
        if before and (before.isalnum() or before in "._-"):
            index += 1
            continue
        rest = content[index + 1 :]
        resolved = None
        if rest.startswith("["):
            end = rest.find("]")
            if end > 0:
                resolved = by_name.get(rest[1:end].strip().casefold())
        if resolved is None:
            for agent in ordered:
                name = str(agent["name"])
                if rest[: len(name)].casefold() != name.casefold():
                    continue
                following = rest[len(name) : len(name) + 1]
                if following and (following.isalnum() or following in "_-."):
                    continue
                resolved = agent
                break
        if resolved is not None and resolved["id"] not in seen:
            seen.add(resolved["id"])
            found.append(resolved)
        index += 1
    return found


def comment_answer(text: object) -> str | None:
    """The agent's answer as a comment holds it: stripped, cut to ``COMMENT_MAX_CHARS`` with a
    note that says so when it is longer, or None when there is no text to post."""
    answer = text.strip() if isinstance(text, str) else ""
    if not answer:
        return None
    if len(answer) <= COMMENT_MAX_CHARS:
        return answer
    note = CUT_NOTE.format(chars=len(answer), limit=COMMENT_MAX_CHARS)
    kept = answer[: COMMENT_MAX_CHARS - len(note)].rstrip()
    return f"{kept}{note}"
