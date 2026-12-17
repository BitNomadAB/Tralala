"""The guard's lists: the rule-11a decisions, the exceptions to them, and what the reader may
leave unnamed or unread, each with its reason. Every list only shrinks."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = [
    "EDITOR_DECISIONS",
    "FASTTRACK_DECISIONS",
    "GATED",
    "HANDED_OFF",
    "HUMAN_DECISIONS",
    "KEPT_DECORATORS",
    "LISTED_RUNS",
    "REACHED_BY_DESIGN",
    "UNNAMED",
    "UNTESTED_TOOLS",
    "HumanDecision",
]


@dataclass(frozen=True, slots=True)
class HumanDecision:
    """One decision AGENTS.md rule 11a reserves for a person."""

    action: str  # the rule's own words
    stems: tuple[str, ...]  # a tool name containing one of these takes the decision
    methods: tuple[str, ...]  # the service methods that take it, as "Class.method"


# AGENTS.md rule 11a: "Approving analysis or a RoadMap, resetting a scope, editing Info,
# confirming a human-only Ticket, clearing a Ticket's wait, accepting implementation or QA,
# answering a POC decision, writing a Loop's stop list, writing a Loop's work instruction,
# approving or rejecting a board's reference material, returning a Ticket's work, and finalizing
# a Loop reject agent tokens (`403 human_action_required`) regardless of scope, and are never
# registered as WebMCP tools."
HUMAN_DECISIONS: tuple[HumanDecision, ...] = (
    HumanDecision(
        "approving analysis or a RoadMap", ("approv", "review"), ("LoopDocumentService.review",)
    ),
    HumanDecision("resetting a scope", ("reset",), ("LoopDocumentService.reset",)),
    # The worker that agreed the intent writes it while the Loop is speculative (public_docs/
    # Loops.md); the edit the rule reserves is the one after planning started, which save_info
    # refuses to a token itself (see GATED). So `write_info` is a worker's tool and no method is
    # listed here.
    HumanDecision("editing Info", ("edit_info", "update_info", "replace_info", "set_info"), ()),
    HumanDecision(
        "confirming a human-only Ticket",
        ("confirm",),
        ("LoopService.confirm_human_ticket", "LoopService.confirm_all_ready_human_tickets"),
    ),
    # A token sets a wait on a Ticket that waits for nothing (set_ticket_wait); replacing one
    # clears the old, which TicketWorkService.set_wait refuses to a token itself (unit-tested in
    # test_ticket_work.py).
    HumanDecision(
        "clearing a Ticket's wait",
        ("clear", "unblock", "resolve_wait"),
        ("TicketWorkService.clear_wait",),
    ),
    HumanDecision(
        "accepting implementation or QA",
        ("accept",),
        ("LoopQaService.accept_implementation", "LoopQaService.decide"),
    ),
    # A key records a POC decision or something missing (record_poc_decision, report_missing) and
    # reads the answers (list_poc_decisions); answering one is a signed-in person's.
    HumanDecision(
        "answering a POC decision",
        ("answer_poc", "poc_answer"),
        ("PocDecisionService.answer", "PocDecisionService.answer_all_open"),
    ),
    # read_loop reads the stop list; writing it is a person's at every stage of the Loop.
    HumanDecision(
        "writing a Loop's stop list",
        ("stop_list", "write_stop", "set_stop", "edit_stop"),
        ("LoopStopService.write",),
    ),
    # read_loop reads the work instruction; choosing it is a person's at every stage of the Loop.
    HumanDecision(
        "writing a Loop's work instruction",
        ("write_work_instruction", "set_work_instruction", "edit_work_instruction"),
        ("LoopWorkInstructionService.write",),
    ),
    # A key proposes the board's reference material (propose_reference_material); making a
    # proposal current or turning it down is a signed-in person's.
    HumanDecision(
        "approving or rejecting a board's reference material",
        ("approve_reference", "reject_reference", "decide_reference"),
        ("BoardReferenceService.approve", "BoardReferenceService.reject"),
    ),
    # read_ticket and list_tickets show a return; sending a Ticket's work back from the review
    # column is a signed-in person's judgement.
    HumanDecision(
        "returning a Ticket's work",
        ("return_ticket", "send_back", "return_work"),
        ("TicketReturnService.return_ticket",),
    ),
    HumanDecision(
        "finalizing a Loop",
        ("finaliz", "finalis"),
        (
            "LoopHistoryService.finalize",
            "LoopQaService.accept_implementation",
            "LoopQaService.decide",
        ),
    ),
)
# Service methods a tool may reach although they can take a rule-11a decision, because the method
# refuses a token for that part itself: it, or a method of its class it calls on `self`, calls
# `require_human` or raises `human_action_required`.
GATED: Mapping[str, str] = MappingProxyType(
    {
        # A token may write Info only while the Loop is draft or analysis_review.
        "LoopDocumentService.save_info": "editing Info",
        # Completing a Ticket that requires a person is refused to a token.
        "CardService.update": "confirming a human-only Ticket",
        # A token never hands in an analysis or a RoadMap over one a person approved.
        "LoopDocumentService.submit_candidate": "approving analysis or a RoadMap",
    }
)

# The named exception to rule 4 (AGENTS.md rules 11a and 13): deciding in the editor. The tool that
# may reach a rule-11a method, and exactly the methods it may reach, each of which must open with
# EDITOR_CHECK. Approving the analysis or the RoadMap is one method, so five decisions are four.
EDITOR_DECISIONS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "ask_person": frozenset(
            {
                "LoopDocumentService.review",
                "TicketWorkService.clear_wait",
                "LoopService.confirm_human_ticket",
                "LoopQaService.accept_implementation",
            }
        )
    }
)

# The second named exception (AGENTS.md rules 11a and 13): chat-driven Fasttrack decisions on
# Fasttrack boards only. Only ``fasttrack_decide`` may reach these seven methods, and every one
# must open with EDITOR_CHECK or FASTTRACK_CHECK and enforce the Fasttrack board gate: a check that
# looks at the board (``_is_board_gate``).
FASTTRACK_DECISIONS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "fasttrack_decide": frozenset(
            {
                "LoopDocumentService.review",
                "TicketWorkService.clear_wait",
                "LoopService.confirm_human_ticket",
                "LoopService.confirm_all_ready_human_tickets",
                "PocDecisionService.answer",
                "PocDecisionService.answer_all_open",
                "LoopQaService.accept_implementation",
            }
        )
    }
)

# Rule-11a methods a decision tool reaches below the methods of its exception, by design, each with
# its reason. Each must open with its Fasttrack branch (``opens_with_fasttrack_branch``): of the
# contexts that came through a key, only a Fasttrack key's on a Fasttrack board passes it, and
# ``require_human`` refuses every other. Any other reached method that takes a rule-11a decision
# or opens with ``require_human`` fails the guard, however deep it is reached.
REACHED_BY_DESIGN: Mapping[str, Mapping[str, str]] = MappingProxyType(
    {
        "fasttrack_decide": MappingProxyType(
            {
                "LoopHistoryService.finalize": (
                    "close_loop is final: accept_implementation with fasttrack_verified, or of a "
                    "Loop without a plan, finalizes the Loop in the same writer"
                ),
            }
        ),
        "ask_person": MappingProxyType(
            {
                "LoopHistoryService.finalize": (
                    "the form's implementation decision reaches accept_implementation, which "
                    "refuses a close to an editor_form context before finalize, and finalize's "
                    "branch refuses that context again as require_human"
                ),
            }
        ),
    }
)

# What may hold a service the guard cannot name (an attribute, as "Class.attribute"; a service
# the composition root hands to something the guard does not read, as "Services:<target>"), each
# with its reason. The list only shrinks: an entry the guard names now, or that is gone, fails.
UNNAMED: Mapping[str, str] = MappingProxyType(
    {
        "RunTrace._write <- loop_generation_execute:def write": (
            "execute_run hands the trace a function it defines inside itself; the walk reads that "
            "function with execute_run, which builds the trace, not where the trace calls it"
        ),
        "Services:self.boards.on_write <- BoardStatsCache.invalidate": (
            "the composition root hands BoardStatsCache.invalidate to the board database "
            "manager, which runs it after each write; the walk does not read storage"
        ),
        "BackupScheduler._thread <- backup_scheduler:Thread(target=self._loop, "
        "name='tralala-backup', daemon=True)": (
            "the backup thread runs BackupScheduler._loop, which the walk reads where start "
            "names it"
        ),
        "LogStore._thread <- log_store:Thread(target=self._loop, name='tralala-log', "
        "daemon=True)": (
            "the log writer thread runs LogStore._loop, which the walk reads where start names it"
        ),
        "Deadline._monotonic <- runtime:monotonic": (
            "the clock a provider call's deadline counts on, a function its caller hands it "
            "(time.monotonic unless a test gives its own); the walk cannot name which"
        ),
    }
)

# A held service object, or a thing a service went into, handed to a call the guard cannot read,
# as "<body>: <callee>(<argument>)", each with its reason. The list only shrinks: an entry the
# walk no longer finds fails.
HANDED_OFF: Mapping[str, str] = MappingProxyType({})

# What the code each entry of UNNAMED and HANDED_OFF names runs, as "Class.method" or
# "module:function", walked like a tool's reach (``listed_problems``): none may reach a rule-11a
# decision. An entry whose value is no code of the service modules runs nothing.
LISTED_RUNS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "RunTrace._write <- loop_generation_execute:def write": (
            "loop_generation_execute:execute_run",
        ),
        "Services:self.boards.on_write <- BoardStatsCache.invalidate": (
            "BoardStatsCache.invalidate",
        ),
        "BackupScheduler._thread <- backup_scheduler:Thread(target=self._loop, "
        "name='tralala-backup', daemon=True)": ("BackupScheduler._loop",),
        "LogStore._thread <- log_store:Thread(target=self._loop, name='tralala-log', "
        "daemon=True)": ("LogStore._loop",),
        "Deadline._monotonic <- runtime:monotonic": (),
    }
)

# Decorators the guard does not model that keep the body they wrap as it reads it, each with its
# reason. The list only shrinks: one that no function the guard reads carries fails.
KEPT_DECORATORS: Mapping[str, str] = MappingProxyType(
    {
        "contextmanager": (
            "the body runs as written when the context is entered; what it yields is read as an "
            "item of a container, lost when it holds a service"
        ),
    }
)

_ON_SERVICES = (
    "the handler runs on the Services composition root, which the unit suite cannot build; it gets "
    "unit tests on fakes when agent_tools moves onto repositories"
)
# Tools no unit test names yet, each with its reason.
UNTESTED_TOOLS: Mapping[str, str] = MappingProxyType(
    dict.fromkeys(
        (
            "assign_ticket",
            "create_loop",
            "run_analysis",
            "run_roadmap",
        ),
        _ON_SERVICES,
    )
)
