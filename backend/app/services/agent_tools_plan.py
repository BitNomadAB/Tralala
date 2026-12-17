"""The worker tools that hand in a Loop's analysis and RoadMap (``write_analysis``,
``write_roadmap``) and the brief a person reads of either (``write_brief``, or the optional
``brief`` of the other two).

A connected worker may hold its organisation's own sources, policies and decisions that a board
agent does not, so it may write the brief itself: with ``brief`` the candidate's human view is that
brief and no board agent is asked; ``write_brief`` rewrites the brief of the current technical
revision. Either way the brief is held to the rules every brief keeps
(``loop_documents_human``; an analysis brief that breaks its sign answers ``422 brief_invalid``,
one message per field and rule), and over an approval a token is refused (the gate below).

A worker writes its own analysis and plan, and they go through the one route Tralala already has
for a candidate, ``LoopDocumentService.submit_candidate``: the same schemas (``AnalysisPayload``,
``PlanPayload``), the same validation, the same rendering of the human view and the same approval
by a person. The tools only make that route usable for a model:

- the payload is parsed here, so a schema error answers one ``loc: message`` line per error;
- a Phase or Ticket id that is not a UUID (``p1``, ``t3``) becomes ``uuid5`` of the Loop and the id,
  so a model can write readable ids and a second submission with the same ids keeps the same
  Phases and Tickets; an error about an id names the id the model wrote, and so does a refused
  face (``422 face_invalid``, one message per problem naming the Ticket, the field and the rule);
- the revision records who handed it in and that it came through MCP.

A token never replaces an approved analysis or RoadMap: ``submit_candidate`` refuses it, so REST
and MCP share the rule, and ``write_brief`` meets the same refusal over an approval. The tools
answer it with ``details.decision_link``, the address of that document in the Loop's Plan tab,
where the person requests changes or resets it (``over_approval``). A document handed in that
waits for a person's review is answered with ``decision_link`` too, the same address, where the
person approves it or asks for changes (``review_link``). Parsing what a worker hands in lives in
``agent_tools_plan_payload`` and these answers in ``agent_tools_plan_answers``. The handlers are
public and typed on ``PlanWriting``, the attributes of the composition root they use, so a unit
test runs them with the real service on the fakes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from ..core.context import ActorContext
from ..core.errors import ApiError, ValidationFailure
from ..schemas.briefs import BRIEF_KINDS, BriefWrite, HumanBrief, HumanBriefWriter, RoadmapBrief
from ..schemas.loop_documents import AnalysisPayload, PlanPayload
from .agent_tools_args import ToolArguments, ToolResult, required_text, text_or_none
from .agent_tools_plan_answers import (
    brief_answer,
    documents_answer,
    over_approval,
    plan_id,
    review_link,
)
from .agent_tools_plan_instructions import CHECK_FIRST, HAND_IN, INSTRUCTIONS_NOTE
from .agent_tools_plan_payload import (
    map_plan_ids,
    original_face_error,
    original_ids,
    parse_brief,
    parse_payload,
    parse_submission,
)
from .agent_tools_schema import (
    AgentTool,
    ArgumentSchema,
    model_argument,
    object_schema,
    string_argument,
)
from .loop_documents_human_limits import SIGN_QUESTION_EXAMPLE
from .ticket_face import FACE_INVALID, FACE_STEP_BAD, FACE_STEP_GOOD

if TYPE_CHECKING:  # the composition root imports this module lazily, so keep the cycle out
    from ..core.config import Settings
    from .loop_documents import LoopDocumentService
    from .loop_generation_instructions import WritingInstructions


class Instructions(Protocol):
    """``LoopGenerationService`` as the plan tools read it: the instructions a board agent works
    under, and the check that holds a worker's document to them."""

    def instructions(
        self, actor: ActorContext, board_id: str, *, loop_id: str, purpose: str
    ) -> WritingInstructions: ...

    def require_instructions(
        self,
        actor: ActorContext,
        board_id: str,
        *,
        loop_id: str,
        purpose: str,
        given: str | None,
    ) -> str: ...


