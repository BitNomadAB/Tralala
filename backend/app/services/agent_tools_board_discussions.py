"""The worker tools for discussions on the board itself: open one, find them, close and reopen.

A discussion on the board has a title and no Ticket. People and several keys ask each other things
there (status, who touches what), with or without the board's local agents: ``open_discussion``
opens one addressed to nobody in particular, with no local agent and no round, and anyone answers
with ``reply_discussion``. ``list_discussions`` finds the board's threads by where they live, their
state, what is new for the caller and who opened them, never with a message's text. The one who
opened a thread closes it (``close_discussion``); the opener or a signed-in person opens it again
(``reopen_discussion``), and the service refuses anyone else (``403 not_opener``).

A question that belongs to no project goes to the global threads (``ask_globally``): the same kind
of discussion, on the one global board, whose id the answer gives, so the other tools work on it.
The organisation's roles (Coordinator, Architect) are started on it at once with one round when any
is set up (``DiscussionService.create``), and the answer says where they stand (``roles``).
Every key with ``discussions:read`` sees it among the notices of its next tool answer, whatever
board that call names, and its opener sees there when someone has answered. The roles' answers point
out where the question belongs (``route``: project boards, repositories, agents); the key that
opened the thread changes that route with ``route_discussion`` (a signed-in person in Tralala), and
another key is refused (``403 not_opener``). A thread routed to project boards reaches only the
keys that work with one of them: they alone see it in their notices (``routed_question``) and
write in it, beside its opener and people (``discussion_route_access``, ``403 routed_elsewhere``).

Each handler is public and typed on the attribute of the composition root it uses
(``BoardDiscussing``), so a unit test runs it with the real service on the typed fakes. Their
catalogue entries are built here too (``board_discussion_tools``) and placed by
``agent_tools.tool_catalog``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Final, Protocol

from ..core.context import ActorContext
from ..core.errors import ValidationFailure
from ..repositories.discussions import ThreadState
from ..schemas.discussions import (
    DiscussionCreate,
    DiscussionRouteSet,
    DiscussionScope,
    DiscussionUpdate,
)
from .agent_tools_args import ToolArguments, ToolResult, required_text, text_or_none, whole_number
from .agent_tools_discussions import (
    OTHERS_WORDS,
    flag,
    privacy,
    thread_state,
    thread_view,
    validated,
)
from .agent_tools_schema import AgentTool, ArgumentSchema, object_schema, string_argument
from .conversation_plain import CONVERSATION_PLAIN_RULE, FOR_AI_DESCRIPTION, FOR_YOU_DESCRIPTION
from .discussion_reading import DiscussionFilters
from .discussion_titles import TITLE_RULE

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from .discussions import DiscussionEntry, DiscussionService

LIST_DEFAULT = 50
LIST_LIMIT = 100
# How many threads list_discussions reads before it keeps the unread or own ones; a guard.
FILTER_WINDOW = 500
SCOPES: Final[Mapping[str, DiscussionScope]] = {"board": "board", "ticket": "ticket"}
STATES: Final[Mapping[str, ThreadState]] = {"open": "open", "closed": "closed"}
OPEN_NEXT_STEP: Final = (
    "Others find the thread with list_discussions and answer with reply_discussion; read their "
    "answers with read_discussion."
)
GLOBAL_NEXT_STEP: Final = (
    "Other keys see the thread in the notices of their next tool answer, and people in Global "
    "threads; they answer with reply_discussion and this board_id. Once it is routed to project "
    "boards, only the keys that work with one of them do. Your next tool answer after theirs "
    "names it in notices: read it with read_discussion and close it with close_discussion."
)
ROUTED_REACH: Final = (
    "Once it is routed to project boards, only a key whose tool calls named one of them within "
    "the installation's window (14 days unless set) sees it in its notices (routed_question), and "
    "any other key that writes in it is refused with 403 routed_elsewhere; its opener and people "
    "never are."
)
GLOBAL_PLACE: Final = (
    "A global thread is the place to ask what belongs to no project, and to tell everyone that a "
    "shared resource is busy or a service is not available."
)
CLOSE_DISCUSSION_RULE: Final = (
    "Close every discussion you opened with close_discussion as soon as you have your answer, so "
    "other keys do not keep receiving open_question notices."
)


class BoardDiscussing(Protocol):
    """What the tools for discussions on the board use of the composition root."""

    @property
    def discussion(self) -> DiscussionService: ...


def _choice[Value](args: ToolArguments, key: str, choices: Mapping[str, Value]) -> Value | None:
    value = text_or_none(args.get(key))
    if value is None:
        return None
    chosen = choices.get(value)
    if chosen is None:
        raise ValidationFailure(
            f"{key} must be one of " + ", ".join(choices),
            details={"argument": key, "choices": list(choices)},
        )
    return chosen


def listed_row(entry: DiscussionEntry) -> ToolResult:
    """One thread as list_discussions names it: where it lives and stands and whether it is
    private (a private one with its question and members, ``privacy``), never what was said; a
    global thread also says where the organisation's roles stand (``roles``). The service lists
    a private thread only for its participants among the keys."""
    row: ToolResult = {
        "discussion_id": entry["id"],
        "title": entry["title"],
        "status": entry["status"],
        "state": thread_state(entry["status"]),
        **privacy(entry),
        "card_id": entry.get("card_id"),
        "ticket_key": entry.get("ticket_key"),
        "opened_by": entry.get("created_by_name"),
        "opened_by_me": bool(entry.get("opened_by_me")),
        "last_activity_at": entry.get("last_activity_at"),
        "message_count": entry.get("message_count"),
        "reply_count": entry.get("reply_count", 0),
        "last_reply_by": entry.get("last_reply_by"),
        "unread": bool(entry.get("unread")),
    }
    if "roles" in entry:
        row["roles"] = entry["roles"]
    if "route" in entry:
        row["route"] = entry["route"]
    return row


def open_discussion(
    services: BoardDiscussing, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("discussions:write")
    board_id = required_text(args, "board_id")
    title = required_text(args, "title")
    for_ai = required_text(args, "for_ai")
    for_you = required_text(args, "for_you")
    payload = validated(
        DiscussionCreate,
        {
            "title": title,
            "goal": for_ai,
            "human_goal": for_you,
            "mode": "manual",
            "participant_ids": [],
        },
        {"goal": "for_ai", "human_goal": "for_you"},
    )
    created = services.discussion.create(
        actor, board_id, payload, ticket=text_or_none(args.get("ticket"))
    )
    view = thread_view(created)
    view["next_step"] = OPEN_NEXT_STEP
    return view


def ask_globally(services: BoardDiscussing, actor: ActorContext, args: ToolArguments) -> ToolResult:
    actor.require("discussions:write")
    title = required_text(args, "title")
    for_ai = required_text(args, "for_ai")
    for_you = required_text(args, "for_you")
    payload = validated(
        DiscussionCreate,
        {
            "title": title,
            "goal": for_ai,
            "human_goal": for_you,
            "mode": "manual",
            "participant_ids": [],
        },
        {"goal": "for_ai", "human_goal": "for_you"},
    )
    board_id, created = services.discussion.create_global(actor, payload)
    return {
        "discussion_id": created["id"],
        "board_id": board_id,
        "title": created["title"],
        "status": created["status"],
        "state": thread_state(created["status"]),
        "roles": created.get("roles"),
        "next_step": GLOBAL_NEXT_STEP,
    }


def list_discussions(
    services: BoardDiscussing, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("discussions:read")
    board_id = required_text(args, "board_id")
    scope = _choice(args, "scope", SCOPES)
    state = _choice(args, "state", STATES)
    unread = bool(flag(args, "unread"))
    mine = bool(flag(args, "mine"))
    limit = whole_number(args, "limit", default=LIST_DEFAULT, maximum=LIST_LIMIT)
    narrowed = unread or mine
    entries = services.discussion.list(
        board_id,
        DiscussionFilters(scope=scope, state=state),
        limit=FILTER_WINDOW if narrowed else limit + 1,
        reader=actor,
    )
    kept = [
        entry
        for entry in entries
        if (not unread or entry.get("unread")) and (not mine or entry.get("opened_by_me"))
    ]
    return {
        "board_id": board_id,
        "discussions": [listed_row(entry) for entry in kept[:limit]],
        "more": len(kept) > limit,
    }


def close_discussion(
    services: BoardDiscussing, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("discussions:write")
    board_id = required_text(args, "board_id")
    discussion_id = required_text(args, "discussion_id")
    return thread_view(services.discussion.close(actor, board_id, discussion_id=discussion_id))


def reopen_discussion(
    services: BoardDiscussing, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("discussions:write")
    board_id = required_text(args, "board_id")
    discussion_id = required_text(args, "discussion_id")
    return thread_view(services.discussion.reopen(actor, board_id, discussion_id=discussion_id))


def edit_discussion(
    services: BoardDiscussing, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("discussions:write")
    board_id = required_text(args, "board_id")
    discussion_id = required_text(args, "discussion_id")
    fields: dict[str, object] = {}
    if args.get("title") is not None:
        fields["title"] = args["title"]
    if args.get("for_ai") is not None:
        fields["goal"] = args["for_ai"]
    if args.get("for_you") is not None:
        fields["human_goal"] = args["for_you"]
    payload = validated(DiscussionUpdate, fields, {"goal": "for_ai", "human_goal": "for_you"})
    return thread_view(
        services.discussion.edit(actor, board_id, discussion_id=discussion_id, payload=payload)
    )


def delete_discussion(
    services: BoardDiscussing, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("discussions:write")
    board_id = required_text(args, "board_id")
    discussion_id = required_text(args, "discussion_id")
    return services.discussion.delete(actor, board_id, discussion_id=discussion_id)


ROUTE_ARGUMENTS: Final = ("boards", "repositories", "agents")


def route_discussion(
    services: BoardDiscussing, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    actor.require("discussions:write")
    board_id = required_text(args, "board_id")
    discussion_id = required_text(args, "discussion_id")
    payload = validated(
        DiscussionRouteSet,
        {key: args[key] for key in ROUTE_ARGUMENTS if args.get(key) is not None},
        {},
    )
    return thread_view(
        services.discussion.set_route(actor, board_id, discussion_id=discussion_id, payload=payload)
    )


def _names_argument(description: str) -> ArgumentSchema:
    return {
        "type": "array",
        "items": {"type": "string"},
        "description": f"{description}, at most three",
    }


def _flag_argument(description: str) -> ArgumentSchema:
    return {"type": "boolean", "description": description}


def board_discussion_tools(board_id: ArgumentSchema) -> list[AgentTool]:
    """The catalogue entries of the tools for discussions on the board, in catalogue order."""
    discussion_id = string_argument("Discussion identifier from list_discussions or ask_agents")
    return [
        AgentTool(
            name="open_discussion",
            description=(
                "Open a discussion on the board itself, with a title and a question and no "
                "Ticket, addressed to nobody in particular: no local agent takes part and no "
                "round runs. People and other keys find it with list_discussions and answer with "
                "reply_discussion. "
                + CONVERSATION_PLAIN_RULE
                + " "
                + CLOSE_DISCUSSION_RULE
                + " "
                + OTHERS_WORDS
            ),
            scopes=("discussions:write",),
            input_schema=object_schema(
                {
                    "board_id": board_id,
                    "title": string_argument(TITLE_RULE),
                    "for_ai": string_argument(FOR_AI_DESCRIPTION),
                    "for_you": string_argument(FOR_YOU_DESCRIPTION),
                    "ticket": string_argument(
                        "Optional Ticket id or key on the board the question points at"
                    ),
                },
                required=["board_id", "title", "for_ai", "for_you"],
            ),
            handler=open_discussion,
        ),
        AgentTool(
            name="ask_globally",
            description=(
                "Ask a question that belongs to no project, under a title, in the global threads: "
                "a discussion on the global board, which list_boards names as global_board. The "
                "organisation's roles (Coordinator, Architect) answer it with one round when any "
                "is set up; roles in the answer says whether they are answering, none is set up "
                "(no_roles: people and other keys answer) or they could not start. "
                + GLOBAL_PLACE
                + " The answer gives discussion_id "
                "and board_id, and the discussion tools work on that board as on any other. Every "
                "other key that reads discussions sees the thread in the notices of its next tool "
                "answer, and your own next answer after a reply names it there. "
                + CONVERSATION_PLAIN_RULE
                + " "
                + CLOSE_DISCUSSION_RULE
                + " "
                + ROUTED_REACH
                + " "
                "Before the global board exists the call is refused with 404 "
                "global_board_missing. " + OTHERS_WORDS
            ),
            scopes=("discussions:write",),
            input_schema=object_schema(
                {
                    "title": string_argument(TITLE_RULE),
                    "for_ai": string_argument(FOR_AI_DESCRIPTION),
                    "for_you": string_argument(FOR_YOU_DESCRIPTION),
                },
                required=["title", "for_ai", "for_you"],
            ),
            handler=ask_globally,
        ),
        AgentTool(
            name="list_discussions",
            description=(
                "List a board's discussions, newest activity first: id, title, status, state "
                "(open or closed), the Ticket if any, who opened it and whether you did, the "
                "last activity, the message count, how many messages anyone but the opener wrote "
                "(reply_count) and who wrote the newest (last_reply_by: name and type, null "
                "before any), whether something is new for you (unread) and whether it is "
                "private (private; a private one with its question, id and title, and its members "
                "by kind and name). A private thread is listed only to its participants among the "
                "keys. Never a message's text; read one with read_discussion. " + OTHERS_WORDS
            ),
            scopes=("discussions:read",),
            input_schema=object_schema(
                {
                    "board_id": board_id,
                    "scope": string_argument(
                        "Optional: board (no Ticket) or ticket (on a Ticket); both unless given"
                    ),
                    "state": string_argument("Optional: open or closed; both unless given"),
                    "unread": _flag_argument("Only the threads with something new for you"),
                    "mine": _flag_argument("Only the threads you opened"),
                    "limit": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": LIST_LIMIT,
                        "description": f"At most this many threads; {LIST_DEFAULT} unless given",
                    },
                },
                required=["board_id"],
            ),
            handler=list_discussions,
        ),
        AgentTool(
            name="close_discussion",
            description=(
                "Close a discussion you opened: it starts no round from then on and still takes "
                "comments, each marked as written after the close. Nothing is deleted. Anyone "
                "else is refused with 403 not_opener."
            ),
            scopes=("discussions:write",),
            input_schema=object_schema(
                {"board_id": board_id, "discussion_id": discussion_id},
                required=["board_id", "discussion_id"],
            ),
            handler=close_discussion,
        ),
        AgentTool(
            name="reopen_discussion",
            description=(
                "Open a closed discussion again. The one who opened it or a signed-in person may; "
                "another key is refused with 403 not_opener, and in a global thread routed to "
                "project boards a key that works with none of them with 403 routed_elsewhere."
            ),
            scopes=("discussions:write",),
            input_schema=object_schema(
                {"board_id": board_id, "discussion_id": discussion_id},
                required=["board_id", "discussion_id"],
            ),
            handler=reopen_discussion,
        ),
        AgentTool(
            name="edit_discussion",
            description=(
                "Edit the title or opening question of a discussion thread that went wrong. "
                "A key may only edit a thread it opened before anyone else replied and before "
                "any run started (403 not_opener or discussion_has_activity otherwise). "
                "When editing the opening text, provide both for_ai and for_you. "
                "Decided threads and read-only Loops are refused with 409."
            ),
            scopes=("discussions:write",),
            input_schema=object_schema(
                {
                    "board_id": board_id,
                    "discussion_id": discussion_id,
                    "title": string_argument(
                        "Optional new title. " + TITLE_RULE + "; on a Ticket only the length counts"
                    ),
                    "for_ai": string_argument(
                        "Optional new technical version. " + FOR_AI_DESCRIPTION
                    ),
                    "for_you": string_argument(
                        "Required when changing for_ai. " + FOR_YOU_DESCRIPTION
                    ),
                },
                required=["board_id", "discussion_id"],
            ),
            handler=edit_discussion,
        ),
        AgentTool(
            name="delete_discussion",
            description=(
                "Soft-delete a discussion thread that was created by mistake so it disappears "
                "from lists, search and notices while preserving audit history. A key may only "
                "delete a thread it opened before anyone else replied and before any run started "
                "(403 not_opener or discussion_has_activity otherwise). Decided threads, active "
                "runs and read-only Loops are refused with 409."
            ),
            scopes=("discussions:write",),
            input_schema=object_schema(
                {"board_id": board_id, "discussion_id": discussion_id},
                required=["board_id", "discussion_id"],
            ),
            handler=delete_discussion,
        ),
        AgentTool(
            name="route_discussion",
            description=(
                "Change where a global thread is routed: the project boards, code repositories "
                "and registered agents its question belongs to, at most three of each, by name "
                "(a board or agent also by id, a repository also by address). Leave all three "
                "out to clear the route, so the thread stays global. The organisation's roles "
                "point out a route in their answers (route on the thread, routing on each of "
                "their messages); the one who opened the thread, or a person, decides. Only the "
                "key that opened it may; another key is refused with 403 not_opener. A name "
                "Tralala does not know is refused with 422 route_unknown, a thread outside the "
                "global threads with 409 route_not_global. A routed agent with an address of its "
                "own joins the thread, so the next round asks it. " + ROUTED_REACH
            ),
            scopes=("discussions:write",),
            input_schema=object_schema(
                {
                    "board_id": board_id,
                    "discussion_id": discussion_id,
                    "boards": _names_argument("Project boards by name or id"),
                    "repositories": _names_argument("Code repositories by name, address or id"),
                    "agents": _names_argument("Registered agents by name or id"),
                },
                required=["board_id", "discussion_id"],
            ),
            handler=route_discussion,
        ),
    ]


__all__ = [
    "CLOSE_DISCUSSION_RULE",
    "GLOBAL_NEXT_STEP",
    "GLOBAL_PLACE",
    "ROUTED_REACH",
    "BoardDiscussing",
    "ask_globally",
    "board_discussion_tools",
    "close_discussion",
    "delete_discussion",
    "edit_discussion",
    "list_discussions",
    "listed_row",
    "open_discussion",
    "reopen_discussion",
    "route_discussion",
]