class PlanInstructions(Protocol):
    """What ``read_instructions`` uses of the composition root."""

    @property
    def loop_generation(self) -> Instructions: ...


class PlanWriting(PlanInstructions, Protocol):
    """What ``write_analysis``, ``write_roadmap`` and ``write_brief`` use of the composition root:
    the documents, the instructions a worker's document is held to, and the settings that make
    the address of a person's decision absolute."""

    @property
    def loop_document(self) -> LoopDocumentService: ...

    @property
    def settings(self) -> Settings: ...


def _provenance(actor: ActorContext, instructions_id: str) -> dict[str, object]:
    """Who handed the document in, and the instructions it was written to, as a run keeps the
    system prompt it worked under."""
    return {
        "submitted": True,
        "through": "mcp",
        "author": actor.actor_name,
        "actor_id": actor.actor_id,
        "instructions_id": instructions_id,
    }


def _instructions(
    services: PlanInstructions,
    actor: ActorContext,
    args: ToolArguments,
    purpose: str,
) -> str:
    """The current instructions' id for ``purpose``, which the worker's ``instructions_id`` must
    be: refused without it or when the instructions changed since it was read."""
    return services.loop_generation.require_instructions(
        actor,
        required_text(args, "board_id"),
        loop_id=required_text(args, "loop_id"),
        purpose=purpose,
        given=text_or_none(args.get("instructions_id")),
    )


def write_analysis(services: PlanWriting, actor: ActorContext, args: ToolArguments) -> ToolResult:
    """The worker's analysis as the Loop's analysis candidate, both views written."""
    actor.require("loops:generate")
    board_id = required_text(args, "board_id")
    loop_id = required_text(args, "loop_id")
    analysis = parse_payload(AnalysisPayload, args, "analysis")
    brief = parse_brief(HumanBrief, args, "analysis")
    instructions_id = _instructions(services, actor, args, "analysis")
    submission = parse_submission(
        {
            "kind": "analysis",
            "analysis": analysis,
            "analysis_brief": brief,
            "expected_info_revision_id": text_or_none(args.get("expected_info_revision_id")),
            "provenance": _provenance(actor, instructions_id),
        }
    )
    try:
        view = services.loop_document.submit_candidate(
            actor, board_id, loop_id=loop_id, payload=submission
        )
    except ApiError as refusal:
        if refusal.code != "human_action_required":
            raise
        raise over_approval(
            refusal,
            "analysis",
            board_id=board_id,
            loop_id=loop_id,
            public_url=services.settings.public_url,
        ) from None
    return {
        **documents_answer(view, ("info", "analysis_ai", "analysis")),
        "brief": brief_answer(view, "analysis"),
        "next_step": (
            "Check read_loop. On Fasttrack with autopilot, a current complete analysis is "
            "enough for write_roadmap. Otherwise ask your person to approve the analysis "
            "in the Analysis tab or through an enabled decision tool before write_roadmap."
        ),
        "decision_link": review_link(
            view,
            "analysis",
            board_id=board_id,
            loop_id=loop_id,
            public_url=services.settings.public_url,
        ),
    }


def write_roadmap(services: PlanWriting, actor: ActorContext, args: ToolArguments) -> ToolResult:
    """The worker's RoadMap as the Loop's RoadMap candidate, its plan registered as a draft."""
    actor.require("loops:generate")
    board_id = required_text(args, "board_id")
    loop_id = required_text(args, "loop_id")
    plan, id_map = map_plan_ids(parse_payload(PlanPayload, args, "plan"), loop_id)
    brief = parse_brief(RoadmapBrief, args, "RoadMap")
    instructions_id = _instructions(services, actor, args, "roadmap")
    submission = parse_submission(
        {
            "kind": "roadmap",
            "plan": plan,
            "roadmap_brief": brief,
            "expected_analysis_revision_id": text_or_none(
                args.get("expected_analysis_revision_id")
            ),
            "provenance": _provenance(actor, instructions_id),
        }
    )
    try:
        view = services.loop_document.submit_candidate(
            actor, board_id, loop_id=loop_id, payload=submission
        )
    except ValidationFailure as error:
        if error.code == FACE_INVALID:
            raise original_face_error(error, id_map) from None
        if error.code != "invalid_dependency_graph" or error.details is None:
            raise
        raise ValidationFailure(
            error.message, code=error.code, details=original_ids(error.details, id_map)
        ) from None
    except ApiError as refusal:
        if refusal.code != "human_action_required":
            raise
        raise over_approval(
            refusal,
            "roadmap",
            board_id=board_id,
            loop_id=loop_id,
            public_url=services.settings.public_url,
        ) from None
    auto_published = view["documents"]["roadmap"]["state"] == "approved"
    result: ToolResult = {
        **documents_answer(view, ("roadmap_ai", "roadmap")),
        "plan": {
            "plan_id": plan_id(view),
            "phases": len(plan.phases),
            "tickets": sum(len(phase.tickets) for phase in plan.phases),
        },
        "id_map": id_map,
        "brief": brief_answer(view, "roadmap"),
        "next_step": (
            "The RoadMap was auto-published on this Fasttrack board. List the Tickets with "
            "list_tickets and start working."
            if auto_published
            else (
                "A person reviews the RoadMap in the Loop's RoadMap tab; the approval publishes "
                "the Tickets with their keys, which read_loop then lists."
            )
        ),
        "decision_link": (
            None
            if auto_published
            else review_link(
                view,
                "roadmap",
                board_id=board_id,
                loop_id=loop_id,
                public_url=services.settings.public_url,
            )
        ),
    }
    if auto_published:
        result["auto_published"] = True
    return result


def write_brief(services: PlanWriting, actor: ActorContext, args: ToolArguments) -> ToolResult:
    """The worker's brief for people as the human view of the current technical revision."""
    actor.require("loops:generate")
    board_id = required_text(args, "board_id")
    loop_id = required_text(args, "loop_id")
    kind = required_text(args, "kind")
    if kind not in BRIEF_KINDS:
        raise ValidationFailure(
            "kind is analysis or roadmap", details={"argument": "kind", "allowed": [*BRIEF_KINDS]}
        )
    brief: HumanBrief | RoadmapBrief = (
        parse_payload(HumanBrief, args, "brief")
        if kind == "analysis"
        else parse_payload(RoadmapBrief, args, "brief")
    )
    _instructions(services, actor, args, f"{kind}_human")
    write = BriefWrite.model_validate(
        {
            "kind": kind,
            "brief": brief,
            "expected_revision_id": text_or_none(args.get("expected_revision_id")),
        }
    )
    try:
        view = services.loop_document.write_brief(
            actor, board_id, loop_id=loop_id, write=write, through="mcp"
        )
    except ApiError as refusal:
        if refusal.code != "human_action_required":
            raise
        raise over_approval(
            refusal,
            kind,
            board_id=board_id,
            loop_id=loop_id,
            public_url=services.settings.public_url,
        ) from None
    scope = "analysis" if kind == "analysis" else "RoadMap"
    return {
        **documents_answer(view, (f"{kind}_ai", kind)),
        "brief": brief_answer(view, kind),
        "next_step": (
            f"A person reads the brief in the Loop's {scope} tab (For people) and decides; "
            "writing a brief approves nothing."
        ),
    }


def read_instructions(
    services: PlanInstructions, actor: ActorContext, args: ToolArguments
) -> ToolResult:
    """The instructions a board agent works under for one purpose, for a worker that writes the
    document itself, with how to use them and where the answer goes. For an analysis or a RoadMap
    the answer starts with the repositories a board agent reads and the check a worker makes for
    them first; a brief reads the document, not the code."""
    actor.require("loops:generate")
    board_id = required_text(args, "board_id")
    loop_id = required_text(args, "loop_id")
    purpose = required_text(args, "purpose")
    view = services.loop_generation.instructions(actor, board_id, loop_id=loop_id, purpose=purpose)
    answer: ToolResult = {}
    if view["repositories"] is not None:
        answer["check_first"] = CHECK_FIRST
        answer["repositories"] = view["repositories"]
    answer.update({key: value for key, value in view.items() if key != "repositories"})
    return {**answer, "how_to_use": INSTRUCTIONS_NOTE, "hand_in": HAND_IN[purpose]}


def plan_tools(
    board_id: ArgumentSchema,
) -> tuple[AgentTool, AgentTool, AgentTool, AgentTool]:
    """The catalogue entries of ``read_instructions``, ``write_analysis``, ``write_roadmap`` and
    ``write_brief``."""
    analysis, analysis_definitions = model_argument(
        AnalysisPayload,
        "The analysis as one JSON object, written in the order of its fields: outcome, "
        "scope, findings with technical_detail and plain_language, recommendation and the rest",
    )
    plan, plan_definitions = model_argument(
        PlanPayload,
        "The RoadMap as one JSON object: a summary and the Phases in order with their Tickets; "
        "a Ticket a person must do has required_actor human, a reason and instructions",
    )
    human_brief, human_definitions = model_argument(
        HumanBriefWriter,
        "Your brief for the person who decides (the human view), required with the analysis: "
        "written to read_instructions' brief_instructions, naming in finding_ids every risk, "
        "blocker, legal, security, question and decision finding; plain text without ids, paths "
        "or code. It is a sign: verdict_line in at most 20 words, at most 3 obstacles, 3 pros "
        "and 3 cons, at most 5 decisions with each question on one line, and size (small, medium "
        "or large, with one sentence); every item at most 140 characters. A question, for "
        f'example: "{SIGN_QUESTION_EXAMPLE}" A brief that breaks the sign is refused with '
        "brief_invalid, one message per field and rule",
    )
    roadmap_brief, roadmap_definitions = model_argument(
        RoadmapBrief,
        "Your brief of the RoadMap for the person who approves it, required with the plan: "
        "written to read_instructions' brief_instructions, its goal, what is true when the plan "
        "is done, in one line of at most 20 words, plain text without ids, paths or code. The "
        "page shows the Phases and Tickets from the plan and counts them",
    )
    loop_id = string_argument("Loop identifier from read_board or create_loop")
    instructions_id = string_argument(
        "The instructions_id read_instructions answered for this purpose: the document is "
        "refused without it (instructions_required) and when the instructions changed since "
        "(instructions_changed)"
    )
    read_instructions_tool = AgentTool(
        name="read_instructions",
        description=(
            "Read the instructions a board agent works under before you write an analysis, a "
            "RoadMap or a brief for people yourself: word for word the role of the agent the "
            "Loop would use, the rules and the JSON schema, and for a RoadMap the Ticket faces "
            "the owner approved last as examples. Purpose analysis or roadmap answers the "
            "document's instructions and, as brief_instructions, those of its brief for people, "
            "which you write with it, and the board's current reference material, and starts "
            "with the board's repositories and how to check that you have them on your machine "
            "first; analysis_human or roadmap_human answers "
            "the brief's alone, for write_brief. Your own document is held to the same schema "
            "and checks either way; these instructions make it written the same way."
        ),
        scopes=("loops:generate",),
        input_schema=object_schema(
            {
                "board_id": board_id,
                "loop_id": loop_id,
                "purpose": string_argument("analysis, analysis_human, roadmap or roadmap_human"),
            },
            required=["board_id", "loop_id", "purpose"],
        ),
        handler=read_instructions,
    )
    write_analysis_tool = AgentTool(
        name="write_analysis",
        description=(
            "Hand in your own analysis of a Loop that has Info, in Tralala's structure: the "
            "same schema, validation, rendering and review as an analysis a board agent "
            "writes. Write it to the instructions that agent works under: read_instructions "
            "with purpose analysis, which also answers those of its brief, and hand in the "
            "instructions_id it answers. technical_detail is "
            "for engineers; plain_language is for a project manager and every risk, blocker, "
            "legal, security or question finding needs it. brief, your decision brief for "
            "people, is required and is the human view. Check read_loop for autopilot or "
            "use decision_link for review. An approved "
            "analysis is replaced only after that person requests changes or resets it."
        ),
        scopes=("loops:generate",),
        input_schema=object_schema(
            {
                "board_id": board_id,
                "loop_id": loop_id,
                "analysis": analysis,
                "brief": human_brief,
                "instructions_id": instructions_id,
                "expected_info_revision_id": string_argument(
                    "Optional Info revision id you wrote from (read_loop); a mismatch returns "
                    "document_stale"
                ),
            },
            required=["board_id", "loop_id", "analysis", "brief", "instructions_id"],
            definitions={**analysis_definitions, **human_definitions},
        ),
        handler=write_analysis,
    )
    write_roadmap_tool = AgentTool(
        name="write_roadmap",
        description=(
            "Hand in your RoadMap after analysis approval or under autopilot. The Phases in "
            "order with their Tickets, in the same schema, validation and review as a "
            "generated RoadMap. Write it to the instructions a board agent works under: "
            "read_instructions with purpose roadmap, which also answers those of its brief, and "
            "hand in the instructions_id it answers. Ids may "
            "be short (p1, t1): they become stable UUIDs, listed in id_map, so the same ids "
            "keep the same Tickets when you hand it in again; a brief may use the same short "
            "ids. Every Ticket ends with its face for people: "
            "summary of at most 20 words, why and if_skipped in at most 3 sentences each, at "
            "most 3 pros and 3 cons, and 1 to 5 steps saying what changes for the person (a "
            "Ticket that needs more is split), all plain text without file paths, code symbols "
            "or ids. "
            f'Step, good: "{FACE_STEP_GOOD}" Step, bad: "{FACE_STEP_BAD}" '
            "A face that breaks this is refused with face_invalid, one message per Ticket, "
            "field and rule. A valid plan publishes the Tickets automatically under "
            "analysis_gate or autopilot on Fasttrack boards. Otherwise use decision_link "
            "for the person's review."
        ),
        scopes=("loops:generate",),
        input_schema=object_schema(
            {
                "board_id": board_id,
                "loop_id": loop_id,
                "plan": plan,
                "brief": roadmap_brief,
                "instructions_id": instructions_id,
                "expected_analysis_revision_id": string_argument(
                    "Optional technical analysis (analysis_ai) revision id you planned from; "
                    "a mismatch returns document_stale"
                ),
            },
            required=["board_id", "loop_id", "plan", "brief", "instructions_id"],
            definitions={**plan_definitions, **roadmap_definitions},
        ),
        handler=write_roadmap,
    )
    write_brief_tool = AgentTool(
        name="write_brief",
        description=(
            "Write the brief for people (the human view) of the Loop's current analysis or "
            "RoadMap, for example from your organisation's own sources: can it be done, what "
            "stands in the way, for and against, what a person must decide. The schema is "
            "write_analysis's or write_roadmap's brief argument; an analysis brief keeps its "
            "sign (see write_analysis) or is refused with brief_invalid, one message per field "
            "and rule. read_instructions with purpose analysis_human or roadmap_human gives the "
            "instructions a board agent writes it to, and the instructions_id to hand in with "
            "it. Over an approved analysis or "
            "RoadMap a person requests changes or resets it first; a brief approves nothing."
        ),
        scopes=("loops:generate",),
        input_schema=object_schema(
            {
                "board_id": board_id,
                "loop_id": loop_id,
                "kind": string_argument("analysis or roadmap"),
                "brief": {
                    "type": "object",
                    "description": (
                        "The brief as one JSON object: the schema of write_analysis's brief for "
                        "analysis, of write_roadmap's brief for roadmap"
                    ),
                },
                "instructions_id": instructions_id,
                "expected_revision_id": string_argument(
                    "Optional technical revision id (analysis_ai or roadmap_ai) you wrote the "
                    "brief from; a mismatch returns document_stale"
                ),
            },
            required=["board_id", "loop_id", "kind", "brief", "instructions_id"],
        ),
        handler=write_brief,
    )
    return read_instructions_tool, write_analysis_tool, write_roadmap_tool, write_brief_tool


__all__ = [
    "Instructions",
    "PlanInstructions",
    "PlanWriting",
    "plan_tools",
    "read_instructions",
    "write_analysis",
    "write_brief",
    "write_roadmap",
]
