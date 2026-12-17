"""The worker catalogue tells the truth: each tool runs, is documented and tested, stays a worker's.

``app/services/agent_tools.py`` is the only description of what an external worker token may call
(AGENTS.md rule 13), and ``/llms/tools.md`` (which ``/llms.txt`` links) and the MCP
``tools/list`` payload are generated from it.
This guard reads the catalogue, the generated text and payload, and the syntax tree of every handler
and of the service methods it calls, and holds each entry to five rules:

1. **Handler.** The handler is a module-level function of the catalogue module taking
   ``(services, actor, args)``, so the guard can read it. The handlers are defined in
   ``agent_tools_read.py``, ``agent_tools_write.py`` and ``agent_tools_plan.py`` and re-exported by
   ``agent_tools.py``, so the guard reads those four files as the catalogue module's source. A
   tool that asks the client for input (``AgentTool.asks``, only ``ask_person``) keeps such a
   handler, which runs the asking function with no input, so the guard reads what the asking
   function does through it; the rule is not widened.
2. **Documented.** ``/llms/tools.md`` has a ``### name (requires ...)`` section with exactly the
   entry's scopes and its description, and ``tools/list`` for an actor holding every scope carries
   the entry's name, description and input schema. Neither lists a tool the catalogue lacks, and
   both keep the catalogue's order.
3. **Never wider than its handler.** Every declared scope is checked by one of the
   ``actor.require("<scope>")`` statements that *open* a body (after the docstring, before anything
   else runs): of the handler, of a catalogue-module helper the handler passes the actor to
   (followed transitively), or of a service method the handler or such a helper calls as
   ``services.<attribute>.<method>(..., actor, ...)`` (one level: the method's own body). The other
   way round, every scope an ``actor.require`` anywhere in those bodies names is declared, so
   ``tools/list`` never offers a tool to a token that is then refused.
4. **No human decision.** No tool name contains a stem of a decision AGENTS.md rule 11a reserves for
   a person, and no handler reaches (itself or through a catalogue-module helper) a service method
   that takes one: the methods listed per decision, and every service method that opens with
   ``require_human``. ``GATED`` lists the methods a tool may reach because the method refuses a
   token for the human part itself; the guard checks that the refusal is still there. One named
   exception, ``EDITOR_DECISIONS``, is the opt-in of deciding in the editor: only ``ask_person`` may
   reach exactly the four methods that take the five decisions a person may take there, and only
   while each opens with ``require_person_or_editor_decision``, the explicit check that lets the
   owner's context of a key with the right through (and refuses as ``require_human`` otherwise).
   A reset, QA's decision, finalizing a Loop and every other rule-11a method stay refused, also
   to ``ask_person``. The second named exception, ``FASTTRACK_DECISIONS``, lets only
   ``fasttrack_decide`` reach the seven methods of the daily Fasttrack decisions, each opening with
   one of the two checks and gated on the board (``require_decision_board``, or
   ``require_person_or_fasttrack_decision`` given the board's ``workflow_mode``). A method is
   matched by the method that defines it, so a class that inherits a decision takes it all the
   same. For this rule the guard follows a handler into every function it hands ``services`` or
   the actor to (a catalogue helper or a function of a service module, each the one its own
   module defines or imports, ``services`` under any local name given it), reads the handler and
   those functions as it reads a service's body, with ``services`` standing for the composition
   root's object (so a service a handler builds itself is read), and follows the service methods
   down through the service object (``walk_through``): ``self.<method>``,
   ``self.<attribute>.<method>`` and deeper, through a local name given a service
   (``plans = self.plans``, a ``match`` capture, a default of a function written in the body,
   ``with x as name`` holding what ``x.__enter__`` returns), a property, ``__getattr__`` for an
   attribute nothing stores, or what a call returns, called or only named (a bound method passed
   on as a value), a method called on its class or on ``type(x)`` and ``x.__class__``, and the
   method a builtin such as ``len`` runs; the methods a class inherits from a class of a service
   module included; into a function or method that is handed the object or a service it holds
   (``close(self, ...)``, ``store(plans=self.plans)``), a class's ``__init__`` handed what the
   call that builds it hands, and the ``__init__`` up the line ``super().__init__`` runs, where
   the parameter that received it stands for it; into ``__enter__`` and ``__exit__`` of what a
   ``with`` enters; and into every method of a class of a service module that a body builds
   with a service (a context such as ``RunContext``). In a body read, the host stands for the
   object it was handed, ``self`` for its class's, and every other parameter for what its
   annotation says. What a call returns is read from the ``return`` expressions of what it runs,
   with its parameters bound to what the call hands it, whatever its annotation says (a stub's
   annotation stands); past ``RETURN_DEPTH`` calls deep, or in a recursion, the annotation
   stands, lost when the call hands a service. A local name wins over a module's function or
   class of that name. A function beside a class that opens with ``require_human`` is reported
   like a method.

   The classes read are the services (the classes the composition root builds and the service
   classes they declare members of), every class of a service module built with a service, every
   class up whose line stands one read and every base of one, and every class whose methods
   build a class or run a module-level function of a service module. A class is named by its
   name, or as ``name@module`` where two service modules define a class of that name. A class
   bears a service when the composition root builds it, when it is a protocol a bearer declares
   a member of (it stands for a service), or when its objects hold a bearer, or a method bound
   to one, in a member; a class a service only holds a value of (a row, a form) bears none. What
   an attribute holds is read from what the code hands it (``bind_members``), followed until
   nothing changes: the composition root's ``__init__`` and every call in the service modules,
   at module level included, that builds an object (its ``__init__``'s parameters, positional,
   by keyword or by default, each ``super().__init__`` it hands on to, or a dataclass's fields),
   every call of a method that stores a parameter (``bind(...)``), every store into another
   object's attribute (``self.a.b = self.c``), what a class body binds, and what a property
   returns; a protocol's declared attributes, and a base that no call builds holds what its
   subclasses hold. An attribute nothing the guard reads stores is what ``__getattr__`` returns,
   and on an object that bears a service it is lost (it may be a service); a class that defines
   ``__getattribute__`` has every attribute lost. A module-level name holds what its assignment
   gives it. So an attribute declared as a ``Protocol`` or without an annotation stands for the
   classes it is handed (``RunService.engine`` is the ``Orchestrator``), and one handed a bound
   method (``standing=self.auth.still_stands``, ``bind(start_generation=...)``) reaches that
   method wherever it is called or named. A module-level function's parameters hold what the
   calls in the service modules hand it, unless it is also taken as a value (anywhere, a
   module-level table or a decorator included). An annotation names its class as ``T``,
   ``T | None``, ``Optional[T]``, ``Union[...]`` or a quoted name. Every attribute of a class read
   that may hold a service holds what the guard can name: one whose annotation names a protocol,
   a class whose objects hold a service, a callable, or ``object`` or ``Any`` as a whole, one
   without an annotation, and, whatever its annotation, one a service or a method bound to one
   went into where the guard lost it (``partial(x.method)``, a closure over a service). So does
   every service the composition root hands to an object or a call it does not read, and every
   service stored in a module global (``global``). ``UNNAMED`` lists what the guard cannot name,
   each as "where <- what is stored there" with its reason, so another value at a listed place
   is reported; an entry the guard names now, or that is gone, fails. What each listed value
   runs (``LISTED_RUNS``) is walked like a tool's reach and may reach no rule-11a decision.

   Six things are a problem, never a silent end of the walk. A hand-over counts as followed only
   when the guard reads every thing the callee may be, and only for what a parameter of the body
   it reads takes (not ``*args`` or ``**kwargs``), never for a thing a service went into, which
   that body could not name. Where it does not, the body's own service object handed over (also
   inside a container written in place, ``f([self])``, or unpacked) is named as handed to a call
   the guard cannot read, and any other service object, or thing a service object went into, is
   named by place, callee and argument (``HANDED_OFF`` lists the ones the services have, each
   with its reason, and only shrinks), as is a call of a thing a service object went into (an
   item of a list of services, an attribute nothing stores on a service). A body read under a
   decorator the guard does not model is a problem, unless ``KEPT_DECORATORS`` names it with its
   reason (that list only shrinks). A call to a replaced base method (``super().<method>``) is a
   problem, and so is a reach into a service by a name computed at run time (``getattr``,
   ``setattr``, ``hasattr``, ``vars``, ``__dict__``, on the service or on its class). In a
   handler or a function it hands ``services`` to, ``services`` taken other than to reach into
   it, given another local name or handed to a function the guard reads is a problem, and so is
   ``services.<attribute>`` taken other than to call a method on it. A rule-11a method reached
   below an exception by design is named in ``REACHED_BY_DESIGN`` with its reason and holds only
   while it opens with its Fasttrack branch: today only finalizing a Loop, which a close through
   a Fasttrack key reaches.

   What the walk does not read, so a decision behind it is not found by this rule: what
   ``UNNAMED`` and ``HANDED_OFF`` list beyond what ``LISTED_RUNS`` says they run; code outside the
   service modules (storage, the repositories, the API layer), so an object built or a function
   called only there is not one the walk knows, and a call from there is not one of a function's
   callers; a function or closure written inside a body, which is read with that body and not
   with what its caller hands it (a service handed to it is reported at that call), and a bound
   method handed to a call the guard cannot read, which is read where it is named and not with
   what that call hands it; a class taken as a value (a factory) and built where the guard cannot
   see its name; and a value the guard reads by its annotation only where no call hands it one,
   so an object of a subclass is not told from its base there. An operator on values that hold
   no service the guard knows gives a value that holds none, and a call outside the services
   handed no service returns none. A class with several bases is read base by base in the order
   written, not in Python's own order; no service class has two service bases today.
   ``refuses_a_token`` and ``_enforces_fasttrack_board_gate`` look for their check in the method
   and the methods of its class it calls, anywhere in them, not in the functions beside it. And
   a decision is known by the method that takes it: one written straight through a repository
   inside another body (``reset_scope(repos, ...)`` under a writer, the POC decisions an
   acceptance marks OK, the approval an execution policy gives) is that body's own, and is held
   by naming the method it is in. The names listed per decision in ``HUMAN_DECISIONS`` still hold
   a tool that calls one directly.
5. **Tested.** A unit test other than this guard names the tool (its name as a string literal) or
   its handler (imported from, or read as an attribute of, the catalogue module). ``UNTESTED_TOOLS``
   lists the exceptions with their reason; an exception that is no longer needed fails.

Every rule is a function over plain data (catalogue entries and source text), so the negative
fixtures at the bottom run the same functions on small sources that each break one rule.
"""

from __future__ import annotations

import ast
import builtins
import re
import textwrap
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import pytest

from app.api.llms_documents import tools_md
from app.api.mcp import tool_list
from app.core.config import Settings
from app.core.context import SCOPES, ActorContext
from app.services import agent_tools, agent_tools_identity
from app.services.agent_tools import AgentTool, tool_catalog

UNIT_ROOT = Path(__file__).resolve().parent
BACKEND_ROOT = UNIT_ROOT.parents[1]
SERVICES_ROOT = BACKEND_ROOT / "app" / "services"
CATALOGUE_FILES = tuple(
    SERVICES_ROOT / name
    for name in (
        "agent_tools.py",
        "agent_tools_attachments.py",
        "agent_tools_discussions.py",
        "agent_tools_board_discussions.py",
        "agent_tools_decisions.py",
        "agent_tools_documents.py",
        "agent_tools_fasttrack.py",
        "agent_tools_identity.py",
        "agent_tools_listing.py",
        "agent_tools_loops.py",
        "agent_tools_notes.py",
        "agent_tools_read.py",
        "agent_tools_reference.py",
        "agent_tools_write.py",
        "agent_tools_plan.py",
        "agent_tools_poc_decisions.py",
        "agent_tools_private_threads.py",
        "agent_tools_tickets.py",
        "agent_tools_work.py",
    )
)
COMPOSITION_ROOT = SERVICES_ROOT / "__init__.py"
AGENTS_MD = BACKEND_ROOT.parent / "AGENTS.md"
CATALOGUE_MODULE = agent_tools.__name__

Function = ast.FunctionDef | ast.AsyncFunctionDef
EDITOR_CHECK = "require_person_or_editor_decision"
FASTTRACK_CHECK = "require_person_or_fasttrack_decision"
BOARD_GATE_CHECK = "require_decision_board"
CHECKS = frozenset({"require", "require_human", EDITOR_CHECK, FASTTRACK_CHECK})
HUMAN_CODE = "human_action_required"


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


# --- what the guard reads ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Entry:
    """One catalogue entry as plain data."""

    name: str
    scopes: tuple[str, ...]
    description: str
    input_schema: Mapping[str, object]
    handler: str  # the handler's name in the catalogue module; empty when it is not one


@dataclass(frozen=True, slots=True)
class ModuleNames:
    """What one service module defines and what it imports from its siblings."""

    functions: Mapping[str, Function]  # its module-level functions
    names: Mapping[str, tuple[str, str]]  # local name -> (sibling module, the name there)
    modules: Mapping[str, str]  # local name -> the sibling module `from . import` binds to it


@dataclass(frozen=True, slots=True)
class Held:
    """What a value may be, as far as the guard can name it: an object of one of ``classes``, or
    one of ``methods`` ("Class.method") bound to an object of its class. ``named`` is False when it
    may also be something the guard cannot name."""

    classes: frozenset[str] = frozenset[str]()
    methods: frozenset[str] = frozenset[str]()
    named: bool = True
    # a service object went into it where the guard lost it (a call it cannot read, a
    # container, a closure): whatever it is, it may hand that service on
    lost: bool = False
    # where the part the guard cannot name comes from, as "module:expression"
    origins: frozenset[str] = frozenset[str]()
    # a method bound to a service went into it where the guard lost it (`partial(x.method)`): it
    # may run that method wherever it is called, which the walk reads where the method is named
    wrapped: bool = False

    def __or__(self, other: Held) -> Held:
        return Held(
            self.classes | other.classes,
            self.methods | other.methods,
            self.named and other.named,
            self.lost or other.lost,
            self.origins | other.origins,
            self.wrapped or other.wrapped,
        )

    def __bool__(self) -> bool:
        return bool(self.classes) or bool(self.methods)


NOTHING = Held()  # a value that holds no service
UNKNOWN = Held(named=False)  # a value the guard cannot name
LOST = Held(named=False, lost=True)  # a value a service object went into, lost to the guard
WRAPPED = Held(named=False, wrapped=True)  # a value a bound service method went into
BUILTIN_NAMES = frozenset(dir(builtins))
# Names in an annotation that may stand for a service without naming its class.
OPEN_TYPES = frozenset({"Callable", "object", "Any"})
PROPERTIES = frozenset({"property", "cached_property"})


def _union(values: Iterable[Held]) -> Held:
    found = NOTHING
    for value in values:
        found |= value
    return found


class Library:
    """The service modules, each read and parsed once, when it is first asked for."""

    def __init__(self, read_module: Callable[[str], str]) -> None:
        self._read = read_module
        self._trees: dict[str, ast.Module | None] = {}
        self._names: dict[str, ModuleNames | None] = {}
        self._siblings: dict[str, Mapping[str, str]] = {}
        self._top: dict[str, Mapping[str, ast.stmt]] = {}
        self._values: dict[tuple[str, str], Held] = {}
        self._lines: dict[tuple[str, str], list[Line]] = {}
        self._assigned: dict[Function, list[tuple[str, ast.expr | None]]] = {}
        self._stores: dict[Function, list[tuple[str, ast.expr | None, ast.expr | None]]] = {}
        self._taken: dict[tuple[str, Function], frozenset[str]] = {}
        self._top_taken: dict[str, frozenset[str]] = {}
        self._calls: dict[Function, list[ast.Call]] = {}
        self._classes: dict[tuple[str, str], ClassRef | None] = {}
        # class -> the module that defines it, for every class ``class_of`` found
        self.defined: dict[str, str] = {}
        # the names two or more modules of the services give a class of their own
        self.collisions: frozenset[str] = frozenset()

    def ident(self, module: str, name: str) -> str:
        """How the guard names the class ``name`` that ``module`` defines: by its name, or as
        ``name@module`` where another module of the services defines a class of that name."""
        return f"{name}@{module}" if name in self.collisions else name

    # What follows only reads syntax, so the library keeps it for the build it serves.

    def line(self, module: str, name: str) -> list[Line]:
        if (module, name) not in self._lines:
            self._lines[(module, name)] = _lineage(self, module, name)
        return self._lines[(module, name)]

    def assignments(self, function: Function) -> list[tuple[str, ast.expr | None]]:
        if function not in self._assigned:
            self._assigned[function] = _assignments(function)
        return self._assigned[function]

    def self_stores(
        self, function: Function
    ) -> list[tuple[str, ast.expr | None, ast.expr | None]]:
        if function not in self._stores:
            self._stores[function] = _self_stores(function)
        return self._stores[function]

    def calls(self, function: Function) -> list[ast.Call]:
        if function not in self._calls:
            self._calls[function] = list(_calls(function))
        return self._calls[function]

    def taken_at_top(self, module: str) -> frozenset[str]:
        """"module:function" of each module-level function the module takes as a value outside
        its functions (a table of functions, a class attribute), or wraps in a decorator."""
        if module not in self._top_taken:
            tree = self.tree(module)
            found: set[str] = set()
            for node in [] if tree is None else tree.body:
                if isinstance(node, Function) and node.decorator_list:
                    found.add(f"{module}:{node.name}")
                parts = node.body if isinstance(node, ast.ClassDef) else [node]
                for part in parts:
                    if not isinstance(part, Function):
                        found |= _names_taken(self, module, part)
            self._top_taken[module] = frozenset(found)
        return self._top_taken[module]

    def taken(self, module: str, function: Function) -> frozenset[str]:
        if (module, function) not in self._taken:
            self._taken[(module, function)] = frozenset(_names_taken(self, module, function))
        return self._taken[(module, function)]

    def tree(self, module: str) -> ast.Module | None:
        if module not in self._trees:
            try:
                self._trees[module] = ast.parse(self._read(module), f"{module}.py")
            except (KeyError, OSError):
                self._trees[module] = None  # not a service module the guard can read
        return self._trees[module]

    def names(self, module: str) -> ModuleNames | None:
        if module not in self._names:
            tree = self.tree(module)
            self._names[module] = None if tree is None else _module_names(tree)
        return self._names[module]

    def function(self, module: str, name: str) -> tuple[str, Function] | None:
        """The module-level function ``name`` means in ``module``, with the module that defines
        it: its own, or the one a sibling it is imported from defines, however often it was
        imported on. None for anything else."""
        seen: set[tuple[str, str]] = set()
        while (module, name) not in seen:
            seen.add((module, name))
            found = self.names(module)
            if found is None:
                return None
            function = found.functions.get(name)
            if function is not None:
                return module, function
            origin = found.names.get(name)
            if origin is None:
                return None
            module, name = origin
        return None

    def siblings(self, module: str) -> Mapping[str, str]:
        """Every name the module imports relatively, and its own classes (``_sibling_classes``)."""
        if module not in self._siblings:
            tree = self.tree(module)
            self._siblings[module] = {} if tree is None else _sibling_classes(tree, module)
        return self._siblings[module]

    def top_level(self, module: str) -> Mapping[str, ast.stmt]:
        """Each name the module binds at its top level (``TYPE_CHECKING`` imports included), with
        the statement that binds it."""
        if module not in self._top:
            tree = self.tree(module)
            self._top[module] = {} if tree is None else _top_level(tree.body)
        return self._top[module]

    def class_of(self, module: str, name: str) -> ClassRef | None:
        """The class of a service module ``name`` means in ``module``, with the module that defines
        it and the guard's name for it (``ident``): one of its own, or one it imports from a
        sibling, however often imported on."""
        if (module, name) not in self._classes:
            self._classes[(module, name)] = self._class_of(module, name)
        return self._classes[(module, name)]

    def _class_of(self, module: str, name: str) -> ClassRef | None:
        seen: set[tuple[str, str]] = set()
        while (module, name) not in seen:
            seen.add((module, name))
            tree = self.tree(module)
            if tree is None:
                return None
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and node.name == name:
                    ident = self.ident(module, name)
                    self.defined.setdefault(ident, module)
                    return module, node, ident
            names = self.names(module)
            origin = None if names is None else names.names.get(name)
            if origin is None:
                return None
            module, name = origin
        return None

    def top_value(self, module: str, name: str) -> Held:
        """What a name no function binds holds: a builtin, a function or a value of the module
        holds no service; a service class taken as a value, and a name the module does not bind,
        are something the guard cannot name."""
        if (module, name) not in self._values:
            statement = self.top_level(module).get(name)
            if statement is None:
                value = NOTHING if name in BUILTIN_NAMES else UNKNOWN
            elif isinstance(statement, Function):
                value = NOTHING
            elif isinstance(statement, ast.ClassDef | ast.Import | ast.ImportFrom):
                value = UNKNOWN if self.class_of(module, name) is not None else NOTHING
            else:
                classes = (
                    node
                    for node in ast.walk(statement)
                    if isinstance(node, ast.Name) and self.class_of(module, node.id) is not None
                )
                value = UNKNOWN if any(True for _ in classes) else NOTHING
            self._values[(module, name)] = value
        return self._values[(module, name)]


# A class of a service module: the module that defines it, its syntax, the guard's name for it.
type ClassRef = tuple[str, ast.ClassDef, str]


def _module_names(tree: ast.Module) -> ModuleNames:
    """The relative imports anywhere in the module (one inside a function included) and the
    functions at its top level."""
    names: dict[str, tuple[str, str]] = {}
    modules: dict[str, str] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ImportFrom) and node.level == 1):
            continue
        for alias in node.names:
            if node.module:
                names[alias.asname or alias.name] = (node.module, alias.name)
            else:
                modules[alias.asname or alias.name] = alias.name
    functions = {node.name: node for node in tree.body if isinstance(node, Function)}
    return ModuleNames(functions, names, modules)


def _top_level(statements: Sequence[ast.stmt]) -> dict[str, ast.stmt]:
    found: dict[str, ast.stmt] = {}
    for node in statements:
        if isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                found[(alias.asname or alias.name).split(".", 1)[0]] = node
        elif isinstance(node, Function | ast.ClassDef):
            found[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                found.update(dict.fromkeys(_target_names(target), node))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found[node.target.id] = node
        elif isinstance(node, ast.TypeAlias):
            found[node.name.id] = node
        elif isinstance(node, ast.If):
            found.update(_top_level([*node.body, *node.orelse]))
        elif isinstance(node, ast.Try):
            handled = [statement for handler in node.handlers for statement in handler.body]
            found.update(_top_level([*node.body, *handled, *node.orelse, *node.finalbody]))
    return found


def _target_names(target: ast.expr) -> list[str]:
    return [node.id for node in ast.walk(target) if isinstance(node, ast.Name)]


@dataclass(frozen=True, slots=True)
class Code:
    """The syntax the guard reads: the catalogue module, the composition root and the services."""

    functions: Mapping[str, Function]  # module-level functions of the catalogue module's files
    services: Mapping[str, str]  # `Services` attribute -> the class it is built from
    # "Class.method" of every class the composition root builds, of every service class one of
    # them holds (followed transitively through `members` and `held`), and of every class of a
    # service module that is built with a service
    methods: Mapping[str, Function]
    # class -> `self` attribute -> the service class its annotation (or the call that builds it)
    # names, as `__init__` or a dataclass field declares it
    members: Mapping[str, Mapping[str, str]]
    # "Class.method" -> the service module its body is in: the class's own, or a base class's
    homes: Mapping[str, str]
    library: Library  # the service modules, for the functions a method hands its `self` to
    # class -> attribute -> what the objects the composition root and the service modules build
    # store there (the arguments of each call that builds one, what `bind(...)` is handed, the
    # value a property returns); `ROOT_CLASS` holds the composition root's own attributes
    held: Mapping[str, Mapping[str, Held]]
    classes: Mapping[str, str]  # every class read -> the module that defines it
    protocols: frozenset[str]  # the classes read that are a `Protocol`
    properties: frozenset[str]  # "Class.method" of a property
    # "Class.attribute" of a member or property that may hold a service the guard cannot name,
    # and "Services:<target>" of a service the composition root hands to something it cannot read
    unnamed: frozenset[str]
    # the services (the classes the composition root builds and the service classes they declare
    # members of, followed) and every class read whose objects hold one in a member (`_bearers`)
    bearers: frozenset[str]
    # "module:function" -> the arguments of each call the service modules make of a module-level
    # function; None when the function is also taken as a value, so its annotations stand
    entries: Mapping[str, Sequence[Arguments] | None]
    # "Class.method" -> "Class.method" of the class whose body defines it (a base's, inherited)
    defined: Mapping[str, str]
    catalogue: tuple[str, ...]  # the catalogue's modules, the entry module first
    # what a call returns, by the callee and what the call hands it, for this build's `held`
    returns: dict[tuple[str, int, tuple[Held, ...], tuple[tuple[str, Held], ...], bool], Held]


@dataclass(frozen=True, slots=True)
class Reach:
    """What one handler does, read from its body and from the bodies it hands the actor to."""

    opening: frozenset[str]  # scopes checked by the opening `actor.require` statements
    checked: frozenset[str]  # every scope an `actor.require` in those bodies names
    methods: frozenset[str]  # every service method reached, as "Class.method"
    problems: tuple[str, ...]
    beside: tuple[Body, ...] = ()  # the functions beside a class the walk read for a service
    unread: tuple[str, ...] = ()  # where a service is handed to a call the guard cannot read
    dynamic: tuple[str, ...] = ()  # where a service is reached by a name computed at run time
    handed_off: tuple[str, ...] = ()  # where a held service goes to a call the guard cannot read
    decorated: tuple[str, ...] = ()  # a body read whose decorator the guard does not model


def handler_name(tool: AgentTool) -> str:
    """The handler's name when it is a module-level function of the catalogue module, else ""."""
    name: str = getattr(tool.handler, "__name__", "")
    if vars(agent_tools).get(name) is tool.handler:
        return name
    return ""


def entries(catalogue: Mapping[str, AgentTool]) -> list[Entry]:
    return [
        Entry(tool.name, tool.scopes, tool.description, tool.input_schema, handler_name(tool))
        for tool in catalogue.values()
    ]


def module_functions(source: str, filename: str = "<catalogue>") -> dict[str, Function]:
    tree = ast.parse(source, filename)
    return {node.name: node for node in tree.body if isinstance(node, Function)}


def composition(source: str) -> tuple[dict[str, str], dict[str, str]]:
    """`Services` attribute -> class, and class -> the sibling module it is imported from."""
    tree = ast.parse(source, "<composition root>")
    imported: dict[str, str] = {}
    attributes: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
            for alias in node.names:
                imported[alias.asname or alias.name] = node.module
        if not (isinstance(node, ast.ClassDef) and node.name == ROOT_CLASS):
            continue
        for item in node.body:
            if not (isinstance(item, ast.FunctionDef) and item.name == "__init__"):
                continue
            for statement in ast.walk(item):
                if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
                    target, value = statement.targets[0], statement.value
                elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                    target, value = statement.target, statement.value
                else:
                    continue
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                    and isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                ):
                    attributes[target.attr] = value.func.id
    return attributes, imported


def _sibling_classes(tree: ast.Module, module: str) -> dict[str, str]:
    """class -> sibling service module, for every name a module imports relatively (the
    ``TYPE_CHECKING`` imports included) and every class it defines."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
            for alias in node.names:
                found[alias.asname or alias.name] = node.module
    found.update({node.name: module for node in tree.body if isinstance(node, ast.ClassDef)})
    return found


def _names_type(annotation: ast.expr, name: str) -> bool:
    """``name`` or ``<module>.name``, subscripted or not."""
    target = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    return (isinstance(target, ast.Name) and target.id == name) or (
        isinstance(target, ast.Attribute) and target.attr == name
    )


def _union_names(annotation: ast.expr) -> tuple[str, ...] | None:
    """The names a union of plain names is made of: ``T``, ``T | None``, ``Optional[T]``,
    ``Union[A, B]``, each part of it possibly quoted. None for any other annotation."""
    if isinstance(annotation, ast.Name):
        return (annotation.id,)
    if isinstance(annotation, ast.Constant):
        if annotation.value is None:
            return ()
        if not isinstance(annotation.value, str):
            return None
        try:
            return _union_names(ast.parse(annotation.value, mode="eval").body)
        except SyntaxError:
            return None
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        left, right = _union_names(annotation.left), _union_names(annotation.right)
        return None if left is None or right is None else (*left, *right)
    if isinstance(annotation, ast.Subscript) and (
        _names_type(annotation.value, "Optional") or _names_type(annotation.value, "Union")
    ):
        inner = annotation.slice
        elements = inner.elts if isinstance(inner, ast.Tuple) else [inner]
        parts = [_union_names(part) for part in elements]
        if any(part is None for part in parts):
            return None
        return tuple(name for part in parts if part is not None for name in part)
    return None


def _annotated(annotation: ast.expr | None) -> str | None:
    """The class an annotation names: ``T``, or the ``T`` of ``T | None`` or ``Optional[T]``,
    quoted or not."""
    names = None if annotation is None else _union_names(annotation)
    return names[0] if names else None


def held_by(init: Function) -> dict[str, str]:
    """``self`` attribute -> class, as ``__init__`` stores it: a parameter by its annotation, an
    annotated attribute by its annotation, or an object built there by its class."""
    annotated = {
        argument.arg: name
        for argument in (*init.args.posonlyargs, *init.args.args, *init.args.kwonlyargs)
        if (name := _annotated(argument.annotation)) is not None
    }
    held: dict[str, str] = {}
    for statement in ast.walk(init):
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value, annotation = statement.targets[0], statement.value, None
        elif isinstance(statement, ast.AnnAssign):
            target, value, annotation = statement.target, statement.value, statement.annotation
        else:
            continue
        if not (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
        ):
            continue
        name = _annotated(annotation)
        if name is None and isinstance(value, ast.Name):
            name = annotated.get(value.id)
        if name is None and isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
            name = value.func.id
        if name is not None:
            held[target.attr] = name
    return held


# A class in a line of classes: the module that defines it, its syntax and the classes that
# module names (``_sibling_classes``).
type Line = tuple[str, ast.ClassDef, Mapping[str, str]]


def lineage(library: Library, module: str, class_name: str) -> list[Line]:
    """The class and its bases as ``_lineage`` reads them, once per build."""
    return library.line(module, class_name)


def _lineage(library: Library, module: str, class_name: str) -> list[Line]:
    """The class and the base classes the guard can read, nearest first (the class, then each
    base in the order it is named, a base's own bases before the next one): the module that
    defines each, its syntax and the classes that module names. A base that is not a class of a
    service module (``Protocol``, a class of another package) is left out."""
    found: list[Line] = []
    pending = [(module, class_name.split("@", 1)[0])]
    seen: set[tuple[str, str]] = set()
    while pending:
        current = pending.pop(0)
        if current in seen:
            continue
        seen.add(current)
        home, name = current
        tree = library.tree(home)
        if tree is None:
            continue
        siblings = library.siblings(home)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == name:
                found.append((home, node, siblings))
                pending[:0] = [
                    (siblings[base.id], base.id)
                    for base in node.bases
                    if isinstance(base, ast.Name) and base.id in siblings
                ]
    return found


def _is_protocol(node: ast.ClassDef) -> bool:
    """The class names ``Protocol`` among its own bases (a class that subclasses a protocol is
    not one)."""
    return any(_names_type(base, "Protocol") for base in node.bases)


def _dataclass_decorator(node: ast.ClassDef) -> ast.expr | None:
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if _names_type(target, "dataclass"):
            return decorator
    return None


@dataclass(frozen=True, slots=True)
class Field:
    """A dataclass field: a parameter of the class's ``__init__`` that is stored as it is."""

    name: str
    annotation: ast.expr
    default: ast.expr | None
    keyword_only: bool


def _fields(node: ast.ClassDef) -> list[Field]:
    """The fields a dataclass declares itself, in order; none for any other class."""
    decorator = _dataclass_decorator(node)
    if decorator is None:
        return []
    keyword_only = isinstance(decorator, ast.Call) and any(
        keyword.arg == "kw_only"
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
        for keyword in decorator.keywords
    )
    found: list[Field] = []
    for item in node.body:
        if not (isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)):
            continue
        if _names_type(item.annotation, "KW_ONLY"):
            keyword_only = True
        elif not _names_type(item.annotation, "ClassVar"):
            found.append(Field(item.target.id, item.annotation, item.value, keyword_only))
    return found


def _decorated(function: Function, names: frozenset[str]) -> bool:
    return any(
        _names_type(decorator, name) for decorator in function.decorator_list for name in names
    )


ROOT_MODULE = "__init__"  # the composition root, as the library reads it
ROOT_CLASS = "Services"
SETTLING_ROUNDS = 40


def _with_sources(
    read_module: Callable[[str], str], sources: Mapping[str, str]
) -> Callable[[str], str]:
    """The service modules, with the composition root and the catalogue's files read from the
    sources the guard was given."""

    def read(module: str) -> str:
        return sources[module] if module in sources else read_module(module)

    return read


def _module_closure(library: Library, starts: Iterable[str]) -> list[str]:
    """The composition root, the catalogue's files and every service module they reach through
    relative imports: the modules whose code the guard may read."""
    found: set[str] = set()
    pending = list(starts)
    while pending:
        module = pending.pop()
        names = library.names(module)
        if module in found or names is None:
            continue
        found.add(module)
        pending += [origin for origin, _ in names.names.values()]
        pending += list(names.modules.values())
    return sorted(found)


def _catalogue_sources(catalogue: Sequence[str] | Mapping[str, str]) -> dict[str, str]:
    """The catalogue's files by module name; files given without one are named in order."""
    if isinstance(catalogue, Mapping):
        return dict(catalogue)
    return {f"<catalogue{index}>": source for index, source in enumerate(catalogue)}


def _top_classes(library: Library, module: str) -> list[ast.ClassDef]:
    tree = library.tree(module)
    return [] if tree is None else [node for node in tree.body if isinstance(node, ast.ClassDef)]


def _collisions(library: Library, modules: Iterable[str]) -> frozenset[str]:
    """The class names two or more of the modules define at their top level."""
    homes: dict[str, set[str]] = {}
    for module in modules:
        for node in _top_classes(library, module):
            homes.setdefault(node.name, set()).add(module)
    return frozenset(name for name, found in homes.items() if len(found) > 1)


def build_code(
    catalogue: Sequence[str] | Mapping[str, str],
    root: str,
    read_module: Callable[[str], str],
) -> Code:
    """The catalogue's functions, the composition root, and every class of the service modules
    (the classes the root builds and the service classes they declare members of first: the
    services). A class has the methods it defines and the ones it inherits (``lineage``), the
    nearest definition of each. What each member holds is then read from the calls that build
    the objects and hand them values (``bind_members``), and the classes it names are read in
    turn, until neither changes. ``catalogue`` is the catalogue's files, by module name or in
    order, the entry module first."""
    sources = _catalogue_sources(catalogue)
    functions: dict[str, Function] = {}
    for source in sources.values():
        functions.update(module_functions(source))
    attributes, imported = composition(root)
    library = Library(_with_sources(read_module, {**sources, ROOT_MODULE: root}))
    modules = _module_closure(library, [ROOT_MODULE, *sources])
    library.collisions = _collisions(library, modules)
    services: dict[str, str] = {}
    for attribute, name in attributes.items():
        found = library.class_of(ROOT_MODULE, name) if name in imported else None
        services[attribute] = name if found is None else found[2]
    every = [(module, node) for module in modules for node in _top_classes(library, module)]
    held: Mapping[str, Mapping[str, Held]] = {}
    entries: Mapping[str, Sequence[Arguments] | None] = {}
    extra: dict[str, str] = {}
    for _ in range(SETTLING_ROUNDS):
        code = _read_classes(functions, services, library, extra, held, entries, tuple(sources))
        bound = bind_members(code, modules)
        more = {name: home for name, home in bound.carriers.items() if name not in code.classes}
        more.update(
            (name, module)
            for module, node in every
            if (name := library.ident(module, node.name)) not in code.classes
            and (module, name) != (ROOT_MODULE, ROOT_CLASS)
            and _worth_reading(code, module, node)
        )
        more.update(
            (base, home)
            for owner, module in code.classes.items()
            for home, node, _ in lineage(library, module, owner)[1:]
            if (base := library.ident(home, node.name)) not in code.classes
        )
        more.update(
            (name, library.defined[name])
            for values in bound.held.values()
            for value in values.values()
            for name in value.classes
            if name not in code.classes and name in library.defined
        )
        if bound.held == held and bound.entries == entries and not more:
            return code.__replace__(unnamed=_unnamed(code, bound.handovers))
        held, entries = bound.held, bound.entries
        extra.update(more)
    raise AssertionError("what the services hold did not settle")


def _worth_reading(code: Code, module: str, node: ast.ClassDef) -> bool:
    """A class of a service module the guard reads although no service builds or holds it: one
    up whose line stands a class it read (it inherits a service's methods), or one whose methods
    build a class or run a module-level function of a service module (they may build a service
    there). Any other class holds no service and builds none: its methods reach a service only
    when one is handed to them, which the walk reports as handed to a call it cannot read."""
    for home, base, _ in lineage(code.library, module, node.name)[1:]:
        if code.library.ident(home, base.name) in code.classes:
            return True
    for item in node.body:
        if not isinstance(item, Function):
            continue
        for call in code.library.calls(item):
            if _class_named(code.library, module, call.func) is not None:
                return True
            if _function_named(code.library, module, call.func) is not None:
                return True
    return False


def _read_classes(
    functions: Mapping[str, Function],
    services: Mapping[str, str],
    library: Library,
    extra: Mapping[str, str],
    held: Mapping[str, Mapping[str, Held]],
    entries: Mapping[str, Sequence[Arguments] | None],
    catalogue: tuple[str, ...],
) -> Code:
    """Every class the composition root builds and every service class one of them declares a
    member of (the services), then every class in ``extra`` and the classes those declare, with
    its methods, inherited ones included."""
    where = {name: library.defined[name] for name in services.values() if name in library.defined}
    where.update(extra)
    methods: dict[str, Function] = {}
    members: dict[str, Mapping[str, str]] = {}
    homes: dict[str, str] = {}
    defined: dict[str, str] = {}
    classes: dict[str, str] = {}
    protocols: set[str] = set()
    properties: set[str] = set()
    read: set[str] = set()
    found = (where, read, methods, members, homes, defined, classes, protocols, properties)
    _read_each_class(library, sorted(set(services.values())), *found)
    _read_each_class(library, sorted(extra), *found)
    core = set(services.values()) & classes.keys()
    return Code(
        functions,
        services,
        methods,
        members,
        homes,
        library,
        held,
        classes,
        frozenset(protocols),
        frozenset(properties),
        frozenset[str](),
        _bearers(core, members, held, classes, protocols),
        entries,
        defined,
        catalogue,
        {},
    )


def _bears(bearers: Iterable[str], value: Held) -> bool:
    """The value is an object of a class in ``bearers`` or a method bound to one."""
    names = set(bearers)
    return bool(value.classes & names) or any(
        key.split(".", 1)[0] in names for key in value.methods
    )


def _bearers(
    services: Iterable[str],
    members: Mapping[str, Mapping[str, str]],
    held: Mapping[str, Mapping[str, Held]],
    classes: Iterable[str],
    protocols: Iterable[str],
) -> frozenset[str]:
    """The classes whose objects are or hold a service: the classes the composition root builds,
    a protocol one of these declares a member of (it stands for a service), and every class read
    whose objects hold one of these, or a method bound to one, in a member (followed until no
    class joins). A class a service only holds a value of (a row, a form) is none."""
    found = set(services)
    interfaces = set(protocols)
    changed = True
    while changed:
        changed = False
        for owner in sorted(set(classes) - found):
            declared = members.get(owner, {}).values()
            stored = held.get(owner, {}).values()
            stands_for = owner in interfaces and any(
                owner in members.get(bearer, {}).values() for bearer in found
            )
            if (
                stands_for
                or any(name in found for name in declared)
                or any(_bears(found, value) for value in stored)
            ):
                found.add(owner)
                changed = True
    return frozenset(found)


def _read_each_class(
    library: Library,
    pending: list[str],
    where: dict[str, str],
    read: set[str],
    methods: dict[str, Function],
    members: dict[str, Mapping[str, str]],
    homes: dict[str, str],
    defined: dict[str, str],
    classes: dict[str, str],
    protocols: set[str],
    properties: set[str],
) -> None:
    """Read each class in ``pending`` and each service class one of them declares a member of."""
    while pending:
        class_name = pending.pop(0)
        module = where.get(class_name)
        if class_name in read or module is None:
            continue  # built from elsewhere (storage, repositories); reach() reports a call to it
        read.add(class_name)
        line = lineage(library, module, class_name)
        if line:
            classes[class_name] = line[0][0]
            if _is_protocol(line[0][1]):
                protocols.add(class_name)
        stored: dict[str, str] | None = None
        for home, node, siblings in line:
            # Every `__init__` up the line may store a service (`super().__init__(...)` runs the
            # next one), and so may a dataclass's fields; the nearest class to store an attribute
            # names it.
            inits = [
                item
                for item in node.body
                if isinstance(item, Function) and item.name == "__init__"
            ]
            declared = [pair for item in inits for pair in held_by(item).items()]
            fields = _fields(node)
            declared += [
                (field.name, name)
                for field in fields
                if (name := _annotated(field.annotation)) is not None
            ]
            if _is_protocol(node):
                # What an object that meets the protocol holds, as the protocol declares it.
                declared += [
                    (item.target.id, name)
                    for item in node.body
                    if isinstance(item, ast.AnnAssign)
                    and isinstance(item.target, ast.Name)
                    and (name := _annotated(item.annotation)) is not None
                ]
                stored = {} if stored is None else stored
            if fields or inits:
                stored = {} if stored is None else stored
            for attribute, held_class in declared:
                held_ref = library.class_of(home, held_class) if held_class in siblings else None
                if stored is not None and held_ref is not None and attribute not in stored:
                    stored[attribute] = held_ref[2]
                    where.setdefault(held_ref[2], held_ref[0])
                    pending.append(held_ref[2])
            owner = library.ident(home, node.name)
            for item in node.body:
                if not isinstance(item, Function):
                    continue
                key = f"{class_name}.{item.name}"
                if key in methods:
                    continue  # a nearer class defines it
                methods[key] = item
                homes[key] = home
                defined[key] = f"{owner}.{item.name}"
                if _decorated(item, PROPERTIES):
                    properties.add(key)
        if stored is not None:
            members[class_name] = stored


def read_service_module(module: str) -> str:
    return (SERVICES_ROOT / f"{module}.py").read_text(encoding="utf-8")


# --- what a value holds --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Scope:
    """Where an expression is read: the service module, and what its names hold. A name the
    scope does not hold is the module's (``Library.top_value``)."""

    module: str
    names: Mapping[str, Held]
    # the functions whose returned value the reading is inside, so a recursion stops
    stack: frozenset[str] = frozenset[str]()
    method: str = ""  # "Class.method" of the method the walk reads, for `super()`


RETURN_DEPTH = 6  # how many calls deep a returned value is read before the guard stops naming it


def _evaluate(code: Code, scope: Scope, node: ast.expr) -> Held:
    """What ``node`` may be, as far as the guard can name it; a part it cannot name says where
    it comes from."""
    found = _value_of(code, scope, node)
    if found.named or found.origins:
        return found
    return found | Held(origins=frozenset({f"{scope.module}:{ast.unparse(node)}"}))


def _lost_in(code: Code, values: Sequence[Held]) -> Held:
    """What a place the guard cannot follow holds when ``values`` go into it: lost with a
    service object among them, wrapped with only a bound service method, unknown otherwise."""
    if any(_is_service_object(code, value) for value in values):
        return LOST
    if any(_holds_service(code, value) or value.wrapped for value in values):
        return WRAPPED
    return UNKNOWN


def _holds_service(code: Code, value: Held) -> bool:
    """The value is, or may run, a service: an object of a class that bears one, a method bound
    to one (a property's getter is not a value), or something a service went into where the
    guard lost it."""
    return value.lost or _bears(code.bearers, Held(value.classes, value.methods - code.properties))


def _is_service_object(code: Code, value: Held) -> bool:
    """The value is an object of a class that bears a service, or something a service went into
    where the guard lost it. A bound method is not one: the walk reads it wherever it is named."""
    return value.lost or bool(value.classes & code.bearers)


def _value_of(code: Code, scope: Scope, node: ast.expr) -> Held:
    if isinstance(node, ast.Constant | ast.JoinedStr):
        return NOTHING
    if isinstance(node, ast.Name):
        if node.id in scope.names:
            return scope.names[node.id]
        statement = code.library.top_level(scope.module).get(node.id)
        key = f"{scope.module}:{node.id}"
        if (
            isinstance(statement, ast.Assign | ast.AnnAssign)
            and statement.value is not None
            and key not in scope.stack
        ):
            # A module-level value holds what its assignment gives it (`_DOCS = Service(...)`).
            return _evaluate(code, Scope(scope.module, {}, scope.stack | {key}), statement.value)
        return code.library.top_value(scope.module, node.id)
    if isinstance(node, ast.Attribute):
        unbound = _unbound_methods(code, scope, node)
        if unbound:
            return Held(methods=unbound)
        return _member(code, _evaluate(code, scope, node.value), node.attr)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == CLOSURE:
        name = ast.unparse(node.args[0]).strip("'")
        captured = [_evaluate(code, scope, part) for part in node.args[1:]]
        origin = frozenset({f"{scope.module}:def {name}"})
        if any(_holds_service(code, value) or value.lost or value.wrapped for value in captured):
            return Held(named=False, wrapped=True, origins=origin)
        return Held(named=False, origins=origin)
    if isinstance(node, ast.Call):
        return _returned(code, scope, node)
    if isinstance(node, ast.IfExp):
        return _evaluate(code, scope, node.body) | _evaluate(code, scope, node.orelse)
    if isinstance(node, ast.BoolOp):
        return _union(_evaluate(code, scope, value) for value in node.values)
    if isinstance(node, ast.NamedExpr | ast.Await | ast.Starred):
        return _evaluate(code, scope, node.value)
    if isinstance(node, ast.Lambda):
        # A closure is read where it is written, with what it closes over; a service its
        # caller hands it is reported at that call, which runs a callee the guard does not read
        # whole. Over a service it is wrapped, as a bound method is.
        captured = [
            _evaluate(code, scope, part)
            for part in ast.walk(node.body)
            if isinstance(part, ast.Name) and part.id in scope.names
        ]
        if any(_holds_service(code, value) or value.lost or value.wrapped for value in captured):
            return WRAPPED
        return UNKNOWN
    if isinstance(node, ast.BinOp | ast.UnaryOp | ast.Compare):
        # An operator on values that hold no service gives a value that holds none.
        operands = [_evaluate(code, scope, part) for part in ast.iter_child_nodes(node)
                    if isinstance(part, ast.expr)]
        lost = [part for part in operands if _holds_service(code, part) or part.wrapped]
        return _lost_in(code, lost) if lost else NOTHING
    # Anything else (a container, a subscript): built of values that hold no service, it holds
    # none; with a service in it, the guard cannot name what is taken out.
    parts = [
        _evaluate(code, scope, child)
        for child in ast.iter_child_nodes(node)
        if isinstance(child, ast.expr)
    ]
    if any(_holds_service(code, part) for part in parts):
        return _lost_in(code, parts)
    return NOTHING if all(part.named and not part for part in parts) else UNKNOWN


def _classes_named(code: Code, scope: Scope, node: ast.expr) -> frozenset[str]:
    """The classes an expression names as a class: ``Class``, ``module.Class``, and ``type(x)``
    or ``x.__class__`` for each class ``x`` may be an object of."""
    named = _class_named(code.library, scope.module, node)
    if named is not None:
        return frozenset({named[2]})
    inner = _class_of_expression(node)
    return frozenset() if inner is None else _evaluate(code, scope, inner).classes


def _class_of_expression(node: ast.expr) -> ast.expr | None:
    """``x`` of ``type(x)`` or of ``x.__class__``."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "type"
        and len(node.args) == 1
        and not node.keywords
    ):
        return node.args[0]
    if isinstance(node, ast.Attribute) and node.attr == "__class__":
        return node.value
    return None


def _unbound_methods(code: Code, scope: Scope, node: ast.Attribute) -> frozenset[str]:
    """``Class.method`` named on a class the guard read (``Service.method(self.held, ...)``,
    ``type(self.held).method(...)``), as "Class.method"."""
    keys = {f"{name}.{node.attr}" for name in _classes_named(code, scope, node.value)}
    return frozenset(keys & code.methods.keys())


def _member(code: Code, base: Held, attribute: str) -> Held:
    """What ``<base>.<attribute>`` may be: for each class ``base`` may be an object of, its
    method bound to that object, a property's value or a member's. An attribute of a value that
    holds no service holds none."""
    if not base.classes:
        # The attribute of a bound method (``__self__``) is something the guard cannot name; a
        # property's getter is not a value.
        bound = base.methods - code.properties
        return Held(
            named=base.named and not bound, lost=base.lost, wrapped=base.wrapped or bool(bound)
        )
    return _union(
        [Held(named=base.named), *(_attribute(code, owner, attribute) for owner in base.classes)]
    )


def _attribute(code: Code, owner: str, attribute: str) -> Held:
    key = f"{owner}.{attribute}"
    stored = code.held.get(owner, {}).get(attribute)
    if f"{owner}.__getattribute__" in code.methods:
        return LOST  # every attribute of it is computed, which the guard cannot read
    if key in code.methods:
        bound = Held(methods=frozenset({key}))
        if key in code.properties:
            return bound | (UNKNOWN if stored is None else stored)
        return bound
    declared = code.members.get(owner, {}).get(attribute)
    if declared is None or declared not in code.classes:
        # `held_by` also names the function a member is built by (`self.index = build(...)`).
        return _unheld(code, owner) if stored is None else stored
    stored = UNKNOWN if stored is None else stored
    # A member declared as a concrete class is one (pyright holds the annotations); one declared
    # as a protocol is what the objects that build it hand it.
    return Held(
        stored.classes | {declared}, stored.methods, stored.named or declared not in code.protocols
    )


def _unheld(code: Code, owner: str) -> Held:
    """An attribute nothing the guard reads stores: what the class's ``__getattr__`` returns;
    lost on an object that holds a service (it may be one); unknown otherwise."""
    fallback = f"{owner}.__getattr__"
    if fallback in code.methods:
        function = code.methods[fallback]
        found = _returns(code, code.homes[fallback], owner, function)
        return Held(methods=frozenset({fallback})) | found
    return LOST if owner in code.bearers else UNKNOWN


def _class_named(library: Library, module: str, func: ast.expr) -> ClassRef | None:
    """The class of a service module a call builds: ``Class(...)`` or ``module.Class(...)``."""
    if isinstance(func, ast.Name):
        return library.class_of(module, func.id)
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        names = library.names(module)
        sibling = None if names is None else names.modules.get(func.value.id)
        if sibling is not None:
            return library.class_of(sibling, func.attr)
    return None


def _class_called(code: Code, scope: Scope, func: ast.expr) -> ClassRef | None:
    """The class a call builds (``_class_named``), unless a local name shadows it."""
    if isinstance(func, ast.Name) and func.id in scope.names:
        return None
    return _class_named(code.library, scope.module, func)


def _function_called(code: Code, scope: Scope, func: ast.expr) -> tuple[str, Function] | None:
    """The module-level function a call runs (``_function_named``), unless a local name shadows
    it (``serialize_run = lambda ...``)."""
    if isinstance(func, ast.Name) and func.id in scope.names:
        return None
    return _function_named(code.library, scope.module, func)


def _function_named(library: Library, module: str, func: ast.expr) -> tuple[str, Function] | None:
    """The module-level function of a service module a call runs, named directly
    (``function(...)``, however it was imported) or through its module
    (``module.function(...)``), with the module that defines it."""
    if isinstance(func, ast.Name):
        return library.function(module, func.id)
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        names = library.names(module)
        sibling = None if names is None else names.modules.get(func.value.id)
        if sibling is not None:
            return library.function(sibling, func.attr)
    return None


def _argument_values(call: ast.Call) -> list[ast.expr]:
    return [
        *(part.value if isinstance(part, ast.Starred) else part for part in call.args),
        *(keyword.value for keyword in call.keywords),
    ]


def _returned(code: Code, scope: Scope, call: ast.Call) -> Held:
    """What a call may return: an object of the class it builds; what the methods it runs, or
    the function of a service module it runs, say they return. Anything else returns no service
    unless it is handed one."""
    built = _class_called(code, scope, call.func)
    if built is not None:
        return Held(frozenset({built[2]}))
    callee = _evaluate(code, scope, call.func)
    found = Held(named=callee.named, lost=callee.lost, wrapped=callee.wrapped)
    targets = _callees(code, scope, call)
    for body, function, offset in targets:
        found |= _result_of(code, scope, call, body, function, offset)
    if any(f"{owner}.__call__" not in code.methods for owner in callee.classes):
        found |= UNKNOWN  # an object called that the guard cannot read the call of
    if callee or targets:
        return found
    handed = [_evaluate(code, scope, value) for value in _argument_values(call)]
    if any(_holds_service(code, value) or value.wrapped for value in handed):
        return _lost_in(code, handed)  # a call the guard cannot read is handed a service
    return found  # handed no service, it returns none


def _stripped(value: Held) -> Held:
    return Held(value.classes, value.methods, value.named, value.lost, wrapped=value.wrapped)


def _own_nodes(function: Function) -> Iterator[ast.AST]:
    """The nodes of a body, without those of the functions, lambdas and classes inside it."""
    pending: list[ast.AST] = list(function.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, Function | ast.Lambda | ast.ClassDef):
            pending += ast.iter_child_nodes(node)


def _is_stub(function: Function) -> bool:
    """A body that only declares (``...``, ``pass``, a docstring, a ``raise``)."""
    return all(
        isinstance(statement, ast.Pass | ast.Raise)
        or (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
        for statement in function.body
    )


def _result_of(
    code: Code, scope: Scope, call: ast.Call, body: Body, function: Function, offset: int
) -> Held:
    """What a function or method the guard reads returns when ``call`` hands it what it hands:
    its ``return`` expressions read with its parameters bound, whatever its annotation says; a
    stub's annotation. Past ``RETURN_DEPTH`` or in a recursion, its annotation, and lost when the
    call hands it a service."""
    key = body.name if body.is_method else f"{body.module}:{body.name}"
    arguments = _arguments(code, scope, call)
    if key in scope.stack or len(scope.stack) >= RETURN_DEPTH or _is_stub(function):
        declared = _annotation_value(code, body.module, function.returns)
        if _is_stub(function) or not arguments.bear(code):
            return declared
        return declared | LOST
    memo = (
        key,
        offset,
        tuple(_stripped(value) for value in arguments.positional),
        tuple(sorted((name, _stripped(value)) for name, value in arguments.keywords.items())),
        arguments.unpacked,
    )
    if memo in code.returns:
        return code.returns[memo]
    names = _bound(code, body.module, function, arguments, offset)
    first = _parameters(function)[:1]
    if body.is_method and offset == 1 and first:
        classmethod = _decorated(function, frozenset({"classmethod"}))
        names[first[0]] = UNKNOWN if classmethod else Held(frozenset({body.owner}))
    names = _locals(code, body.module, function, names)
    inner = Scope(body.module, names, scope.stack | {key})
    own = list(_own_nodes(function))
    if any(isinstance(node, ast.Yield | ast.YieldFrom) for node in own):
        # A generator: what it yields comes out of a container the guard cannot name.
        yielded = [
            _evaluate(code, inner, node.value)
            for node in own
            if isinstance(node, ast.Yield | ast.YieldFrom) and node.value is not None
        ]
        found = _lost_in(code, yielded) if any(map(_holds_any, yielded)) else NOTHING
    else:
        found = _union(
            _evaluate(code, inner, node.value)
            for node in own
            if isinstance(node, ast.Return) and node.value is not None
        )
    code.returns[memo] = found
    return found


def _holds_any(value: Held) -> bool:
    return bool(value) or value.lost or value.wrapped


def _annotation_value(code: Code, module: str, annotation: ast.expr | None) -> Held:
    """What a value with this annotation may be: an object of each class of a service module it
    names (one it cannot name for a protocol); nothing for an annotation that cannot stand for a
    service; unknown for any other, or none."""
    if annotation is None:
        return UNKNOWN
    names = _union_names(annotation)
    if names is None:
        return UNKNOWN if _service_typed(code, module, annotation) else NOTHING
    found = NOTHING
    for name in names:
        if _names_root(code.library, module, name):
            found |= Held(frozenset({ROOT_CLASS}))
            continue
        built = code.library.class_of(module, name)
        if built is not None:
            found |= Held(frozenset({built[2]}), named=not _is_protocol(built[1]))
        elif _service_typed(code, module, ast.Name(id=name)):
            found |= UNKNOWN
    return found


def _names_root(library: Library, module: str, name: str) -> bool:
    """``name`` is the composition root's class there (``from . import Services``)."""
    names = library.names(module)
    imported = names is not None and names.modules.get(name) == ROOT_CLASS
    return name == ROOT_CLASS and (imported or module == ROOT_MODULE)


def _service_typed(code: Code, module: str, annotation: ast.expr) -> bool:
    """The annotation may stand for a service: it names a protocol of a service module, a class
    whose objects hold a service (``Code.bearers``), a type a service module defines or imports
    that is no class (an alias, followed to what it stands for), a callable, ``object`` or
    ``Any`` as the annotation or a part of its union. A class of a service module whose objects
    hold no service (a row, a form) is none, and so is ``object`` as the item of a container (a
    JSON value): a service put in a container is read where it is put (``Held.lost``)."""
    library = code.library
    pending = [(module, annotation)]
    seen: set[tuple[str, str, bool]] = set()
    while pending:
        home, node = pending.pop()
        for name, nested in _annotation_names(node, False):
            if (home, name, nested) in seen:
                continue
            seen.add((home, name, nested))
            if name == "Callable" or (name in OPEN_TYPES and not nested):
                return True
            found = library.class_of(home, name)
            if found is not None:
                if _is_protocol(found[1]) or found[2] in code.bearers:
                    return True
                continue
            names = library.names(home)
            origin = None if names is None else names.names.get(name)
            if origin is not None:
                alias = library.top_level(origin[0]).get(origin[1])
                if not isinstance(alias, ast.TypeAlias | ast.Assign):
                    return True  # a name of a service module the guard cannot tell the type of
                pending.append((origin[0], alias.value))
                continue
            alias = library.top_level(home).get(name)
            if isinstance(alias, ast.TypeAlias | ast.Assign):
                pending.append((home, alias.value))
    return False


# Subscripted names whose arguments are the annotation itself, not the items of a container.
WRAPPING_TYPES = frozenset(
    {"Optional", "Union", "Annotated", "ClassVar", "Final", "Required", "NotRequired", "ReadOnly"}
)


def _annotation_names(node: ast.expr, nested: bool) -> Iterator[tuple[str, bool]]:
    """Each name an annotation is made of, and whether it stands inside a container's arguments
    (``list[T]``, ``dict[str, T]``) rather than for the value itself."""
    if isinstance(node, ast.Name):
        yield node.id, nested
    elif isinstance(node, ast.Attribute):
        yield node.attr, nested
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            yield from _annotation_names(ast.parse(node.value, mode="eval").body, nested)
        except SyntaxError:
            return
    elif isinstance(node, ast.BinOp):
        yield from _annotation_names(node.left, nested)
        yield from _annotation_names(node.right, nested)
    elif isinstance(node, ast.Subscript):
        yield from _annotation_names(node.value, nested)
        inner = nested or not any(_names_type(node.value, name) for name in WRAPPING_TYPES)
        parts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        for part in parts:
            yield from _annotation_names(part, inner)
    else:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                yield from _annotation_names(child, True)


def _assigned(target: ast.expr, value: ast.expr | None) -> list[tuple[str, ast.expr | None]]:
    """Each name a target binds, with the value it takes (None: one the guard cannot tell)."""
    if isinstance(target, ast.Name):
        return [(target.id, value)]
    if isinstance(target, ast.Starred):
        return _assigned(target.value, value)
    if not isinstance(target, ast.Tuple | ast.List):
        return []
    if (
        isinstance(value, ast.Tuple | ast.List)
        and len(value.elts) == len(target.elts)
        and not any(isinstance(part, ast.Starred) for part in (*value.elts, *target.elts))
    ):
        pairs = zip(target.elts, value.elts, strict=True)
        return [pair for part, given in pairs for pair in _assigned(part, given)]
    # Each name takes a part of the whole, which holds a service only if the whole does.
    return [pair for part in target.elts for pair in _assigned(part, value)]


def _assignments(function: Function) -> list[tuple[str, ast.expr | None]]:
    """Every local name the body binds (by an assignment, a loop, a ``with``), with the value."""
    found: list[tuple[str, ast.expr | None]] = []
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                found += _assigned(target, node.value)
        elif isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr):
            if node.value is not None:
                found += _assigned(node.target, node.value)
        elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
            if isinstance(node.iter, ast.Tuple | ast.List | ast.Set):
                found += [pair for part in node.iter.elts for pair in _assigned(node.target, part)]
            else:
                # An element of what is iterated: read as a subscript of it, which holds no
                # service when the iterable holds none.
                element = ast.Subscript(value=node.iter, slice=ast.Constant(value=0))
                found += _assigned(node.target, element)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            entered = ast.Call(
                func=ast.Attribute(value=node.context_expr, attr="__enter__"), args=[], keywords=[]
            )
            found += _assigned(node.optional_vars, entered)
        elif isinstance(node, ast.Match):
            found += _captured(node)
        if node is not function and isinstance(node, Function | ast.Lambda):
            found += _defaults(node.args)
            if isinstance(node, Function):
                found.append((node.name, _closure(node)))
    return found


def _captured(node: ast.Match) -> list[tuple[str, ast.expr | None]]:
    """The names a ``match`` binds: a whole-subject capture holds the subject, any other an item
    of it."""
    found: list[tuple[str, ast.expr | None]] = []
    element = ast.Subscript(value=node.subject, slice=ast.Constant(value=0))
    for case in node.cases:
        top = case.pattern
        while isinstance(top, ast.MatchAs) and top.name is not None:
            found.append((top.name, node.subject))
            if top.pattern is None:
                break
            top = top.pattern
        for part in ast.walk(case.pattern):
            name = None
            if isinstance(part, ast.MatchAs | ast.MatchStar):
                name = part.name
            elif isinstance(part, ast.MatchMapping):
                name = part.rest
            if name is not None and all(name != bound for bound, _ in found):
                found.append((name, element))
    return found


def _defaults(arguments: ast.arguments) -> list[tuple[str, ast.expr | None]]:
    """The parameters of a function or lambda written inside a body that have a default, with
    it (``lambda docs=self.documents: ...``)."""
    ordered = [*arguments.posonlyargs, *arguments.args]
    defaulted = ordered[len(ordered) - len(arguments.defaults) :]
    pairs = list(zip(defaulted, arguments.defaults, strict=True))
    pairs += [
        (argument, default)
        for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True)
        if default is not None
    ]
    return [(argument.arg, default) for argument, default in pairs]


CLOSURE = "<closure>"


def _closure(function: Function) -> ast.expr:
    """A function written inside a body, as a value: a closure over the names its body reads
    (``CLOSURE(name, *names)``, which ``_value_of`` reads)."""
    read: list[ast.expr] = [
        ast.Name(id=node.id)
        for node in ast.walk(function)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    ]
    named = ast.Constant(function.name)
    return ast.Call(func=ast.Name(id=CLOSURE), args=[named, *read], keywords=[])


def _locals(
    code: Code, module: str, function: Function, names: Mapping[str, Held]
) -> dict[str, Held]:
    """``names``, and every local name the body binds, each holding what any of its assignments
    may give it (read again until nothing changes; a name holds nothing before it is bound)."""
    bound = code.library.assignments(function)
    found = {name: NOTHING for name, _ in bound} | dict(names)
    changed = True
    while changed:
        changed = False
        scope = Scope(module, dict(found))
        for name, value in bound:
            joined = found[name] | (UNKNOWN if value is None else _evaluate(code, scope, value))
            if joined != found[name]:
                found[name] = joined
                changed = True
    return found


# --- what the objects the services build hold ----------------------------------------------------


@dataclass(frozen=True, slots=True)
class Arguments:
    """What a call hands over: its positional values in order, its keywords, and whether it
    unpacks something (``*parts``, ``**options``) the guard cannot bind to a parameter."""

    positional: tuple[Held, ...]
    keywords: Mapping[str, Held]
    unpacked: bool

    def bear(self, code: Code) -> bool:
        """Some argument is, or may run, a service (``_holds_service``)."""
        values = (*self.positional, *self.keywords.values())
        return any(_holds_service(code, value) for value in values)


UNCLEAR = Arguments((), {}, True)  # a call the guard cannot tell the arguments of


def _arguments(code: Code, scope: Scope, call: ast.Call) -> Arguments:
    positional: list[Held] = []
    unpacked = False
    for argument in call.args:
        if isinstance(argument, ast.Starred):
            unpacked = True
            break
        positional.append(_evaluate(code, scope, argument))
    keywords: dict[str, Held] = {}
    for keyword in call.keywords:
        if keyword.arg is None:
            unpacked = True
        else:
            keywords[keyword.arg] = _evaluate(code, scope, keyword.value)
    return Arguments(tuple(positional), keywords, unpacked)


def _bound(
    code: Code, module: str, function: Function, arguments: Arguments | None, offset: int
) -> dict[str, Held]:
    """What each parameter of ``function`` after the first ``offset`` holds when it is handed
    ``arguments``: the argument, else its default, else nothing (such a call fails); unknown where
    an unpacked argument may fill it. Without arguments (no call the guard reads), what its
    annotation says."""
    spec = function.args
    ordered = [*spec.posonlyargs, *spec.args]
    positional = ordered[offset:]
    every = [*positional, *spec.kwonlyargs]
    names: dict[str, Held] = {}
    if arguments is None:
        names = {
            argument.arg: _annotation_value(code, module, argument.annotation)
            for argument in every
        }
    else:
        defaults: dict[str, ast.expr] = {
            argument.arg: default
            for argument, default in zip(
                ordered[len(ordered) - len(spec.defaults) :], spec.defaults, strict=True
            )
        }
        defaults.update(
            (argument.arg, default)
            for argument, default in zip(spec.kwonlyargs, spec.kw_defaults, strict=True)
            if default is not None
        )
        # A call hands fewer arguments than there are parameters, or more to `*args`.
        given = dict(
            zip((argument.arg for argument in positional), arguments.positional, strict=False)
        )
        for argument in every:
            if argument.arg in given:
                names[argument.arg] = given[argument.arg]
            elif argument.arg in arguments.keywords:
                names[argument.arg] = arguments.keywords[argument.arg]
            elif arguments.unpacked:
                names[argument.arg] = UNKNOWN
            elif argument.arg in defaults:
                names[argument.arg] = _evaluate(code, Scope(module, {}), defaults[argument.arg])
            else:
                names[argument.arg] = NOTHING
    for rest in (spec.vararg, spec.kwarg):
        if rest is not None:
            names[rest.arg] = UNKNOWN
    return names


def _static_names(code: Code, module: str, function: Function, owner: str) -> dict[str, Held]:
    """What the parameters of a function hold: for a module-level function the service modules
    call and never take as a value, what those calls hand it; otherwise what the annotations
    say, ``self`` an object of the class that owns the method."""
    sites = None if owner else code.entries.get(f"{module}:{function.name}")
    if sites:
        names: dict[str, Held] = {}
        for arguments in sites:
            _merge(names, _bound(code, module, function, arguments, 0))
        return names
    names = _bound(code, module, function, None, 0)
    first = _parameters(function)[:1]
    if owner and first and not _is_static(function):
        names[first[0]] = (
            UNKNOWN
            if _decorated(function, frozenset({"classmethod"}))
            else Held(frozenset({owner}))
        )
    return names


def _self_stores(function: Function) -> list[tuple[str, ast.expr | None, ast.expr | None]]:
    """``self.<attribute> = <value>`` anywhere in a method: the attribute, the value (None where
    the guard cannot tell which part of it is stored) and the assignment's annotation."""
    first = _parameters(function)[:1]
    if not first or _is_static(function):
        return []
    found: list[tuple[str, ast.expr | None, ast.expr | None]] = []

    def store(target: ast.expr, value: ast.expr | None, annotation: ast.expr | None) -> None:
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == first[0]
        ):
            found.append((target.attr, value, annotation))
        elif isinstance(target, ast.Tuple | ast.List):
            values = value.elts if isinstance(value, ast.Tuple | ast.List) else None
            for index, part in enumerate(target.elts):
                matched = values is not None and len(values) == len(target.elts)
                store(part, values[index] if values is not None and matched else None, None)

    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                store(target, node.value, None)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            store(node.target, node.value, node.annotation)
        elif isinstance(node, ast.AugAssign):
            store(node.target, node.value, None)
    return found


def _stores_of(
    code: Code, module: str, function: Function, owner: str, names: Mapping[str, Held]
) -> tuple[dict[str, Held], Scope]:
    """What a method stores in ``self`` when its parameters hold ``names``, and the scope it read
    the stores in."""
    first = _parameters(function)[:1]
    names = {**names, first[0]: Held(frozenset({owner}))}
    scope = Scope(module, _locals(code, module, function, names))
    stores: dict[str, Held] = {}
    for attribute, value, _ in code.library.self_stores(function):
        _merge(stores, {attribute: UNKNOWN if value is None else _evaluate(code, scope, value)})
    return stores, scope


def _merge(into: dict[str, Held], more: Mapping[str, Held]) -> None:
    for name, value in more.items():
        into[name] = into[name] | value if name in into else value


def _is_super_init(call: ast.Call) -> bool:
    func = call.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "__init__"
        and isinstance(func.value, ast.Call)
        and isinstance(func.value.func, ast.Name)
        and func.value.func.id == "super"
    )


def _built_stores(
    code: Code,
    owner: str,
    line: Sequence[Line],
    arguments: Arguments | None,
) -> dict[str, Held]:
    """What an object of ``owner`` stores when it is built with ``arguments``: the nearest
    ``__init__`` up its line, and each one an ``__init__`` hands on to (``super().__init__``), or
    a dataclass's fields."""
    for index, (home, node, _) in enumerate(line):
        init = next(
            (item for item in node.body if isinstance(item, Function) and item.name == "__init__"),
            None,
        )
        if init is not None:
            names = _bound(code, home, init, arguments, 1)
            stores, scope = _stores_of(code, home, init, owner, names)
            for call in _calls(init):
                if _is_super_init(call):
                    handed = _arguments(code, scope, call)
                    _merge(stores, _built_stores(code, owner, line[index + 1 :], handed))
            return stores
        if _dataclass_decorator(node) is not None:
            return _field_stores(code, line[index:], arguments)
    return {}


def _field_stores(
    code: Code,
    line: Sequence[Line],
    arguments: Arguments | None,
) -> dict[str, Held]:
    """What the fields of a dataclass (a base's first) hold when it is built with ``arguments``."""
    fields = [(home, field) for home, node, _ in reversed(line) for field in _fields(node)]
    order = [field.name for _, field in fields if not field.keyword_only]
    given = {} if arguments is None else dict(zip(order, arguments.positional, strict=False))
    stores: dict[str, Held] = {}
    for home, field in fields:
        if arguments is None:
            stores[field.name] = _annotation_value(code, home, field.annotation)
        elif field.name in given:
            stores[field.name] = given[field.name]
        elif field.name in arguments.keywords:
            stores[field.name] = arguments.keywords[field.name]
        elif arguments.unpacked:
            stores[field.name] = UNKNOWN
        elif field.default is not None:
            stores[field.name] = _evaluate(code, Scope(home, {}), field.default)
        else:
            stores[field.name] = NOTHING
    return stores


@dataclass(frozen=True, slots=True)
class Bound:
    """What ``bind_members`` read from the calls that build objects and hand them values."""

    held: Mapping[str, Mapping[str, Held]]  # class -> attribute -> what is stored there
    carriers: Mapping[str, str]  # a class built with a service -> the module that defines it
    handovers: frozenset[str]  # "Services:<target>" of a service the root hands to the unread
    entries: Mapping[str, Sequence[Arguments] | None]  # as `Code.entries`


@dataclass(frozen=True, slots=True)
class Calls:
    """The calls of the service modules that build an object or hand a method values to store."""

    built: Mapping[str, Sequence[Arguments]]  # class -> the arguments of each call that builds one
    called: Mapping[str, Sequence[Arguments]]  # "Class.method" that stores a parameter -> calls
    unclear: frozenset[str]  # a storing method's name called on what the guard cannot name
    carriers: Mapping[str, str]
    handovers: frozenset[str]
    entries: Mapping[str, Sequence[Arguments] | None]
    stores: Mapping[str, Mapping[str, Held]]  # class -> attribute -> what others store there


def _storing(code: Code) -> dict[str, Function]:
    """The methods other than ``__init__`` that store a parameter in ``self`` (``bind``)."""
    found: dict[str, Function] = {}
    for key, function in code.methods.items():
        parameters = set(_parameters(function)[1:]) | {a.arg for a in function.args.kwonlyargs}
        if key.endswith(".__init__") or not parameters:
            continue
        for _, value, _ in code.library.self_stores(function):
            if value is not None and any(
                isinstance(node, ast.Name) and node.id in parameters for node in ast.walk(value)
            ):
                found[key] = function
                break
    return found


def _every_function(code: Code, modules: Sequence[str]) -> Iterator[tuple[str, str, Function]]:
    """(module, class that owns it or "", function) for every method of a class read (inherited
    ones under the class that inherits them) and every other function of the modules."""
    for key, function in code.methods.items():
        yield code.homes[key], key.split(".", 1)[0], function
    for module in modules:
        tree = code.library.tree(module)
        for node in [] if tree is None else tree.body:
            if isinstance(node, Function):
                yield module, "", node
            elif isinstance(node, ast.ClassDef):
                owner = code.library.ident(module, node.name)
                if code.classes.get(owner) == module:
                    continue  # read: its methods are yielded above
                for item in node.body:
                    if isinstance(item, Function):
                        yield module, owner, item


def _declares_services(code: Code, module: str, node: ast.ClassDef) -> bool:
    """The class's ``__init__`` or fields take an object of a service by its annotation."""
    annotations = [field.annotation for field in _fields(node)]
    for item in node.body:
        if isinstance(item, Function) and item.name == "__init__":
            annotations += [
                argument.annotation
                for argument in (*item.args.args, *item.args.kwonlyargs)
                if argument.annotation is not None
            ]
    return any(
        found[2] in code.bearers
        for annotation in annotations
        for name in (_union_names(annotation) or ())
        if (found := code.library.class_of(module, name)) is not None
    )


def read_calls(code: Code, modules: Sequence[str]) -> Calls:
    """Every call in the modules that builds an object of a service module or runs a method
    that stores a parameter, with what it hands over; and in the composition root's
    ``__init__``, every service handed to something the guard does not read."""
    storing = _storing(code)
    stored_names = {key.rsplit(".", 1)[1] for key in storing}
    built: dict[str, list[Arguments]] = {}
    called: dict[str, list[Arguments]] = {}
    unclear: set[str] = set()
    carriers: dict[str, str] = {}
    handovers: set[str] = set()
    entries: dict[str, list[Arguments]] = {}
    taken: set[str] = set()
    stores: dict[str, dict[str, Held]] = {}
    places: list[tuple[Scope, list[ast.Call]]] = []
    for module in modules:
        taken |= code.library.taken_at_top(module)
        # The calls a module makes outside its functions (`STANDARD = AnswerForm(...)`).
        places.append((Scope(module, {}), _top_calls(code.library, module)))
    for module, owner, function in _every_function(code, modules):
        names = _static_names(code, module, function, owner)
        scope = Scope(module, _locals(code, module, function, names))
        taken |= code.library.taken(module, function)
        places.append((scope, code.library.calls(function)))
        _merge_held(stores, _foreign_stores(code, scope, function, owner))
        handovers |= _global_stores(code, scope, function)
        if owner == ROOT_CLASS and function.name == "__init__":
            handovers |= _root_handovers(code, scope, function)
    for scope, calls in places:
        module = scope.module
        for call in calls:
            entry = _function_called(code, scope, call.func)
            if entry is not None:
                key = f"{entry[0]}:{entry[1].name}"
                entries.setdefault(key, []).append(_arguments(code, scope, call))
            target = _class_called(code, scope, call.func)
            if target is not None:
                home, node, name = target
                arguments = _arguments(code, scope, call)
                built.setdefault(name, []).append(arguments)
                if name not in code.classes and (
                    arguments.bear(code) or _declares_services(code, home, node)
                ):
                    carriers[name] = home
            elif isinstance(call.func, ast.Attribute) and call.func.attr in stored_names:
                receiver = _evaluate(code, scope, call.func.value)
                if not receiver.named:
                    unclear.add(call.func.attr)
                for name in receiver.classes:
                    key = f"{name}.{call.func.attr}"
                    if key in storing:
                        called.setdefault(key, []).append(_arguments(code, scope, call))
    every: dict[str, Sequence[Arguments] | None] = {
        key: None if key in taken else tuple(calls) for key, calls in entries.items()
    }
    every.update(dict.fromkeys(taken))
    return Calls(built, called, frozenset(unclear), carriers, frozenset(handovers), every, stores)


def _global_stores(code: Code, scope: Scope, function: Function) -> set[str]:
    """A service, or what one went into, stored in a module global (``global _DOCS``), as
    "global module.name <- what is stored": any code may take it from there."""
    names = {
        name for node in ast.walk(function) if isinstance(node, ast.Global) for name in node.names
    }
    found: set[str] = set()
    for name, value in code.library.assignments(function):
        if name not in names or value is None:
            continue
        stored = _evaluate(code, scope, value)
        if _holds_service(code, stored) or stored.lost or stored.wrapped:
            found.add(f"global {scope.module}.{name} <- {_described(stored)}")
    return found


def _top_calls(library: Library, module: str) -> list[ast.Call]:
    """The calls in a module's statements outside its functions, its class bodies' included."""
    tree = library.tree(module)
    found: list[ast.Call] = []
    for node in [] if tree is None else tree.body:
        parts = node.body if isinstance(node, ast.ClassDef) else [node]
        for part in parts:
            if not isinstance(part, Function | ast.ClassDef):
                found += [call for call in ast.walk(part) if isinstance(call, ast.Call)]
    return found


def _foreign_stores(
    code: Code, scope: Scope, function: Function, owner: str
) -> dict[str, dict[str, Held]]:
    """``<object>.<attribute> = <value>`` where the object is one of a class read and is not the
    method's own ``self`` (``self.links.x = ...``, the root's ``self.a.b = self.c``): class ->
    attribute -> what is stored there."""
    first = _parameters(function)[:1] if owner and not _is_static(function) else []
    found: dict[str, dict[str, Held]] = {}
    for node in ast.walk(function):
        pairs: list[tuple[ast.expr, ast.expr]] = []
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign | ast.AugAssign) and node.value is not None:
            pairs = [(node.target, node.value)]
        for target, value in pairs:
            if not isinstance(target, ast.Attribute) or (
                isinstance(target.value, ast.Name) and target.value.id in first
            ):
                continue
            for name in _evaluate(code, scope, target.value).classes & code.classes.keys():
                _merge(found.setdefault(name, {}), {target.attr: _evaluate(code, scope, value)})
    return found


def _merge_held(into: dict[str, dict[str, Held]], more: Mapping[str, Mapping[str, Held]]) -> None:
    for owner, values in more.items():
        _merge(into.setdefault(owner, {}), values)


def _names_taken(library: Library, module: str, node: ast.AST) -> set[str]:
    """"module:function" of each module-level function of a service module the code names other
    than to call it (a function passed on as a value may be called with anything)."""
    called = {id(call.func) for call in ast.walk(node) if isinstance(call, ast.Call)}
    found: set[str] = set()
    for part in ast.walk(node):
        if isinstance(part, ast.Name | ast.Attribute) and id(part) not in called:
            entry = _function_named(library, module, part)
            if entry is not None:
                found.add(f"{entry[0]}:{entry[1].name}")
    return found


def _reads_call(code: Code, scope: Scope, call: ast.Call) -> bool:
    """The guard reads what the call runs: a class it read, a service method, or a function of a
    service module."""
    built = _class_called(code, scope, call.func)
    if built is not None:
        return built[2] in code.classes
    return bool(_evaluate(code, scope, call.func).methods) or (
        _function_called(code, scope, call.func) is not None
    )


def _root_handovers(code: Code, scope: Scope, function: Function) -> set[str]:
    """Where the composition root hands a service, or a method bound to one, to an object or a
    call the guard does not read, which may call it later."""
    found: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and not _reads_call(code, scope, node):
            for value in _argument_values(node):
                handed = _evaluate(code, scope, value)
                if _holds_service(code, handed) or handed.wrapped:
                    found.add(f"{ROOT_CLASS}:{ast.unparse(node.func)} <- {_described(handed)}")
        stores: list[tuple[ast.expr, ast.expr]] = []
        if isinstance(node, ast.Assign):
            stores = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign | ast.AugAssign) and node.value is not None:
            stores = [(node.target, node.value)]
        for target, value in stores:
            if not isinstance(target, ast.Attribute) or (
                isinstance(target.value, ast.Name) and target.value.id == "self"
            ):
                continue
            if _evaluate(code, scope, target.value).classes & code.classes.keys():
                continue  # an object of a class read holds it (`_foreign_stores`)
            stored = _evaluate(code, scope, value)
            if _holds_service(code, stored) or stored.wrapped:
                found.add(f"{ROOT_CLASS}:{ast.unparse(target)} <- {_described(stored)}")
    return found


def bind_members(code: Code, modules: Sequence[str]) -> Bound:
    """What each class read (and the composition root) holds in each attribute: what the calls
    that build its objects hand its ``__init__`` (or its fields), what the calls of a method that
    stores a parameter hand that method (``bind(...)``), what any other method stores, and what
    a property returns. A class that no call the guard reads builds stores what the annotations
    of its ``__init__`` say."""
    calls = read_calls(code, modules)
    held: dict[str, dict[str, Held]] = {}
    below = _subclasses(code)
    for owner, module in [*code.classes.items(), (ROOT_CLASS, ROOT_MODULE)]:
        line = lineage(code.library, module, owner)
        stores: dict[str, Held] = {}
        # A base no call builds is only ever one of its subclasses (`_subclasses`, below).
        built = calls.built.get(owner) or ([] if below.get(owner) else [None])
        for arguments in built:
            _merge(stores, _built_stores(code, owner, line, arguments))
        _merge(stores, calls.stores.get(owner, {}))
        _merge(stores, _class_attributes(code, line))
        seen = {"__init__"}
        for home, node, _ in line:
            for item in node.body:
                if not isinstance(item, Function) or item.name in seen:
                    continue
                seen.add(item.name)
                key = f"{owner}.{item.name}"
                if _decorated(item, PROPERTIES):
                    _merge(stores, {item.name: _returns(code, home, owner, item)})
                    continue
                entries: list[Arguments | None] = [*calls.called.get(key, ())] or [None]
                if item.name in calls.unclear and key in calls.called:
                    entries.append(UNCLEAR)
                if not code.library.self_stores(item):
                    continue
                for arguments in entries:
                    names = _bound(code, home, item, arguments, 1)
                    _merge(stores, _stores_of(code, home, item, owner, names)[0])
        if stores:
            held[owner] = stores
    for base, subclasses in below.items():
        if base in calls.built:
            continue
        for subclass in subclasses:
            _merge(held.setdefault(base, {}), held.get(subclass, {}))
    return Bound(held, calls.carriers, calls.handovers, calls.entries)


def _class_attributes(code: Code, line: Sequence[Line]) -> dict[str, Held]:
    """What a class body binds outside its methods (``_parse = staticmethod(parse)``), read in
    its module; a dataclass's fields are its objects' and are read where it is built."""
    found: dict[str, Held] = {}
    for home, node, _ in line:
        fields = {field.name for field in _fields(node)}
        for item in node.body:
            if isinstance(item, ast.Assign):
                names = [name for target in item.targets for name in _target_names(target)]
                value: ast.expr | None = item.value
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                names, value = [item.target.id], item.value
            else:
                continue
            for name in names:
                if name not in fields and name not in found:
                    read = NOTHING if value is None else _evaluate(code, Scope(home, {}), value)
                    found[name] = read
    return found


def _subclasses(code: Code) -> dict[str, set[str]]:
    """Each class read -> the classes read that have it up their line."""
    found: dict[str, set[str]] = {}
    for owner, module in code.classes.items():
        for home, node, _ in lineage(code.library, module, owner)[1:]:
            found.setdefault(code.library.ident(home, node.name), set()).add(owner)
    return found


def _returns(code: Code, module: str, owner: str, function: Function) -> Held:
    """What a property's body returns; what its annotation says when it returns nothing (a
    protocol's property)."""
    names = _static_names(code, module, function, owner)
    scope = Scope(module, _locals(code, module, function, names))
    returned = [
        node.value
        for node in ast.walk(function)
        if isinstance(node, ast.Return) and node.value is not None
    ]
    if not returned:
        return _annotation_value(code, module, function.returns)
    return _union(_evaluate(code, scope, value) for value in returned)


def _declarations(code: Code, owner: str) -> dict[str, tuple[str, ast.expr | None]]:
    """Each attribute an object of the class stores or a property of it returns, with the module
    and the annotation it is declared with, if any: the assignment's own, that of the parameter
    it stores, a field's, a property's return."""
    found: dict[str, tuple[str, ast.expr | None]] = {}

    def note(attribute: str, home: str, annotation: ast.expr | None) -> None:
        if attribute not in found or found[attribute][1] is None:
            found[attribute] = (home, annotation)

    seen: set[str] = set()
    for home, node, _ in lineage(code.library, code.classes[owner], owner):
        for field in _fields(node):
            note(field.name, home, field.annotation)
        for item in node.body:
            if not isinstance(item, Function) or (item.name in seen and item.name != "__init__"):
                continue
            seen.add(item.name)
            if _decorated(item, PROPERTIES):
                note(item.name, home, item.returns)
                continue
            parameters = {
                argument.arg: argument.annotation
                for argument in (*item.args.posonlyargs, *item.args.args, *item.args.kwonlyargs)
            }
            for attribute, value, annotation in code.library.self_stores(item):
                if annotation is None and isinstance(value, ast.Name):
                    annotation = parameters.get(value.id)
                note(attribute, home, annotation)
    return found


def _described(value: Held | None) -> str:
    """What a value holds, for a key: where the part the guard cannot name comes from, else
    the classes and methods it names."""
    if value is None:
        return "nothing stored"
    return ", ".join(sorted(value.origins) or sorted(value.classes | value.methods)) or "nothing"


def _unnamed(code: Code, handovers: Iterable[str]) -> frozenset[str]:
    """Each attribute of a class read that may hold a service and holds what the guard cannot
    name, as "Class.attribute <- what is stored there", and each hand-over of the root. An
    attribute may hold a service when its annotation may stand for one, when it has none, and,
    whatever its annotation, when a service or a method bound to one went into what it holds."""
    found = set(handovers)
    for owner, module in code.classes.items():
        if owner in code.protocols:
            continue  # a protocol declares what an object that meets it holds; it stores nothing
        declarations = _declarations(code, owner)
        # An attribute only other objects store holds what they store, with no annotation.
        for attribute in code.held.get(owner, {}).keys() - declarations.keys():
            declarations[attribute] = (module, None)
        for attribute, (home, annotation) in declarations.items():
            value = code.held.get(owner, {}).get(attribute)
            if value is not None and (value.lost or value.wrapped):
                found.add(f"{owner}.{attribute} <- {_described(value)}")
                continue
            if annotation is not None and not _service_typed(code, home, annotation):
                continue
            declared = code.members.get(owner, {}).get(attribute)
            if declared in code.classes and declared not in code.protocols:
                continue  # an object of the class it names (pyright holds the annotations)
            if value is None or not value.named:
                found.add(f"{owner}.{attribute} <- {_described(value)}")
    return frozenset(found)


# --- reading a body ------------------------------------------------------------------------------


def _parameters(function: Function) -> list[str]:
    return [argument.arg for argument in (*function.args.posonlyargs, *function.args.args)]


def _all_parameters(function: Function) -> set[str]:
    return {*_parameters(function), *(argument.arg for argument in function.args.kwonlyargs)}


def _body(function: Function) -> list[ast.stmt]:
    """The statements after the docstring."""
    body = function.body
    first = body[0] if body else None
    if (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        return body[1:]
    return body


def _literal(call: ast.Call) -> str | None:
    first = call.args[0] if len(call.args) == 1 else None
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def opening_checks(function: Function) -> list[tuple[str, str, str | None]]:
    """The checks that open the body: (parameter, "require" or "require_human", literal scope)."""
    parameters = _all_parameters(function)
    checks: list[tuple[str, str, str | None]] = []
    for statement in _body(function):
        call = statement.value if isinstance(statement, ast.Expr) else None
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id in parameters
            and call.func.attr in CHECKS
        ):
            break
        checks.append((call.func.value.id, call.func.attr, _literal(call)))
    return checks


def _opening_scopes(function: Function, actor: str) -> set[str]:
    return {
        scope
        for receiver, check, scope in opening_checks(function)
        if receiver == actor and check == "require" and scope is not None
    }


def _required(function: Function, actor: str, where: str) -> tuple[set[str], list[str]]:
    """Every scope an `actor.require(...)` in the body names, and the calls that compute one."""
    scopes: set[str] = set()
    problems: list[str] = []
    for call in _calls(function):
        if (
            isinstance(call.func, ast.Attribute)
            and call.func.attr == "require"
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == actor
        ):
            scope = _literal(call)
            if scope is None:
                problems.append(f"{where}:{call.lineno} checks a scope the guard cannot read")
            else:
                scopes.add(scope)
    return scopes, problems


def _calls(function: Function) -> Iterator[ast.Call]:
    return (node for node in ast.walk(function) if isinstance(node, ast.Call))


def _receiver(call: ast.Call, function: Function, name: str | None, offset: int) -> str | None:
    """The parameter of ``function`` that ``call`` passes the local ``name`` to."""
    if name is None:
        return None
    positional = _parameters(function)[offset:]
    for index, argument in enumerate(call.args):
        if isinstance(argument, ast.Name) and argument.id == name and index < len(positional):
            return positional[index]
    accepted = _all_parameters(function)
    for keyword in call.keywords:
        if (
            keyword.arg in accepted
            and isinstance(keyword.value, ast.Name)
            and keyword.value.id == name
        ):
            return keyword.arg
    return None


@dataclass(frozen=True, slots=True)
class Body:
    """A body the walk reads for a service: a method, or a module-level function, in which one
    name stands for an object of a service class."""

    owner: str  # the service class whose object the body holds
    host: str  # the name it holds it under: "self", or the parameter that received it
    module: str  # the service module the body is in
    name: str  # "Class.method" of a method, the function's own name otherwise
    is_method: bool


@dataclass(frozen=True, slots=True)
class Walked:
    """What a walk from some service methods arrived at."""

    methods: frozenset[str]  # every service method read, as "Class.method"
    beside: tuple[Body, ...]  # every function beside a class read for a service
    # "<body>:<line>" of a service handed to a call the guard cannot read, or of a `super()` call
    unread: tuple[str, ...]
    # "<body>:<line>" of a reach into a service by a name computed at run time (`getattr`)
    dynamic: tuple[str, ...] = ()
    # "<body>: <callee>(<argument>)" of a held service object, or a thing a service went into,
    # handed to a call the guard cannot read; "<body>: <callee>(...)" of a call of a thing a
    # service object went into
    handed_off: tuple[str, ...] = ()
    # "<body> (@<decorator>)" of a body read whose decorator the guard does not model
    decorated: tuple[str, ...] = ()


def _method_body(code: Code, key: str, host: str = "self") -> Body:
    return Body(key.split(".", 1)[0], host, code.homes.get(key, ""), key, True)


def _function_of(code: Code, body: Body) -> Function | None:
    if body.is_method:
        return code.methods.get(body.name)
    names = code.library.names(body.module)
    return None if names is None else names.functions.get(body.name)


def _scope(code: Code, body: Body, function: Function) -> Scope:
    """A body as the walk reads it: its host stands for an object of its owner, every other
    parameter for what its annotation says, and every local name for what it is given
    (``plans = self.plans``)."""
    names = _bound(code, body.module, function, None, 0)  # what the annotations say
    first = _parameters(function)[:1]
    if body.is_method and first and not _is_static(function):
        names[first[0]] = Held(frozenset({body.name.split(".", 1)[0]}))
    if body.host:
        names[body.host] = Held(frozenset({body.owner}))
    method = body.name if body.is_method else ""
    return Scope(body.module, _locals(code, body.module, function, names), method=method)


def _bindings(call: ast.Call, function: Function, offset: int) -> Iterator[tuple[ast.expr, str]]:
    """Each argument of ``call`` with the parameter of ``function`` that receives it, as far as
    the guard can tell: positional ones up to a starred argument, and the keywords it names."""
    positional = _parameters(function)[offset:]
    for index, argument in enumerate(call.args):
        if isinstance(argument, ast.Starred) or index >= len(positional):
            break
        yield argument, positional[index]
    accepted = _all_parameters(function)
    for keyword in call.keywords:
        if keyword.arg in accepted:
            yield keyword.value, keyword.arg


def _callees(code: Code, scope: Scope, call: ast.Call) -> list[tuple[Body, Function, int]]:
    """What ``call`` runs, when the guard can read it: each service method the called value may
    be bound to (``self.<method>``, ``self.<attribute>.<method>``, a method held as a value, a
    method named on its class or on ``type(x)``, an object's ``__call__``), or a module-level
    function of a service module (``_function_named``). With the body it would be read as before
    anything is handed to it, and the number of leading parameters the call does not fill (a
    method's ``self``)."""
    found: list[tuple[Body, Function, int]] = []
    func = call.func
    if _is_super_init(call):
        base = _super_init(code, scope)
        return [] if base is None else [(*base, 1)]
    built = _class_called(code, scope, func)
    if built is not None:
        # Building an object runs its `__init__`, handed what the call hands.
        init = f"{built[2]}.__init__"
        if init in code.methods:
            found.append((_method_body(code, init), code.methods[init], 1))
        return found
    unbound = frozenset[str]()
    if isinstance(func, ast.Attribute):
        unbound = _unbound_methods(code, scope, func)
    callee = _evaluate(code, scope, func)
    called = {f"{owner}.__call__" for owner in callee.classes} & code.methods.keys()
    for key in sorted((callee.methods - code.properties) | called):
        method = code.methods[key]
        # A method called on its class is handed its `self` as the first argument; a class
        # method is handed its class however it is called.
        classmethod = _decorated(method, frozenset({"classmethod"}))
        bound = (key not in unbound and not _is_static(method)) or classmethod
        found.append((_method_body(code, key), method, 1 if bound else 0))
    function = _function_called(code, scope, func)
    if function is not None:
        module, node = function
        found.append((Body("", "", module, node.name, False), node, 0))
    return found


def _super_init(code: Code, scope: Scope) -> tuple[Body, Function] | None:
    """The ``__init__`` that ``super().__init__(...)`` runs in the method the walk reads: the
    next one up the line of the class whose body defines that method."""
    if not scope.method:
        return None
    owner = scope.method.split(".", 1)[0]
    defining = code.defined.get(scope.method, scope.method).split(".", 1)[0]
    line = lineage(code.library, code.classes.get(owner, scope.module), owner)
    idents = [code.library.ident(home, node.name) for home, node, _ in line]
    start = idents.index(defining) + 1 if defining in idents else len(line)
    for home, node, _ in line[start:]:
        for item in node.body:
            if isinstance(item, Function) and item.name == "__init__":
                key = f"{code.library.ident(home, node.name)}.__init__"
                found = code.methods.get(key)
                return None if found is None else (Body(owner, "self", home, key, True), found)
    return None


def _wholly_read(code: Code, scope: Scope, call: ast.Call) -> bool:
    """Every thing ``call`` may run is one the guard reads: a class it read, a module-level
    function of a service module, the ``__init__`` up the line that ``super().__init__`` runs, or
    a callee whose every alternative is a service method (an object called is read through its
    ``__call__``). One alternative the guard cannot name is enough for a hand-over to go where it
    cannot follow."""
    if _is_super_init(call):
        return _super_init(code, scope) is not None
    built = _class_called(code, scope, call.func)
    if built is not None:
        return built[2] in code.classes
    if _function_called(code, scope, call.func) is not None:
        return True
    callee = _evaluate(code, scope, call.func)
    objects_read = all(f"{owner}.__call__" in code.methods for owner in callee.classes)
    return callee.named and not callee.lost and bool(callee) and objects_read


def handed_to(code: Code, scope: Scope, call: ast.Call) -> list[tuple[ast.expr, Body]]:
    """The bodies ``call`` hands an object of a service class to, each with the argument that
    carries it (the body's own service, one it holds, a local name for one, what a method
    returns), positionally or by keyword, to a function or a method the guard can read
    (``_callees``). In the body it arrives in, the parameter that received it stands for an
    object of that class."""
    return [
        (value, Body(owner, parameter, target.module, target.name, target.is_method))
        for target, function, offset in _callees(code, scope, call)
        for value, parameter in _bindings(call, function, offset)
        for owner in sorted(_evaluate(code, scope, value).classes & code.classes.keys())
    ]


def _carried(code: Code, scope: Scope, call: ast.Call) -> list[Body]:
    """A call that builds an object of a class read with a service, or a method bound to one,
    among its arguments: every method of that class, read with ``self`` standing for the object,
    whose members hold what the calls that build it hand it (``bind_members``)."""
    built = _class_called(code, scope, call.func)
    if built is None or built[2] not in code.classes:
        return []
    handed = (_evaluate(code, scope, value) for value in _argument_values(call))
    if not any(_holds_service(code, value) for value in handed):
        return []
    prefix = f"{built[2]}."
    return [_method_body(code, key) for key in sorted(code.methods) if key.startswith(prefix)]


def _is_static(function: Function) -> bool:
    return any(
        isinstance(decorator, ast.Name) and decorator.id == "staticmethod"
        for decorator in function.decorator_list
    )


# Calls that look at an object and run nothing of it.
LOOKS_ONLY = frozenset({"isinstance", "id", "type"})
# Builtins that run one method of what they are handed, by its name.
PROTOCOL_CALLS: Mapping[str, str] = MappingProxyType(
    {
        "len": "__len__",
        "str": "__str__",
        "repr": "__repr__",
        "iter": "__iter__",
        "next": "__next__",
        "bool": "__bool__",
        "hash": "__hash__",
        "format": "__format__",
    }
)
# Calls and attributes that reach into an object by a name computed at run time.
DYNAMIC_ACCESS = frozenset({"getattr", "setattr", "delattr", "hasattr", "vars"})
DYNAMIC_ATTRIBUTES = frozenset({"__dict__"})


def _builtin(scope: Scope, call: ast.Call, names: Iterable[str]) -> str | None:
    """The builtin a call runs, when it is one of ``names`` and the module does not rebind it."""
    func = call.func
    if not isinstance(func, ast.Name) or func.id not in names or func.id in scope.names:
        return None
    return func.id


def _protocol_methods(code: Code, scope: Scope, call: ast.Call) -> list[str] | None:
    """For ``len(x)`` and its kind: the method of each class ``x`` may be an object of that the
    builtin runs; None for any other call."""
    builtin = _builtin(scope, call, PROTOCOL_CALLS)
    if builtin is None:
        return None
    method = PROTOCOL_CALLS[builtin]
    classes = {owner for value in call.args for owner in _evaluate(code, scope, value).classes}
    return sorted({f"{owner}.{method}" for owner in classes} & code.methods.keys())


def _service_parts(code: Code, scope: Scope, body: Body, value: ast.expr) -> list[ast.expr]:
    """The parts of an argument that are a service object or a method bound to one: the
    argument itself, or what a container written in place (``[self]``, ``*parts``,
    ``**options``) holds."""
    if isinstance(value, ast.Starred):
        return _service_parts(code, scope, body, value.value)
    if isinstance(value, ast.List | ast.Tuple | ast.Set):
        return [part for item in value.elts for part in _service_parts(code, scope, body, item)]
    if isinstance(value, ast.Dict):
        items = [*(key for key in value.keys if key is not None), *value.values]
        return [part for item in items for part in _service_parts(code, scope, body, item)]
    if _is_host(code, scope, body, value):
        return [value]
    return [value] if _is_service_object(code, _evaluate(code, scope, value)) else []


def _is_host(code: Code, scope: Scope, body: Body, value: ast.expr) -> bool:
    """The body's own service object: its host, or a local name given it."""
    return (
        body.owner in code.bearers
        and isinstance(value, ast.Name)
        and (value.id == body.host or body.owner in _evaluate(code, scope, value).classes)
    )


def _handed_services(code: Code, scope: Scope, body: Body, call: ast.Call) -> list[ast.expr]:
    """Every part of the call's arguments that is a service object, a method bound to one, or
    something a service went into, the parts of an unpacked or written-in-place container
    included; a call that only looks at an object hands nothing."""
    if _builtin(scope, call, LOOKS_ONLY | DYNAMIC_ACCESS) is not None:
        return []  # a computed reach is named on its own (`_reaches_dynamically`)
    values = [*call.args, *(keyword.value for keyword in call.keywords)]
    return [part for value in values for part in _service_parts(code, scope, body, value)]


def _reaches_dynamically(code: Code, scope: Scope, node: ast.expr) -> bool:
    """``getattr(<service>, name)`` and its kind, on the service or on its class
    (``type(<service>)``, ``<service>.__class__``), or ``<service>.__dict__``: a reach into a
    service, or a method bound to one, by a name the guard cannot read."""
    target: ast.expr | None = None
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in DYNAMIC_ACCESS
        and node.args
    ):
        target = node.args[0]
    elif isinstance(node, ast.Attribute) and node.attr in DYNAMIC_ATTRIBUTES:
        target = node.value
    if target is None:
        return False
    target = _class_of_expression(target) or target
    return _holds_service(code, _evaluate(code, scope, target))


def _calls_a_base(call: ast.Call) -> bool:
    """``super().<method>(...)``: the body of a base class that the class replaced, which the
    guard holds under no name. ``super().__init__(...)`` is not one: what every ``__init__`` up
    the line stores is read when the class is (``build_code``)."""
    func = call.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr != "__init__"
        and isinstance(func.value, ast.Call)
        and isinstance(func.value.func, ast.Name)
        and func.value.func.id == "super"
    )


def walk_through(code: Code, methods: Iterable[str], bodies: Iterable[Body] = ()) -> Walked:
    """``methods`` and everything they reach through the service object, all the way down, each
    body read once per name that stands for a service in it:

    - a method of the object's class or of a service it holds that the body names,
      ``self.<method>``, ``self.<attribute>.<method>`` and deeper, through a local name or a
      property, called or only named (a bound method passed on as a value is run by whoever
      takes it), inherited methods included, and a method a member holds as a value
      (``bind(...)``, ``standing=self.auth.still_stands``);
    - a function or method the body hands the object, or a service it holds, to (``handed_to``),
      which reaches the same way through the parameter that received it and may hand it on;
    - every method of a class the body builds with a service (``_carried``), and the method a
      builtin such as ``len`` runs of what it is handed.

    A hand-over counts as followed only when the guard reads every thing the callee may be
    (``_wholly_read``). Where it does not, the body's own service object handed over (or
    unpacked into the call), and a call to a replaced base method (``super().<method>``), are
    named in ``unread``; any other service, method bound to one or thing a service went into is
    named in ``handed_off`` by place, callee and argument, and so is a call of something a
    service object went into (``Held.lost``); a reach into a service by a computed name
    (``getattr``) is named in ``dynamic``. The guard never passes in silence on any of them."""
    pending = [_entry_body(code, key) for key in methods]
    pending += bodies
    seen: set[Body] = set()
    unread: set[str] = set()
    handed_off: set[str] = set()
    decorated: set[str] = set()
    dynamic: set[str] = set()
    while pending:
        body = pending.pop()
        function = _function_of(code, body)
        if body in seen or function is None:
            continue
        seen.add(body)
        scope = _scope(code, body, function)
        unknown = _unmodelled_decorators(function)
        if unknown:
            decorated.add(f"{body.name} (@{', @'.join(unknown)})")
        for node in ast.walk(function):
            if isinstance(node, ast.Attribute | ast.Name) and isinstance(node.ctx, ast.Load):
                found = _evaluate(code, scope, node).methods
                pending += [_method_body(code, key) for key in sorted(found)]
            if isinstance(node, ast.expr) and _reaches_dynamically(code, scope, node):
                dynamic.add(f"{body.name}:{node.lineno}")
            if isinstance(node, ast.Call):
                _walk_call(code, scope, body, node, pending, unread, handed_off)
            if isinstance(node, ast.With | ast.AsyncWith):
                pending += _entered(code, scope, node)
    return Walked(
        frozenset(body.name for body in seen if body.is_method),
        tuple(sorted({body for body in seen if not body.is_method}, key=_body_order)),
        tuple(sorted(unread)),
        tuple(sorted(dynamic)),
        tuple(sorted(handed_off)),
        tuple(sorted(decorated)),
    )


def _walk_call(
    code: Code,
    scope: Scope,
    body: Body,
    call: ast.Call,
    pending: list[Body],
    unread: set[str],
    handed_off: set[str],
) -> None:
    """One call in a body the walk reads: what it hands on, and where the walk cannot follow."""
    protocol = _protocol_methods(code, scope, call)
    if protocol is not None:
        pending += [_method_body(code, key) for key in protocol]
        return
    handed = handed_to(code, scope, call)
    pending += [new for _, new in handed]
    carried = _carried(code, scope, call)
    pending += carried
    followed: list[ast.expr] = []
    built = _class_called(code, scope, call.func)
    initless = built is not None and f"{built[2]}.__init__" not in code.methods
    if built is not None and built[2] in code.classes and initless:
        # A class without an `__init__` the guard reads (a dataclass) holds what it is built
        # with in its fields (`bind_members`), whose methods read them.
        followed = _argument_values(call)
    elif _wholly_read(code, scope, call):
        # What a callee the guard reads (a class's `__init__` included) takes as a parameter is
        # read there, with that parameter standing for it; what lands in its `*args` or
        # `**kwargs` is not, nor a thing a service went into, which the body cannot name.
        followed = [
            value
            for _, function, offset in _callees(code, scope, call)
            for value, _ in _bindings(call, function, offset)
            if not _evaluate(code, scope, value).lost
        ]
    callee = ast.unparse(call.func)
    if _calls_a_base(call):
        unread.add(f"{body.name}:{call.lineno}")
    computed = isinstance(call.func, ast.Call) and _builtin(scope, call.func, DYNAMIC_ACCESS)
    if _evaluate(code, scope, call.func).lost and not computed:
        # A call of something a service object went into (an item of a list of services); the
        # call of a computed reach is named as that reach.
        handed_off.add(f"{body.name}: {callee}(...)")
    for part in _handed_services(code, scope, body, call):
        if any(part is value for value in followed):
            continue
        if _is_host(code, scope, body, part):
            unread.add(f"{body.name}:{call.lineno}")
        else:
            handed_off.add(f"{body.name}: {callee}({ast.unparse(part)})")


CONTEXT_METHODS = ("__enter__", "__exit__", "__aenter__", "__aexit__")


def _entered(code: Code, scope: Scope, node: ast.With | ast.AsyncWith) -> list[Body]:
    """The methods a ``with`` statement runs of each object it enters."""
    owners = {
        owner for item in node.items for owner in _evaluate(code, scope, item.context_expr).classes
    }
    keys = {f"{owner}.{name}" for owner in owners for name in CONTEXT_METHODS}
    return [_method_body(code, key) for key in sorted(keys & code.methods.keys())]


def _entry_body(code: Code, key: str) -> Body:
    """The body a walk starts from: "Class.method", or "module:function" for a function."""
    if ":" in key:
        module, name = key.split(":", 1)
        return Body("", "", module, name, False)
    return _method_body(code, key)


# Decorators the guard models: the body runs as the method it reads (a static or class method,
# a property's getter).
MODELLED_DECORATORS = frozenset({"staticmethod", "classmethod", "property", "cached_property"})


def _decorator_name(decorator: ast.expr) -> str:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Attribute):
        return target.attr
    return target.id if isinstance(target, ast.Name) else ast.unparse(target)


def _unmodelled_decorators(function: Function) -> list[str]:
    """The decorators of a function the guard neither models nor lists as keeping its body
    (``KEPT_DECORATORS``): the decorator may put something else in its place."""
    names = [_decorator_name(decorator) for decorator in function.decorator_list]
    return [
        name for name in names if name not in MODELLED_DECORATORS and name not in KEPT_DECORATORS
    ]


def _body_order(body: Body) -> tuple[str, str, str, str]:
    return (body.module, body.name, body.owner, body.host)


def reached_through(code: Code, methods: Iterable[str]) -> frozenset[str]:
    """Every service method ``walk_through`` reads from ``methods``."""
    return walk_through(code, methods).methods


def _service_call(call: ast.Call, services: frozenset[str]) -> tuple[str, str] | None:
    """`services.<attribute>.<method>(...)` as (attribute, method)."""
    func = call.func
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Attribute)
        and isinstance(func.value.value, ast.Name)
        and func.value.value.id in services
    ):
        return func.value.attr, func.attr
    return None


def _aliases(function: Function, given: frozenset[str]) -> frozenset[str]:
    """``given`` and every local name a body gives one of them (``svc = services``)."""
    found = set(given)
    changed = bool(found)
    while changed:
        changed = False
        for name, value in _assignments(function):
            if isinstance(value, ast.Name) and value.id in found and name not in found:
                found.add(name)
                changed = True
    return frozenset(found)


def _receivers(
    call: ast.Call, function: Function, names: frozenset[str], offset: int
) -> frozenset[str]:
    """The parameters of ``function`` that ``call`` passes one of the local ``names`` to."""
    return frozenset(
        parameter
        for value, parameter in _bindings(call, function, offset)
        if isinstance(value, ast.Name) and value.id in names
    )


def _taken_as_values(
    code: Code, function: Function, name: str, services: frozenset[str]
) -> list[str]:
    """A handler or helper reaches a service only by calling a method on it,
    ``services.<attribute>.<method>(...)``. A service taken any other way (kept under a name,
    handed to a function, reached into, a method taken without calling it) is a problem: the
    guard would not see what is called on it. So is a reach into ``services`` by a name computed
    at run time (``getattr(services, name)``, ``services.__dict__``)."""
    if not services:
        return []
    called = {
        id(call.func.value)
        for call in _calls(function)
        if isinstance(call.func, ast.Attribute) and _service_call(call, services) is not None
    }
    problems = [
        f"{name}:{node.lineno} takes services.{node.attr} other than to call a method on it, "
        "which the guard cannot follow"
        for node in ast.walk(function)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in services
        and node.attr in code.services
        and id(node) not in called
    ]
    return problems + [
        f"{name}:{node.lineno} reaches into services by a name it computes, which the guard "
        "cannot follow"
        for node in ast.walk(function)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in DYNAMIC_ACCESS
            and any(isinstance(value, ast.Name) and value.id in services for value in node.args)
        )
        or (
            isinstance(node, ast.Attribute)
            and node.attr in DYNAMIC_ATTRIBUTES
            and isinstance(node.value, ast.Name)
            and node.value.id in services
        )
    ]


def _services_elsewhere(
    code: Code, module: str, function: Function, name: str, services: frozenset[str]
) -> list[str]:
    """``services`` itself is only ever reached into (``services.<attribute>``), given another
    local name, or handed to a function of a service module the guard reads; handed to any other
    call, or used any other way (returned, kept in a container), the guard cannot see what is
    done with it."""
    if not services:
        return []
    parents = {
        id(child): parent for parent in ast.walk(function) for child in ast.iter_child_nodes(parent)
    }
    problems: list[str] = []
    for node in ast.walk(function):
        if not (
            isinstance(node, ast.Name) and node.id in services and isinstance(node.ctx, ast.Load)
        ):
            continue
        parent = parents.get(id(node))
        if isinstance(parent, ast.Attribute) or (
            isinstance(parent, ast.Assign | ast.AnnAssign | ast.NamedExpr)
            and parent.value is node
        ):
            continue
        if isinstance(parent, ast.keyword):
            parent = parents.get(id(parent))
        if isinstance(parent, ast.Call) and parent.func is not node:
            if _function_named(code.library, module, parent.func) is not None or (
                isinstance(parent.func, ast.Name)
                and parent.func.id in LOOKS_ONLY | DYNAMIC_ACCESS
            ):
                continue
            problems.append(
                f"{name}:{node.lineno} hands services to a call the guard cannot read"
            )
            continue
        problems.append(
            f"{name}:{node.lineno} takes services other than to reach into it or hand it to a "
            "function the guard reads, which the guard cannot follow"
        )
    return problems


def _handler(code: Code, handler: str) -> tuple[str, Function]:
    """The handler as the catalogue's entry module names it, with the module that defines it."""
    for module in code.catalogue:
        found = code.library.function(module, handler)
        if found is not None:
            return found
    raise KeyError(handler)


def reach(code: Code, handler: str) -> Reach:
    """Follow the handler into the functions it hands ``services`` or the actor to (a
    catalogue-module helper, a function of a service module, each the one its own module names
    or imports) and into the service methods it calls: one level for its scopes (rule 3, only
    through the catalogue's modules), and all the way down through ``self`` for the methods it
    reaches (rule 4, ``walk_through``)."""
    opening: set[str] = set()
    checked: set[str] = set()
    methods: set[str] = set()
    problems: list[str] = []
    home, start = _handler(code, handler)
    parameters = _parameters(start)
    first = frozenset(parameters[:1])
    pending: list[tuple[str, str, frozenset[str], str | None]] = [
        (home, start.name, first, parameters[1] if len(parameters) > 1 else None)
    ]
    seen: set[tuple[str, str, frozenset[str], str | None]] = set()
    bodies: list[Body] = []  # the handler and its helpers, read as a walk reads a body
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        module, name, given, actor = current
        names = code.library.names(module)
        function = None if names is None else names.functions.get(name)
        if function is None:
            continue
        services = _aliases(function, given)
        bodies += [Body(ROOT_CLASS, name_, module, name, False) for name_ in sorted(given)]
        unknown = _unmodelled_decorators(function)
        if unknown:
            problems.append(
                f"{name} is decorated with {', '.join(unknown)}, which the guard cannot read"
            )
        if actor is not None and module in code.catalogue:
            opening |= _opening_scopes(function, actor)
            found, unreadable = _required(function, actor, name)
            checked |= found
            problems += unreadable
        problems += _taken_as_values(code, function, name, services)
        problems += _services_elsewhere(code, module, function, name, services)
        for call in _calls(function):
            target = _service_call(call, services)
            if target is not None:
                attribute, method_name = target
                key = f"{code.services.get(attribute)}.{method_name}"
                method = code.methods.get(key)
                if method is None:
                    problems.append(
                        f"{name}:{call.lineno} calls services.{attribute}.{method_name}, which is "
                        "not a service method the guard can read"
                    )
                    continue
                methods.add(key)
                bound = _receiver(call, method, actor, 1)
                if bound is not None and module in code.catalogue:
                    opening |= _opening_scopes(method, bound)
                    found, unreadable = _required(method, bound, key)
                    checked |= found
                    problems += unreadable
                continue
            entry = _function_named(code.library, module, call.func)
            if entry is not None:
                helper = entry[1]
                handed_actor = None if actor is None else _receiver(call, helper, actor, 0)
                pending.append(
                    (entry[0], helper.name, _receivers(call, helper, services, 0), handed_actor)
                )
    walked = walk_through(code, methods, bodies)
    return Reach(
        frozenset(opening),
        frozenset(checked),
        walked.methods,
        tuple(problems),
        walked.beside,
        walked.unread,
        walked.dynamic,
        walked.handed_off,
        walked.decorated,
    )


# --- the rules -----------------------------------------------------------------------------------


def _readable(entry: Entry, code: Code) -> bool:
    function = code.functions.get(entry.handler)
    return function is not None and len(_parameters(function)) == 3


def handler_problems(catalogue: Sequence[Entry], code: Code) -> list[str]:
    problems: list[str] = []
    for entry in catalogue:
        if entry.handler not in code.functions:
            problems.append(f"{entry.name} has no handler in the catalogue module")
        elif not _readable(entry, code):
            problems.append(f"{entry.name}: {entry.handler} does not take (services, actor, args)")
    return problems


def _listing_problems(where: str, listed: Sequence[str], catalogue: Sequence[Entry]) -> list[str]:
    known = [entry.name for entry in catalogue]
    problems = [f"{name} is missing from {where}" for name in known if name not in listed]
    problems += [
        f"{where} lists {name}, which the catalogue lacks"
        for name in dict.fromkeys(listed)
        if name not in known
    ]
    problems += [
        f"{where} lists {name} twice"
        for name in dict.fromkeys(listed)
        if listed.count(name) > 1
    ]
    if not problems and list(listed) != known:
        problems.append(f"{where} lists the tools in another order than the catalogue")
    return problems


HEADING = re.compile(r"^### (\S+) \(requires (.*)\)$", re.MULTILINE)
TOOLS_DOCUMENT = "/llms/tools.md"


def documentation_problems(
    catalogue: Sequence[Entry], bootstrap: str, listed: Sequence[Mapping[str, object]]
) -> list[str]:
    """`/llms/tools.md` and `tools/list` (for an actor holding every scope) against the
    catalogue."""
    headings = list(HEADING.finditer(bootstrap))
    sections: dict[str, tuple[str, str]] = {}
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(bootstrap)
        body = bootstrap[heading.end() : end].split("\n## ", 1)[0]
        sections.setdefault(heading.group(1), (heading.group(2), body))
    offered = [str(item.get("name")) for item in listed]
    names = [heading.group(1) for heading in headings]
    problems = _listing_problems(TOOLS_DOCUMENT, names, catalogue)
    problems += _listing_problems("tools/list", offered, catalogue)
    for entry in catalogue:
        required = ", ".join(f"`{scope}`" for scope in entry.scopes)
        if entry.name in sections:
            scopes, body = sections[entry.name]
            if scopes != required:
                problems.append(
                    f"{TOOLS_DOCUMENT} says {entry.name} requires {scopes}, "
                    f"the catalogue {required}"
                )
            if entry.description not in body:
                problems.append(f"{TOOLS_DOCUMENT} does not carry the description of {entry.name}")
        if entry.name in offered:
            item = listed[offered.index(entry.name)]
            if (
                item.get("description") != entry.description
                or item.get("inputSchema") != entry.input_schema
            ):
                problems.append(
                    f"tools/list carries another description or schema for {entry.name}"
                )
    return problems


def scope_problems(catalogue: Sequence[Entry], code: Code) -> list[str]:
    problems: list[str] = []
    for entry in catalogue:
        if not _readable(entry, code):
            continue
        found = reach(code, entry.handler)
        problems += [f"{entry.name}: {problem}" for problem in found.problems]
        problems += [
            f"{entry.name} is wider than its handler: it declares `{scope}`, which no opening "
            f"actor.require of {entry.handler} or of a function it passes the actor to checks"
            for scope in entry.scopes
            if scope not in found.opening
        ]
        problems += [
            f"{entry.name}: {entry.handler} checks `{scope}`, which the tool does not declare, so "
            "tools/list offers it to a token that is then refused"
            for scope in sorted(found.checked - set(entry.scopes))
        ]
    return problems


def refuses_a_token(code: Code, method: str) -> bool:
    """The method, or a method of its class it calls on `self`, refuses a non-person."""
    owner = method.split(".", 1)[0]
    pending = [method]
    seen: set[str] = set()
    while pending:
        key = pending.pop()
        function = code.methods.get(key)
        if key in seen or function is None:
            continue
        seen.add(key)
        for call in _calls(function):
            if isinstance(call.func, ast.Attribute) and call.func.attr == "require_human":
                return True
            if any(
                keyword.arg == "code"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value == HUMAN_CODE
                for keyword in call.keywords
            ):
                return True
            if (
                isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "self"
            ):
                pending.append(f"{owner}.{call.func.attr}")
    return False


def _opens_with_require_human(function: Function) -> bool:
    return any(check == "require_human" for _, check, _ in opening_checks(function))


def _opens_with_editor_check(function: Function) -> bool:
    return any(check == EDITOR_CHECK for _, check, _ in opening_checks(function))


def _opens_with_fasttrack_check(function: Function) -> bool:
    return any(check in {EDITOR_CHECK, FASTTRACK_CHECK} for _, check, _ in opening_checks(function))


def _passes_workflow_mode(call: ast.Call) -> bool:
    return any(
        keyword.arg == "workflow_mode"
        and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is None)
        for keyword in call.keywords
    )


def _is_board_gate(call: ast.Call) -> bool:
    """``require_decision_board``, or ``require_person_or_fasttrack_decision`` given the board's
    ``workflow_mode``: without it that check does not look at the board (``core/context.py``)."""
    if not isinstance(call.func, ast.Attribute):
        return False
    if call.func.attr == BOARD_GATE_CHECK:
        return True
    return call.func.attr == FASTTRACK_CHECK and _passes_workflow_mode(call)


def _opening_call(statements: Sequence[ast.stmt], check: str) -> ast.Call | None:
    """The call ``<name>.<check>(...)`` when it is the first of ``statements``."""
    first = statements[0] if statements else None
    call = first.value if isinstance(first, ast.Expr) else None
    if (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.attr == check
    ):
        return call
    return None


def opens_with_fasttrack_branch(function: Function) -> bool:
    """The body opens with one ``if``: its branch opens with
    ``require_person_or_fasttrack_decision`` given the board's ``workflow_mode`` and its ``else``
    with ``require_human``. Whatever the condition says, a context that came through a key passes
    only as a Fasttrack key on a Fasttrack board; ``require_human`` refuses every other one."""
    body = _body(function)
    first = body[0] if body else None
    if not isinstance(first, ast.If):
        return False
    fasttrack = _opening_call(first.body, FASTTRACK_CHECK)
    return (
        fasttrack is not None
        and _passes_workflow_mode(fasttrack)
        and _opening_call(first.orelse, "require_human") is not None
    )


def _enforces_fasttrack_board_gate(code: Code, method: str) -> bool:
    """The method, or a helper of its class it calls on ``self``, calls
    ``require_decision_board`` or ``require_person_or_fasttrack_decision`` with the board's
    ``workflow_mode`` (``_is_board_gate``)."""
    owner = method.split(".", 1)[0]
    pending = [method]
    seen: set[str] = set()
    while pending:
        key = pending.pop()
        function = code.methods.get(key)
        if key in seen or function is None:
            continue
        seen.add(key)
        for call in _calls(function):
            if _is_board_gate(call):
                return True
            if (
                isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "self"
            ):
                pending.append(f"{owner}.{call.func.attr}")
    return False


def human_problems(
    catalogue: Sequence[Entry],
    code: Code,
    decisions: Sequence[HumanDecision] = HUMAN_DECISIONS,
    gated: Mapping[str, str] = GATED,
    editor: Mapping[str, frozenset[str]] = EDITOR_DECISIONS,
    fasttrack: Mapping[str, frozenset[str]] = FASTTRACK_DECISIONS,
    by_design: Mapping[str, Mapping[str, str]] = REACHED_BY_DESIGN,
    handed: Mapping[str, str] | None = None,
) -> list[str]:
    """Rule 4. A method is matched by the method that defines it (``Code.defined``), so a class
    that inherits a decision, or names it on itself, takes the decision all the same."""
    listed_handed = HANDED_OFF if handed is None else handed

    def defining(method: str) -> str:
        return code.defined.get(method, method)

    reserved: dict[str, str] = {}
    for decision in decisions:
        for method in decision.methods:
            reserved.setdefault(defining(method), decision.action)
    gated_by = {defining(method): reason for method, reason in gated.items()}
    excepted = [
        method
        for mapping in (editor, fasttrack, by_design)
        for methods in mapping.values()
        for method in sorted(methods)
    ]
    listed = [method for decision in decisions for method in decision.methods]
    problems = [
        f"the rule-11a list names {method}, which the services no longer define"
        for method in dict.fromkeys([*listed, *gated, *excepted])
        if method not in code.methods
    ]
    for entry in catalogue:
        problems += [
            f"{entry.name}: the name says {stem!r}, which is {decision.action} (AGENTS.md rule 11a)"
            for decision in decisions
            for stem in decision.stems
            if stem in entry.name
        ]
        if not _readable(entry, code):
            continue
        allowed_editor = {defining(method) for method in editor.get(entry.name, ())}
        allowed_fasttrack = {defining(method) for method in fasttrack.get(entry.name, ())}
        designed = {defining(method) for method in by_design.get(entry.name, {})}
        found = reach(code, entry.handler)
        for method in sorted(found.methods):
            taken = defining(method)
            if taken in allowed_editor:
                if not _opens_with_editor_check(code.methods[method]):
                    problems.append(
                        f"{entry.name} reaches {method}, which no longer opens with "
                        f"{EDITOR_CHECK} (the exception for deciding in the editor)"
                    )
            elif taken in allowed_fasttrack:
                if not _opens_with_fasttrack_check(code.methods[method]):
                    problems.append(
                        f"{entry.name} reaches {method}, which no longer opens with "
                        f"{EDITOR_CHECK} or {FASTTRACK_CHECK} (the Fasttrack exception)"
                    )
                elif not _enforces_fasttrack_board_gate(code, method):
                    problems.append(
                        f"{entry.name} reaches {method}, which no longer enforces the Fasttrack "
                        "board gate"
                    )
            elif taken in designed:
                if not opens_with_fasttrack_branch(code.methods[method]):
                    problems.append(
                        f"{entry.name} reaches {method}, which no longer opens with its Fasttrack "
                        f"branch ({FASTTRACK_CHECK} with workflow_mode, else require_human)"
                    )
            elif taken in gated_by:
                if not refuses_a_token(code, method):
                    problems.append(
                        f"{entry.name} reaches {method}, which no longer refuses a token for "
                        f"{gated_by[taken]} (AGENTS.md rule 11a)"
                    )
            elif taken in reserved:
                problems.append(
                    f"{entry.name} reaches {method}: {reserved[taken]} is a person's decision "
                    "(AGENTS.md rule 11a)"
                )
            elif _opens_with_require_human(code.methods[method]):
                problems.append(f"{entry.name} reaches {method}, which opens with require_human")
        beside = dict.fromkeys((body.module, body.name) for body in found.beside)
        for module, function_name in beside:
            function = code.library.function(module, function_name)
            if function is not None and _opens_with_require_human(function[1]):
                problems.append(
                    f"{entry.name} reaches {module}.{function_name}, which opens with "
                    "require_human"
                )
        problems += [
            f"{entry.name} reaches {where}, which hands the service to a call the guard cannot "
            "read"
            for where in found.unread
        ]
        problems += [
            f"{entry.name} reaches {where}, which hands a held service to a call the guard "
            "cannot read"
            for where in found.handed_off
            if where not in listed_handed
        ]
        problems += [
            f"{entry.name} reaches {where}, a decorator the guard does not model, which may put "
            "something else in place of the body it reads"
            for where in found.decorated
        ]
        problems += [
            f"{entry.name} reaches {where}, which reaches into a service by a name computed at "
            "run time, which the guard cannot follow"
            for where in found.dynamic
        ]
    return problems


def handed_off_problems(walked: Walked, listed: Mapping[str, str]) -> list[str]:
    """Every held service handed to a call the guard cannot read is listed with its reason; an
    entry the walk no longer finds fails."""
    found = set(walked.handed_off)
    problems = [
        f"{where} hands a held service to a call the guard cannot read: make it readable, or "
        "list it in HANDED_OFF with its reason"
        for where in sorted(found - listed.keys())
    ]
    problems += [
        f"HANDED_OFF lists {where}, which the walk no longer finds"
        for where in sorted(listed.keys() - found)
    ]
    return problems


def listed_problems(
    code: Code,
    runs: Mapping[str, Sequence[str]],
    listed: Iterable[str],
    decisions: Sequence[HumanDecision] = HUMAN_DECISIONS,
) -> list[str]:
    """Every listed entry says what it runs, and what it runs, walked like a tool's reach,
    reaches no rule-11a decision, no method that opens with ``require_human`` and nothing the
    walk cannot follow."""
    names = list(listed)
    problems = [
        f"{name} is listed without what it runs in LISTED_RUNS"
        for name in names
        if name not in runs
    ]
    problems += [
        f"LISTED_RUNS names {name}, which no list holds" for name in runs if name not in names
    ]
    reserved = {
        code.defined.get(method, method): decision.action
        for decision in decisions
        for method in decision.methods
    }
    for name in names:
        for start in runs.get(name, ()):
            if ":" not in start and start not in code.methods:
                problems.append(f"{name} runs {start}, which the services no longer define")
                continue
            walked = walk_through(code, [start])
            for method in sorted(walked.methods):
                taken = code.defined.get(method, method)
                if taken in reserved:
                    problems.append(
                        f"{name} runs {start}, which reaches {method}: {reserved[taken]}"
                    )
                elif _opens_with_require_human(code.methods[method]):
                    problems.append(f"{name} runs {start}, which reaches {method} (require_human)")
            problems += [
                f"{name} runs {start}, which reaches {where} the walk cannot follow"
                for where in (
                    *walked.unread, *walked.handed_off, *walked.dynamic, *walked.decorated
                )
            ]
    return problems


def unnamed_problems(code: Code, listed: Mapping[str, str]) -> list[str]:
    """Every attribute that may hold a service the guard cannot name, and every service the
    composition root hands to something the guard does not read, is listed with its reason; an
    entry the guard names now, or that is gone, fails."""
    problems = [
        f"{name} may hold a service the guard cannot name: make it nameable, or list it in "
        "UNNAMED with its reason"
        for name in sorted(code.unnamed - listed.keys())
    ]
    problems += [
        f"UNNAMED lists {name}, which the guard names now or which is gone"
        for name in sorted(listed.keys() - code.unnamed)
    ]
    return problems


RULE_11A = re.compile(r"\*\*Planning decisions are human decisions\.\*\* (.+?) reject agent tokens")


def rule_11a_decisions(agents_md: str) -> list[str]:
    """The decisions rule 11a lists, in its own words."""
    match = RULE_11A.search(" ".join(agents_md.split()))
    if match is None:
        return []
    return [part.strip() for part in re.split(r",\s*(?:and\s+)?", match.group(1))]


def _dotted(node: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


# How a test refers to the catalogue module: by its dotted path or by the name it imports it as.
MODULE_REFERENCES = frozenset({CATALOGUE_MODULE, CATALOGUE_MODULE.rsplit(".", 1)[-1]})


def names_in_tests(sources: Mapping[str, str]) -> tuple[frozenset[str], frozenset[str]]:
    """Every string literal in the sources, and every name imported from or read off the module."""
    strings: set[str] = set()
    handlers: set[str] = set()
    for filename, source in sources.items():
        for node in ast.walk(ast.parse(source, filename)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                strings.add(node.value)
            elif isinstance(node, ast.ImportFrom) and node.module == CATALOGUE_MODULE:
                handlers.update(alias.name for alias in node.names)
            elif isinstance(node, ast.Attribute) and _dotted(node.value) in MODULE_REFERENCES:
                handlers.add(node.attr)
    return frozenset(strings), frozenset(handlers)


def coverage_problems(
    catalogue: Sequence[Entry], sources: Mapping[str, str], untested: Mapping[str, str]
) -> list[str]:
    strings, handlers = names_in_tests(sources)
    problems: list[str] = []
    for entry in catalogue:
        named = entry.name in strings or (entry.handler != "" and entry.handler in handlers)
        if named and entry.name in untested:
            problems.append(f"a unit test names {entry.name} now; remove it from UNTESTED_TOOLS")
        elif not named and entry.name not in untested:
            problems.append(f"no unit test names {entry.name} or its handler")
    known = {entry.name for entry in catalogue}
    problems += [
        f"UNTESTED_TOOLS lists {name}, which the catalogue lacks"
        for name in untested
        if name not in known
    ]
    return problems


# --- the catalogue -------------------------------------------------------------------------------


EVERY_SCOPE = ActorContext(
    actor_id="agent-1", actor_type="agent", actor_name="worker", scopes=frozenset(SCOPES)
)
CATALOGUE = entries(tool_catalog())


@pytest.fixture(scope="module")
def code() -> Code:
    return build_code(
        {path.stem: path.read_text(encoding="utf-8") for path in CATALOGUE_FILES},
        COMPOSITION_ROOT.read_text(encoding="utf-8"),
        read_service_module,
    )


def unit_test_sources() -> dict[str, str]:
    this = Path(__file__).resolve()
    return {
        path.relative_to(BACKEND_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(UNIT_ROOT.rglob("test_*.py"))
        if path.resolve() != this and "__pycache__" not in path.parts
    }


def test_every_tool_has_a_handler_the_guard_can_read(code: Code) -> None:
    assert handler_problems(CATALOGUE, code) == []


def test_every_tool_is_in_the_tools_document_and_tools_list(settings: Settings) -> None:
    problems = documentation_problems(CATALOGUE, tools_md(settings), tool_list(EVERY_SCOPE))
    assert problems == []


def test_tools_list_offers_nothing_without_a_scope() -> None:
    nobody = ActorContext(actor_id="agent-2", actor_type="agent", actor_name="idle")
    assert tool_list(nobody) == []


def test_no_tool_is_wider_than_its_handler(code: Code) -> None:
    assert scope_problems(CATALOGUE, code) == []


def test_no_tool_takes_a_human_decision(code: Code) -> None:
    assert human_problems(CATALOGUE, code) == []


def test_the_human_decisions_are_rule_11a() -> None:
    listed = rule_11a_decisions(AGENTS_MD.read_text(encoding="utf-8"))
    assert [text.casefold() for text in listed] == [
        decision.action.casefold() for decision in HUMAN_DECISIONS
    ]


def test_every_attribute_that_may_hold_a_service_is_named_or_listed(code: Code) -> None:
    assert unnamed_problems(code, UNNAMED) == []


def test_every_held_service_handed_to_a_call_the_guard_cannot_read_is_listed(code: Code) -> None:
    assert handed_off_problems(walk_through(code, code.methods), HANDED_OFF) == []


def test_what_the_listed_values_run_reaches_no_decision(code: Code) -> None:
    assert listed_problems(code, LISTED_RUNS, [*UNNAMED, *HANDED_OFF]) == []


def test_every_kept_decorator_is_on_a_function_the_guard_reads(code: Code) -> None:
    functions = [*code.methods.values()]
    for module in code.catalogue:
        names = code.library.names(module)
        functions += [] if names is None else list(names.functions.values())
    for module in _module_closure(code.library, [ROOT_MODULE]):
        names = code.library.names(module)
        functions += [] if names is None else list(names.functions.values())
    carried = {_decorator_name(item) for function in functions for item in function.decorator_list}
    assert sorted(set(KEPT_DECORATORS) - carried) == []


def test_whoami_names_the_rule_11a_decisions() -> None:
    assert tuple(
        decision.action for decision in HUMAN_DECISIONS
    ) == agent_tools_identity.HUMAN_DECISIONS


def test_every_tool_is_named_by_a_unit_test() -> None:
    assert coverage_problems(CATALOGUE, unit_test_sources(), UNTESTED_TOOLS) == []


# --- negative fixtures ---------------------------------------------------------------------------


FIXTURE_ROOT = """
from .cards import CardService
from .documents import LoopDocumentService
from .loops import LoopService
from .qa import LoopHistoryService, LoopQaService


class Services:
    def __init__(self, settings):
        self.settings = settings
        self.card = CardService(settings)
        self.loop_document: LoopDocumentService = LoopDocumentService(settings)
        self.loop = LoopService(settings)
        self.loop_qa = LoopQaService(settings)
        self.loop_history = LoopHistoryService(settings)
"""
FIXTURE_CARDS = """
class CardService:
    def get(self, board_id, card_id):
        return {}

    def update(self, actor, board_id, card_id, payload):
        actor.require("cards:write")
        self._complete(actor, payload)
        return {}

    def _complete(self, actor, payload):
        if payload.completed:
            actor.require_human("Confirming this Ticket")
"""
FIXTURE_DOCUMENTS = """
class LoopDocumentService:
    def review(self, actor, board_id, loop_id):
        actor.require_human("Approving an analysis")
        actor.require("loops:review")

    def save_info(self, actor, board_id, loop_id, content):
        actor.require("loops:write")
        if not actor.is_user:
            raise Forbidden("Info is a person's decision", code="human_action_required")

    def submit_candidate(self, actor, board_id, loop_id, payload):
        actor.require("loops:generate")
        if not actor.is_user:
            self._refuse_over_approval(loop_id)

    def _refuse_over_approval(self, loop_id):
        raise Forbidden("Approved by a person", code="human_action_required")
"""
FIXTURE_QA = """
class LoopQaService:
    def accept_implementation(self, actor, board_id, loop_id):
        actor.require_person_or_editor_decision("Accepting implementation as complete")
        actor.require("loops:review")

    def decide(self, actor, board_id, loop_id):
        actor.require_human("Accepting QA")
        actor.require("loops:review")


class LoopHistoryService:
    def finalize(self, repos, loop_id, actor):
        actor.require_human("Finalizing a Loop")
"""
FIXTURE_LOOPS = """
class LoopService:
    def cancel(self, actor, board_id, loop_id):
        actor.require_human("Cancelling a Loop")
        actor.require("loops:write")
"""
FIXTURE_HANDLERS = '''
def _read(services, actor, args):
    """Read a Ticket."""
    actor.require("cards:read")
    return services.card.get(args["board_id"], args["card_id"])


def _assign(services, actor, args):
    return services.card.update(actor, args["board_id"], args["card_id"], args)


def _store(services, who, args):
    who.require("loops:write")
    return services.loop_document.save_info(who, args["board_id"], args["loop_id"], args["text"])


def _write_info(services, actor, args):
    return _store(services, actor, args)


def _late(services, actor, args):
    card = services.card.get(args["board_id"], args["card_id"])
    actor.require("cards:read")
    return card


def _sometimes(services, actor, args):
    if args.get("strict"):
        actor.require("cards:read")
    return services.card.get(args["board_id"], args["card_id"])


def _overreach(services, actor, args):
    actor.require("cards:read")
    return services.card.update(actor, args["board_id"], args["card_id"], args)


def _computed(services, actor, args):
    actor.require(args["scope"])
    return services.card.get(args["board_id"], args["card_id"])


def _unwired(services, actor, args):
    actor.require("boards:read")
    return services.archive.list(args["board_id"])


def _approve(services, actor, args):
    actor.require("loops:write")
    return services.loop_document.review(actor, args["board_id"], args["loop_id"])


def _cancel(services, actor, args):
    actor.require("loops:write")
    return services.loop.cancel(actor, args["board_id"], args["loop_id"])


def _two(services, actor):
    actor.require("cards:read")


def _ask_person(services, actor, args):
    actor.require("loops:read")
    person = services.auth.editor_decision_actor(actor)
    return _take(services, person, args)


def _take(services, person, args):
    if args["decision"] == "analysis":
        return services.loop_document.review(person, args["board_id"], args["loop_id"])
    return services.loop_qa.accept_implementation(person, args["board_id"], args["loop_id"])


def _ask_too_much(services, actor, args):
    actor.require("loops:read")
    person = services.auth.editor_decision_actor(actor)
    services.loop.cancel(person, args["board_id"], args["loop_id"])
    services.loop_qa.decide(person, args["board_id"], args["loop_id"])
    return services.loop_history.finalize(None, args["loop_id"], person)


def _close_fast(services, actor, args):
    actor.require("loops:decide")
    person = services.auth.fasttrack_decision_actor(actor)
    return services.loop_qa.accept_implementation(person, args["board_id"], args["loop_id"])
'''
FIXTURE_DECISIONS = (
    HumanDecision("approving analysis or a RoadMap", ("approv",), ("LoopDocumentService.review",)),
    HumanDecision(
        "accepting implementation or QA",
        ("accept",),
        ("LoopQaService.accept_implementation", "LoopQaService.decide"),
    ),
    HumanDecision("finalizing a Loop", ("finaliz",), ("LoopHistoryService.finalize",)),
)
FIXTURE_EDITOR = {
    "ask_person": frozenset(
        {"LoopDocumentService.review", "LoopQaService.accept_implementation"}
    )
}
EDITOR_REVIEW = FIXTURE_DOCUMENTS.replace(
    'actor.require_human("Approving an analysis")',
    'actor.require_person_or_editor_decision("Approving an analysis")',
)


def _fixture_code(
    documents: str = FIXTURE_DOCUMENTS, qa: str = FIXTURE_QA, **beside: str
) -> Code:
    """The fixture services; ``beside`` adds modules of functions next to them, by name."""
    modules = {
        "cards": FIXTURE_CARDS,
        "documents": documents,
        "loops": FIXTURE_LOOPS,
        "qa": qa,
        **beside,
    }
    return build_code([FIXTURE_HANDLERS], FIXTURE_ROOT, modules.__getitem__)


def _entry(name: str, handler: str, *scopes: str) -> Entry:
    return Entry(name, scopes, f"{name} does one thing.", {"type": "object"}, handler)


def _human(*catalogue: Entry, code: Code | None = None) -> list[str]:
    return human_problems(
        catalogue, code or _fixture_code(), FIXTURE_DECISIONS, GATED, FIXTURE_EDITOR, {}, {}
    )


def test_the_composition_root_is_read_from_its_assignments() -> None:
    code = _fixture_code()
    assert dict(code.services) == {
        "card": "CardService",
        "loop_document": "LoopDocumentService",
        "loop": "LoopService",
        "loop_qa": "LoopQaService",
        "loop_history": "LoopHistoryService",
    }
    assert "CardService._complete" in code.methods


def test_an_entry_without_a_readable_handler_fails() -> None:
    catalogue = [
        _entry("read_card", "", "cards:read"),
        _entry("read_gone", "_gone", "cards:read"),
        _entry("read_two", "_two", "cards:read"),
    ]
    assert handler_problems(catalogue, _fixture_code()) == [
        "read_card has no handler in the catalogue module",
        "read_gone has no handler in the catalogue module",
        "read_two: _two does not take (services, actor, args)",
    ]
    assert handler_problems([_entry("read_card", "_read", "cards:read")], _fixture_code()) == []


def test_a_handler_outside_the_catalogue_module_has_no_name() -> None:
    elsewhere = AgentTool(
        name="read_card",
        description="Reads a card.",
        scopes=("cards:read",),
        input_schema={
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        handler=lambda _services, _actor, _args: {},
    )
    assert handler_name(elsewhere) == ""
    assert all(entry.handler for entry in CATALOGUE)


def test_a_tool_missing_from_the_tools_document_or_tools_list_fails(settings: Settings) -> None:
    bootstrap = tools_md(settings)
    listed = tool_list(EVERY_SCOPE)
    extra = _entry("archive_board", "_read", "boards:write")
    assert documentation_problems([*CATALOGUE, extra], bootstrap, listed) == [
        f"archive_board is missing from {TOOLS_DOCUMENT}",
        "archive_board is missing from tools/list",
    ]
    last = CATALOGUE[-1].name
    cut = bootstrap.split(f"### {last} (", 1)[0]
    assert documentation_problems(CATALOGUE, cut, listed[:-1]) == [
        f"{last} is missing from {TOOLS_DOCUMENT}",
        f"{last} is missing from tools/list",
    ]


def test_a_tool_documented_wrongly_fails(settings: Settings) -> None:
    bootstrap = tools_md(settings)
    listed = tool_list(EVERY_SCOPE)
    first = CATALOGUE[0]
    required = ", ".join(f"`{scope}`" for scope in first.scopes)
    narrowed = bootstrap.replace(
        f"### {first.name} (requires {required})", f"### {first.name} (requires `cards:read`)"
    )
    changed = [{**listed[0], "description": "Something else."}, *listed[1:]]
    assert documentation_problems(CATALOGUE, narrowed, changed) == [
        f"{TOOLS_DOCUMENT} says {first.name} requires `cards:read`, the catalogue {required}",
        f"tools/list carries another description or schema for {first.name}",
    ]
    added = bootstrap + "### delete_board (requires `boards:admin`)\n\nDelete a board.\n"
    assert documentation_problems(CATALOGUE, added, listed) == [
        f"{TOOLS_DOCUMENT} lists delete_board, which the catalogue lacks"
    ]
    swapped = [CATALOGUE[1], CATALOGUE[0], *CATALOGUE[2:]]
    assert documentation_problems(swapped, bootstrap, listed) == [
        f"{TOOLS_DOCUMENT} lists the tools in another order than the catalogue",
        "tools/list lists the tools in another order than the catalogue",
    ]


def test_scopes_are_covered_by_the_handler_its_helpers_or_its_services() -> None:
    catalogue = [
        _entry("read_card", "_read", "cards:read"),
        _entry("assign_card", "_assign", "cards:write"),
        _entry("write_info", "_write_info", "loops:write"),
    ]
    assert scope_problems(catalogue, _fixture_code()) == []


def test_a_tool_wider_than_its_handler_fails() -> None:
    catalogue = [
        _entry("read_card", "_read", "cards:read", "cards:write"),
        _entry("late_card", "_late", "cards:read"),
        _entry("maybe_card", "_sometimes", "cards:read"),
    ]
    problems = scope_problems(catalogue, _fixture_code())
    assert [problem.split(":", 1)[0] for problem in problems] == [
        "read_card is wider than its handler",
        "late_card is wider than its handler",
        "maybe_card is wider than its handler",
    ]
    assert "it declares `cards:write`" in problems[0]
    assert "it declares `cards:read`" in problems[1]


def test_a_handler_needing_an_undeclared_scope_fails() -> None:
    problems = scope_problems([_entry("touch_card", "_overreach", "cards:read")], _fixture_code())
    assert problems == [
        "touch_card: _overreach checks `cards:write`, which the tool does not declare, so "
        "tools/list offers it to a token that is then refused"
    ]


def test_a_check_or_a_call_the_guard_cannot_read_fails() -> None:
    catalogue = [
        _entry("read_any", "_computed", "cards:read"),
        _entry("read_archive", "_unwired", "boards:read"),
    ]
    problems = scope_problems(catalogue, _fixture_code())
    assert len(problems) == 3
    assert problems[0].startswith("read_any: _computed:")
    assert problems[0].endswith("checks a scope the guard cannot read")
    assert problems[1].startswith("read_any is wider than its handler")
    assert problems[2].startswith("read_archive: _unwired:")
    assert problems[2].endswith(
        "calls services.archive.list, which is not a service method the guard can read"
    )


def test_a_human_decision_by_name_fails() -> None:
    assert _human(_entry("approve_analysis", "_read", "cards:read")) == [
        "approve_analysis: the name says 'approv', which is approving analysis or a RoadMap "
        "(AGENTS.md rule 11a)"
    ]


def test_a_handler_reaching_a_human_decision_fails() -> None:
    assert _human(
        _entry("plan_loop", "_approve", "loops:write"),
        _entry("stop_loop", "_cancel", "loops:write"),
    ) == [
        "plan_loop reaches LoopDocumentService.review: approving analysis or a RoadMap is a "
        "person's decision (AGENTS.md rule 11a)",
        "stop_loop reaches LoopService.cancel, which opens with require_human",
    ]


def test_a_gated_method_is_allowed_only_while_it_refuses_a_token() -> None:
    catalogue = (
        _entry("write_info", "_write_info", "loops:write"),
        _entry("assign_card", "_assign", "cards:write"),
    )
    assert _human(*catalogue) == []
    refusal = 'raise Forbidden("Info is a person\'s decision", code="human_action_required")'
    assert refusal in FIXTURE_DOCUMENTS
    ungated = _fixture_code(documents=FIXTURE_DOCUMENTS.replace(refusal, "return None"))
    assert _human(*catalogue, code=ungated) == [
        "write_info reaches LoopDocumentService.save_info, which no longer refuses a token for "
        "editing Info (AGENTS.md rule 11a)"
    ]


def test_a_stale_rule_11a_list_fails() -> None:
    renamed = (HumanDecision("resetting a scope", ("reset",), ("LoopDocumentService.clear",)),)
    editor = {"ask_person": frozenset({"LoopQaService.close"})}
    assert human_problems(
        [], _fixture_code(), renamed, {"CardService.finish": "x"}, editor, {}, {}
    ) == [
        "the rule-11a list names LoopDocumentService.clear, which the services no longer define",
        "the rule-11a list names CardService.finish, which the services no longer define",
        "the rule-11a list names LoopQaService.close, which the services no longer define",
    ]


def test_rule_11a_is_read_from_the_rule_itself() -> None:
    text = (
        "11a. **Planning decisions are human decisions.** Approving a plan,\n"
        "    resetting a scope, and deleting a board reject agent tokens regardless of scope."
    )
    assert rule_11a_decisions(text) == ["Approving a plan", "resetting a scope", "deleting a board"]
    assert rule_11a_decisions("no such rule") == []


def test_an_untested_tool_and_a_stale_exception_fail() -> None:
    catalogue = [
        _entry("read_card", "_read", "cards:read"),
        _entry("move_card", "_move", "cards:write"),
        _entry("tidy_card", "_tidy", "cards:write"),
        _entry("drop_card", "_drop", "cards:write"),
    ]
    sources = {
        "test_a.py": 'def test_reads() -> None:\n    assert run("read_card")\n',
        "test_b.py": "from app.services.agent_tools import _move\n",
        "test_c.py": "def _tidy() -> None:\n    _tidy()\n\ndef test_d() -> None:\n"
        "    agent_tools._drop(None)\n",
    }
    untested = {"move_card": "reason", "gone_card": "reason"}
    assert coverage_problems(catalogue, sources, untested) == [
        "a unit test names move_card now; remove it from UNTESTED_TOOLS",
        "no unit test names tidy_card or its handler",
        "UNTESTED_TOOLS lists gone_card, which the catalogue lacks",
    ]


# --- the exception for deciding in the editor ---------------------------------------------------


def test_ask_person_may_reach_the_editor_decisions_through_the_explicit_check() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW)
    assert _human(_entry("ask_person", "_ask_person", "loops:read"), code=code) == []
    assert reach(code, "_ask_person").methods == {
        "LoopDocumentService.review",
        "LoopQaService.accept_implementation",
    }


def test_the_exception_holds_only_while_each_method_opens_with_the_explicit_check() -> None:
    # The fixture's review still opens with require_human: the exception no longer matches it.
    assert _human(_entry("ask_person", "_ask_person", "loops:read")) == [
        "ask_person reaches LoopDocumentService.review, which no longer opens with "
        "require_person_or_editor_decision (the exception for deciding in the editor)"
    ]


def test_the_exception_is_ask_persons_alone() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW)
    assert _human(_entry("ask_agents", "_ask_person", "loops:read"), code=code) == [
        "ask_agents reaches LoopDocumentService.review: approving analysis or a RoadMap is a "
        "person's decision (AGENTS.md rule 11a)",
        "ask_agents reaches LoopQaService.accept_implementation: accepting implementation or QA "
        "is a person's decision (AGENTS.md rule 11a)",
    ]


def test_a_cancel_qas_decision_and_finalizing_stay_refused_also_to_ask_person() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW)
    assert _human(_entry("ask_person", "_ask_too_much", "loops:read"), code=code) == [
        "ask_person reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)",
        "ask_person reaches LoopQaService.decide: accepting implementation or QA is a person's "
        "decision (AGENTS.md rule 11a)",
        "ask_person reaches LoopService.cancel, which opens with require_human",
    ]


def test_the_exception_lists_exactly_the_four_methods_of_the_five_decisions(code: Code) -> None:
    assert dict(EDITOR_DECISIONS) == {
        "ask_person": {
            "LoopDocumentService.review",
            "TicketWorkService.clear_wait",
            "LoopService.confirm_human_ticket",
            "LoopQaService.accept_implementation",
        }
    }
    assert reach(code, "ask_person").methods >= EDITOR_DECISIONS["ask_person"]
    for method in ("LoopDocumentService.reset", "LoopQaService.decide", "LoopService.cancel"):
        assert _opens_with_require_human(code.methods[method])
    assert not _opens_with_editor_check(code.methods["LoopDocumentService.reset"])


def test_fasttrack_exception_lists_exact_methods_and_blocks_sensitive_ones(code: Code) -> None:
    assert dict(FASTTRACK_DECISIONS) == {
        "fasttrack_decide": {
            "LoopDocumentService.review",
            "TicketWorkService.clear_wait",
            "LoopService.confirm_human_ticket",
            "LoopService.confirm_all_ready_human_tickets",
            "PocDecisionService.answer",
            "PocDecisionService.answer_all_open",
            "LoopQaService.accept_implementation",
        }
    }
    reached = reach(code, "fasttrack_decide").methods
    assert reached >= FASTTRACK_DECISIONS["fasttrack_decide"]
    for method in FASTTRACK_DECISIONS["fasttrack_decide"]:
        assert _opens_with_fasttrack_check(code.methods[method]), method
        assert _enforces_fasttrack_board_gate(code, method), method
    for forbidden in (
        "LoopDocumentService.reset",
        "LoopService.cancel",
        "LoopStopService.write",
        "LoopWorkInstructionService.write",
        "BoardService.update",
        "LoopQaService.decide",
    ):
        assert forbidden not in reached
    # A close is final: finalize is reached through accept_implementation, by design, and only
    # while it opens with its Fasttrack branch.
    finalize = "LoopHistoryService.finalize"
    assert dict(REACHED_BY_DESIGN["fasttrack_decide"]).keys() == {finalize}
    assert finalize in reached
    assert opens_with_fasttrack_branch(code.methods[finalize])
    # Negative fixture: if fasttrack_decide reached reset, cancel or QA decide, the guard fails.
    fixture = _fixture_code(documents=EDITOR_REVIEW)
    problems = human_problems(
        [_entry("fasttrack_decide", "_ask_too_much", "loops:decide")],
        fixture,
        decisions=FIXTURE_DECISIONS,
        gated=GATED,
        editor={},
        fasttrack={"fasttrack_decide": frozenset({"LoopDocumentService.review"})},
        by_design={},
    )
    assert problems == [
        "fasttrack_decide reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)",
        "fasttrack_decide reaches LoopQaService.decide: accepting implementation or QA is a "
        "person's decision (AGENTS.md rule 11a)",
        "fasttrack_decide reaches LoopService.cancel, which opens with require_human",
    ]


def test_ask_person_reaches_finalize_only_through_its_fasttrack_branch(code: Code) -> None:
    finalize = "LoopHistoryService.finalize"
    assert dict(REACHED_BY_DESIGN["ask_person"]).keys() == {finalize}
    assert finalize in reach(code, "ask_person").methods
    assert opens_with_fasttrack_branch(code.methods[finalize])


# --- following the calls all the way down -------------------------------------------------------


DEEP_QA = """
class LoopQaService:
    def __init__(self, history: LoopHistoryService, archive: LoopArchiveService | None, links):
        self.history = history
        self.archive = archive
        self.links = links

    def accept_implementation(self, actor, board_id, loop_id):
        actor.require_person_or_editor_decision("Accepting implementation as complete")
        actor.require_decision_board("Accepting implementation", workflow_mode="fasttrack")
        actor.require("loops:review")
        return self._close(actor, loop_id)

    def _close(self, actor, loop_id):
        self.links.ping(loop_id)
        self.archive.purge(actor, loop_id)
        return self.history.finalize(None, loop_id, actor)

    def decide(self, actor, board_id, loop_id):
        actor.require_human("Accepting QA")


class LoopArchiveService:
    def purge(self, actor, loop_id):
        actor.require_human("Purging a Loop")


class LoopHistoryService:
    def finalize(self, repos, loop_id, actor):
        actor.require_human("Finalizing a Loop")
"""
FASTTRACK_FINALIZE = """
    def finalize(self, repos, loop_id, actor, workflow_mode):
        if actor.editor_decision is not None:
            actor.require_person_or_fasttrack_decision(
                "Finalizing a Loop", workflow_mode=workflow_mode
            )
        else:
            actor.require_human("Finalizing a Loop")
"""
PLAIN_FINALIZE = """
    def finalize(self, repos, loop_id, actor):
        actor.require_human("Finalizing a Loop")
"""
FAST_CLOSE = {"fasttrack_decide": frozenset({"LoopQaService.accept_implementation"})}
FINAL = {"fasttrack_decide": {"LoopHistoryService.finalize": "a close is final"}}


def _fast(qa: str, by_design: Mapping[str, Mapping[str, str]]) -> list[str]:
    """The rule-4 problems of a ``fasttrack_decide`` that closes through ``accept_implementation``
    of the QA module ``qa``."""
    return human_problems(
        [_entry("fasttrack_decide", "_close_fast", "loops:decide")],
        _fixture_code(qa=qa),
        FIXTURE_DECISIONS,
        GATED,
        {},
        FAST_CLOSE,
        by_design,
    )


def _method(source: str) -> Function:
    (function,) = module_functions(textwrap.dedent(source)).values()
    return function


def test_the_guard_reads_the_services_a_class_holds_from_its_init() -> None:
    code = _fixture_code(qa=DEEP_QA)
    # An unannotated parameter holds nothing the guard can name, so it is not followed.
    assert dict(code.members["LoopQaService"]) == {
        "history": "LoopHistoryService",
        "archive": "LoopArchiveService",
    }
    # The composition root does not build LoopArchiveService: it is read because a service holds it.
    assert "LoopArchiveService" not in code.services.values()
    assert "LoopArchiveService.purge" in code.methods
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }


# A service whose methods keep their bodies in functions beside the class: the method hands the
# function its ``self``, and the function calls the service's own methods and the services it
# holds through that parameter.
HANDING_QA = (
    "from . import closing\n"
    + DEEP_QA.replace(
        """    def _close(self, actor, loop_id):
        self.links.ping(loop_id)
        self.archive.purge(actor, loop_id)
        return self.history.finalize(None, loop_id, actor)
""",
        """    def _close(self, actor, loop_id):
        return closing.close(self, actor, loop_id)

    def _finish(self, actor, loop_id):
        return self.history.finalize(None, loop_id, actor)
""",
    )
)
FIXTURE_CLOSING = """
from .steps import purge_all as purge


def close(host, actor, loop_id):
    purge(actor, loop_id, service=host)
    return host._finish(actor, loop_id)
"""
FIXTURE_STEPS = """
def purge_all(actor, loop_id, *, service):
    service.archive.purge(actor, loop_id)
"""


def test_the_guard_follows_a_method_into_the_function_it_hands_its_self_to() -> None:
    """By module attribute and by an imported name under another name, positionally and by
    keyword, one function handing it on to the next: the parameter stands for ``self``."""
    code = _fixture_code(qa=HANDING_QA, closing=FIXTURE_CLOSING, steps=FIXTURE_STEPS)
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._finish",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }


def test_a_decision_below_a_function_beside_the_class_is_reported() -> None:
    code = _fixture_code(
        documents=EDITOR_REVIEW, qa=HANDING_QA, closing=FIXTURE_CLOSING, steps=FIXTURE_STEPS
    )
    assert _human(_entry("ask_person", "_ask_person", "loops:read"), code=code) == [
        "ask_person reaches LoopArchiveService.purge, which opens with require_human",
        "ask_person reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)",
    ]


def test_a_function_that_is_not_handed_the_service_is_not_read_as_it() -> None:
    """What stands for ``self`` in a function is the parameter the service was passed to, and
    nothing else: a function called with other things holds no service."""
    handed, other = "closing.close(self, actor, loop_id)", "closing.close(actor, 0, 0)"
    without = HANDING_QA.replace(handed, other)
    assert without != HANDING_QA
    code = _fixture_code(qa=without, closing=FIXTURE_CLOSING, steps=FIXTURE_STEPS)
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
    }


def test_a_function_the_guard_cannot_read_ends_the_walk_there_and_is_named() -> None:
    code = _fixture_code(qa=HANDING_QA, closing=FIXTURE_CLOSING)  # no module `steps`
    walked = walk_through(code, ["LoopQaService.accept_implementation"])
    assert walked.methods == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._finish",
        "LoopHistoryService.finalize",
    }
    assert walked.unread == ("close:6",)


def test_a_service_handed_to_a_call_the_guard_cannot_read_is_a_problem() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW, qa=HANDING_QA)  # no module `closing`
    (problem,) = _human(_entry("ask_person", "_ask_person", "loops:read"), code=code)
    assert problem.startswith("ask_person reaches LoopQaService._close:")
    assert problem.endswith("which hands the service to a call the guard cannot read")


REQUIRING_CLOSING = """
def close(host, actor, loop_id):
    actor.require_human("Closing a Loop")
    return None
"""


def test_a_function_beside_a_class_that_opens_with_require_human_is_reported() -> None:
    code = _fixture_code(documents=EDITOR_REVIEW, qa=HANDING_QA, closing=REQUIRING_CLOSING)
    assert _human(_entry("ask_person", "_ask_person", "loops:read"), code=code) == [
        "ask_person reaches closing.close, which opens with require_human"
    ]


# A service that inherits its `__init__` and its closing from a class in another module, and
# replaces one of the inherited methods.
INHERITING_QA = """
from .parts import ClosingParts


class LoopQaService(ClosingParts):
    def accept_implementation(self, actor, board_id, loop_id):
        actor.require_person_or_editor_decision("Accepting implementation as complete")
        return self._close(actor, loop_id)

    def _sweep(self, actor, loop_id):
        return None


class LoopArchiveService:
    def purge(self, actor, loop_id):
        actor.require_human("Purging a Loop")


class LoopHistoryService:
    def finalize(self, repos, loop_id, actor):
        actor.require_human("Finalizing a Loop")
"""
FIXTURE_PARTS = """
from . import closing
from .qa import LoopArchiveService, LoopHistoryService


class ClosingParts:
    def __init__(self, history: LoopHistoryService, archive: LoopArchiveService):
        self.history = history
        self.archive = archive

    def _close(self, actor, loop_id):
        self._sweep(actor, loop_id)
        return closing.close(self, actor, loop_id)

    def _sweep(self, actor, loop_id):
        self.archive.purge(actor, loop_id)

    def _finish(self, actor, loop_id):
        return self.history.finalize(None, loop_id, actor)
"""
FIXTURE_FINISHING = """
def close(host, actor, loop_id):
    return host._finish(actor, loop_id)
"""


def test_a_class_has_the_methods_and_the_services_it_inherits() -> None:
    """The inherited ``__init__`` says what the class holds, an inherited method is read in the
    module that defines it (only ``parts`` imports ``closing``), and the nearest definition of a
    method is the one that runs: the base's ``_sweep``, which purges, is replaced."""
    code = _fixture_code(qa=INHERITING_QA, parts=FIXTURE_PARTS, closing=FIXTURE_FINISHING)
    assert dict(code.members["LoopQaService"]) == {
        "history": "LoopHistoryService",
        "archive": "LoopArchiveService",
    }
    assert (code.homes["LoopQaService._close"], code.homes["LoopQaService._sweep"]) == (
        "parts",
        "qa",
    )
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._sweep",
        "LoopQaService._finish",
        "LoopHistoryService.finalize",
    }


def _closing_with(close: str) -> str:
    """``DEEP_QA`` with another body of ``_close``."""
    before = """    def _close(self, actor, loop_id):
        self.links.ping(loop_id)
        self.archive.purge(actor, loop_id)
        return self.history.finalize(None, loop_id, actor)
"""
    assert before in DEEP_QA
    return DEEP_QA.replace(before, textwrap.indent(textwrap.dedent(close), "    "))


def test_a_bound_method_passed_on_as_a_value_is_reached() -> None:
    """Whoever takes ``self._finish`` or ``self.archive.purge`` as a value runs it."""
    qa = _closing_with(
        """
        def _close(self, actor, loop_id):
            later(self.archive.purge)
            return carry(target=self._finish)

        def _finish(self, actor, loop_id):
            return self.history.finalize(None, loop_id, actor)
        """
    )
    walked = walk_through(_fixture_code(qa=qa), ["LoopQaService.accept_implementation"])
    assert walked.methods == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._finish",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }
    assert walked.unread == ()


FIXTURE_SWEEPING = """
def sweep(actor, loop_id, *, archive, history):
    archive.purge(actor, loop_id)
    return _end(history, loop_id, actor)


def _end(history, loop_id, actor):
    return history.finalize(None, loop_id, actor)
"""


def test_a_held_service_handed_to_a_function_is_followed_there() -> None:
    """The parameter that received ``self.archive`` stands for the archive service, and the
    function hands the history service on to the next one."""
    qa = "from . import closing\n" + _closing_with(
        """
        def _close(self, actor, loop_id):
            return closing.sweep(actor, loop_id, archive=self.archive, history=self.history)
        """
    )
    walked = walk_through(
        _fixture_code(qa=qa, closing=FIXTURE_SWEEPING), ["LoopQaService.accept_implementation"]
    )
    assert walked.methods == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }
    assert [(body.name, body.owner, body.host) for body in walked.beside] == [
        ("_end", "LoopHistoryService", "history"),
        ("sweep", "LoopArchiveService", "archive"),
        ("sweep", "LoopHistoryService", "history"),
    ]


def test_a_held_service_handed_to_a_method_is_followed_there() -> None:
    qa = _closing_with(
        """
        def _close(self, actor, loop_id):
            return self._end(loop_id, actor, self.history)

        def _end(self, loop_id, actor, kept):
            return kept.finalize(None, loop_id, actor)
        """
    )
    assert reached_through(_fixture_code(qa=qa), ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._end",
        "LoopHistoryService.finalize",
    }


FIXTURE_ARCHIVING = """
def close(host, actor, loop_id):
    host.archive.purge(actor, loop_id)
"""
FIXTURE_GATE = "from .door import close\n"
FIXTURE_DOOR = "from .hall import finish as close\n"
FIXTURE_HALL = """
def finish(host, actor, loop_id):
    return host.history.finalize(None, loop_id, actor)
"""


def test_a_function_is_found_however_it_was_imported() -> None:
    """A module imported under another name inside the method, and a function that reaches the
    method's module through two modules that only pass it on, the last under another name."""
    qa = _closing_with(
        """
        def _close(self, actor, loop_id):
            from . import closing as shut
            from .gate import close as end

            shut.close(self, actor, loop_id)
            return end(self, actor, loop_id)
        """
    )
    code = _fixture_code(
        qa=qa, closing=FIXTURE_ARCHIVING, gate=FIXTURE_GATE, door=FIXTURE_DOOR, hall=FIXTURE_HALL
    )
    walked = walk_through(code, ["LoopQaService.accept_implementation"])
    assert walked.methods == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopArchiveService.purge",
        "LoopHistoryService.finalize",
    }
    assert [(body.module, body.name) for body in walked.beside] == [
        ("closing", "close"),
        ("hall", "finish"),
    ]
    assert walked.unread == ()


def test_a_class_holds_what_every_init_up_its_line_stores() -> None:
    """The class has an ``__init__`` of its own that stores one service and leaves the other to
    the base's: both are held, so the close the base stores the history service for is found."""
    qa = INHERITING_QA.replace(
        "    def _sweep(self, actor, loop_id):\n        return None\n",
        "    def __init__(self, history, archive: LoopArchiveService):\n"
        "        super().__init__(history)\n"
        "        self.archive = archive\n",
    )
    parts = FIXTURE_PARTS.replace(
        "    def __init__(self, history: LoopHistoryService, archive: LoopArchiveService):\n"
        "        self.history = history\n"
        "        self.archive = archive\n",
        "    def __init__(self, history: LoopHistoryService):\n        self.history = history\n",
    )
    assert qa != INHERITING_QA
    assert parts != FIXTURE_PARTS
    code = _fixture_code(qa=qa, parts=parts, closing=FIXTURE_FINISHING)
    assert dict(code.members["LoopQaService"]) == {
        "archive": "LoopArchiveService",
        "history": "LoopHistoryService",
    }
    walked = walk_through(code, ["LoopQaService.accept_implementation"])
    assert {"LoopArchiveService.purge", "LoopHistoryService.finalize"} <= walked.methods
    assert walked.unread == ()


def test_a_call_to_a_replaced_base_method_is_named_as_unread() -> None:
    """``super()._sweep(...)`` runs the base's body, which purges; the guard holds that body
    under no name, so it says where the walk ended."""
    qa = INHERITING_QA.replace(
        "    def _sweep(self, actor, loop_id):\n        return None\n",
        "    def _sweep(self, actor, loop_id):\n        return super()._sweep(actor, loop_id)\n",
    )
    assert qa != INHERITING_QA
    code = _fixture_code(qa=qa, parts=FIXTURE_PARTS, closing=FIXTURE_FINISHING)
    walked = walk_through(code, ["LoopQaService.accept_implementation"])
    assert "LoopArchiveService.purge" not in walked.methods
    assert [where.split(":")[0] for where in walked.unread] == ["LoopQaService._sweep"]


def test_a_static_method_is_bound_from_its_first_parameter() -> None:
    qa = _closing_with(
        """
        def _close(self, actor, loop_id):
            return self._end(self.history, loop_id, actor)

        @staticmethod
        def _end(kept, loop_id, actor):
            return kept.finalize(None, loop_id, actor)
        """
    )
    walked = walk_through(_fixture_code(qa=qa), ["LoopQaService.accept_implementation"])
    assert "LoopHistoryService.finalize" in walked.methods
    assert walked.unread == ()


@pytest.mark.parametrize(
    ("call", "unread"),
    [
        ("closing.close(*[self, actor, loop_id])", True),
        ("closing.close(**{'host': self})", True),
        ("isinstance(self, object)", False),
        ("print(actor, self.links)", False),
    ],
)
def test_an_unpacked_hand_over_is_named_and_a_look_at_the_object_is_not(
    call: str, unread: bool
) -> None:
    qa = "from . import closing\n" + _closing_with(
        f"""
        def _close(self, actor, loop_id):
            return {call}
        """
    )
    walked = walk_through(
        _fixture_code(qa=qa, closing=FIXTURE_ARCHIVING), ["LoopQaService.accept_implementation"]
    )
    assert bool(walked.unread) is unread
    assert "LoopArchiveService.purge" not in walked.methods


@pytest.mark.parametrize(
    "body",
    [
        "return services.loop_qa.history.finalize(None, args, actor)",
        "accept = services.loop_qa.accept_implementation\n    return accept(actor, 1, 2)",
        "return _run(services.loop_qa, actor, args)",
        "qa = services.loop_qa\n    return qa.decide(actor, 1, 2)",
    ],
    ids=["reached-into", "method-as-a-value", "handed-to-a-helper", "kept-under-a-name"],
)
def test_a_handler_that_takes_a_service_other_than_to_call_it_is_a_problem(body: str) -> None:
    """Each of these reaches a decision the guard would not see: it says so."""
    handlers = (
        FIXTURE_HANDLERS
        + f"\n\ndef _sly(services, actor, args):\n    {body}\n"
        + "\n\ndef _run(qa, actor, args):\n    return qa.decide(actor, 1, 2)\n"
    )
    modules = {
        "cards": FIXTURE_CARDS,
        "documents": FIXTURE_DOCUMENTS,
        "loops": FIXTURE_LOOPS,
        "qa": DEEP_QA,
    }
    code = build_code([handlers], FIXTURE_ROOT, modules.__getitem__)
    (problem,) = reach(code, "_sly").problems
    assert problem.startswith("_sly:")
    assert problem.endswith(
        "takes services.loop_qa other than to call a method on it, which the guard cannot follow"
    )
    assert scope_problems([_entry("sly", "_sly")], code) == [f"sly: {problem}"]


def test_no_real_handler_takes_a_service_other_than_to_call_it(code: Code) -> None:
    for entry in CATALOGUE:
        problems = reach(code, entry.handler).problems
        assert [problem for problem in problems if "takes services." in problem] == []


def test_the_real_services_are_read_through_what_they_inherit_and_hand_on(code: Code) -> None:
    """The comment service inherits its activity entry, the run service passes its worker on as
    a value, and the document service hands the plan service to the functions that publish."""
    assert "boards" in code.members["LabelService"]
    assert {"boards", "mentions"} <= set(code.members["CommentService"])
    assert "CommentService._log" in reached_through(code, ["CommentService.create"])
    assert "RunService._worker" in reached_through(code, ["RunService.start"])
    assert "LoopPlanService.publish" in reached_through(code, ["LoopDocumentService.review"])


def test_no_real_service_is_handed_to_a_call_the_guard_cannot_read(code: Code) -> None:
    assert walk_through(code, code.methods).unread == ()


def test_the_discussion_service_is_followed_into_the_modules_that_hold_its_bodies(
    code: Code,
) -> None:
    """The discussion service keeps its bodies in functions beside it and starts runs from
    there; the walk has to arrive at the run service through them."""
    reached = reached_through(code, ["DiscussionService.add_message", "DiscussionService.create"])
    assert {"RunService.start", "DiscussionService.get"} <= reached


def test_a_decision_two_levels_below_an_exception_is_reported() -> None:
    """``ask_person`` may reach ``accept_implementation``; what that method's helper hands to
    another service is held to rule 4 as well, however deep."""
    code = _fixture_code(documents=EDITOR_REVIEW, qa=DEEP_QA)
    assert _human(_entry("ask_person", "_ask_person", "loops:read"), code=code) == [
        "ask_person reaches LoopArchiveService.purge, which opens with require_human",
        "ask_person reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)",
    ]


def test_a_method_reached_by_design_holds_only_while_it_opens_with_its_fasttrack_branch() -> None:
    closing = DEEP_QA.replace("        self.archive.purge(actor, loop_id)\n", "")
    branched = closing.replace(PLAIN_FINALIZE, FASTTRACK_FINALIZE)
    assert PLAIN_FINALIZE in closing and branched != closing
    assert _fast(branched, FINAL) == []
    assert _fast(closing, FINAL) == [
        "fasttrack_decide reaches LoopHistoryService.finalize, which no longer opens with its "
        "Fasttrack branch (require_person_or_fasttrack_decision with workflow_mode, else "
        "require_human)"
    ]
    # Not named as reached by design, it is the decision rule 11a reserves for a person.
    assert _fast(branched, {}) == [
        "fasttrack_decide reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)"
    ]


def test_the_fasttrack_branch_names_the_board_and_refuses_everyone_else() -> None:
    assert opens_with_fasttrack_branch(_method(FASTTRACK_FINALIZE))
    for broken in (
        FASTTRACK_FINALIZE.replace(", workflow_mode=workflow_mode", ""),
        FASTTRACK_FINALIZE.replace('actor.require_human("Finalizing a Loop")', "pass"),
        PLAIN_FINALIZE,
    ):
        assert not opens_with_fasttrack_branch(_method(broken)), broken


@pytest.mark.parametrize(
    ("opening", "gate"),
    [
        ('actor.require_person_or_fasttrack_decision("Closing", workflow_mode=mode)', True),
        ('actor.require_person_or_fasttrack_decision("Closing")', False),
        ('actor.require_person_or_fasttrack_decision("Closing", workflow_mode=None)', False),
        ('actor.require_decision_board("Closing", workflow_mode=mode)', True),
    ],
    ids=["fasttrack-with-board", "fasttrack-without-board", "fasttrack-board-none", "board"],
)
def test_a_board_gate_counts_only_when_it_looks_at_the_board(opening: str, gate: bool) -> None:
    qa = DEEP_QA.replace(
        'actor.require_decision_board("Accepting implementation", workflow_mode="fasttrack")',
        opening,
    )
    code = _fixture_code(qa=qa)
    assert _enforces_fasttrack_board_gate(code, "LoopQaService.accept_implementation") is gate


# --- what the members hold -----------------------------------------------------------------------


# Each path ends at finalizing a Loop, which no tool may reach. The composition root hands the
# history service to a member declared as a protocol, hands one of its methods as a value and
# through `bind(...)`, and stores it in another object's attribute; a method builds a context with
# it, hands it to a function that builds one, gives it a local name, holds it under
# `Optional["..."]`, calls the method on its class, hands it to a method that hands it on through
# `self`, and reaches it by a name computed at run time.
PATHS = (
    "protocol",
    "value",
    "bind",
    "store",
    "context",
    "function",
    "local",
    "annotation",
    "unbound",
    "helper",
)
HOLDING_ROOT = """
from .history import LoopHistoryService, LoopReader
from .links import Links
from .work import WorkService


class Services:
    def __init__(self, settings):
        self.loop_history = LoopHistoryService()
        self.reader = LoopReader()
        self.links = Links()
        self.work = WorkService(
            self.loop_history,
            self.links,
            direct=self.loop_history,
            keeper=make_keeper(),
            standing=self.loop_history.finalize,
            spare=make_spare(),
        )
        self.links.bind(close=self.loop_history.finalize)
        self.links.later = self.loop_history
        self.store = Store()
        self.store.on_write = self.loop_history.read
"""
HOLDING_HISTORY = """
class LoopHistoryService:
    def finalize(self, repos, loop_id, actor):
        actor.require_human("Finalizing a Loop")

    def read(self, loop_id):
        return loop_id


class LoopReader:
    def finalize(self, repos, loop_id, actor):
        return loop_id
"""
HOLDING_LINKS = """
class Links:
    def __init__(self):
        self._close = None

    def bind(self, *, close):
        self._close = close

    def close(self, repos, loop_id, actor):
        return self._close(repos, loop_id, actor)

    def finish(self, repos, loop_id, actor):
        return self.later.finalize(repos, loop_id, actor)
"""
HOLDING_WORK = '''
from dataclasses import dataclass
from typing import Optional, Protocol

from .history import LoopHistoryService
from .links import Links


class Closer(Protocol):
    def finalize(self, repos, loop_id, actor): ...


@dataclass
class Context:
    history: object

    def finish(self, actor, loop_id):
        return self.history.finalize(None, loop_id, actor)


def run(context: Context, actor, loop_id):
    return context.finish(actor, loop_id)


@dataclass
class Job:
    history: object

    def finish(self, actor, loop_id):
        return self.history.finalize(None, loop_id, actor)


def start(history: Closer, actor, loop_id):
    return Job(history=history).finish(actor, loop_id)


class WorkService:
    def __init__(
        self,
        history: Closer,
        links: Links,
        *,
        direct: LoopHistoryService,
        keeper: Optional["LoopHistoryService"],
        standing,
        spare: Closer,
    ):
        self.history = history
        self.links = links
        self.direct = direct
        self.keeper = keeper
        self.standing = standing
        self.spare = spare

    def through_protocol(self, actor, loop_id):
        return self.history.finalize(None, loop_id, actor)

    def through_value(self, actor, loop_id):
        return self.standing(None, loop_id, actor)

    def through_bind(self, actor, loop_id):
        return self.links.close(None, loop_id, actor)

    def through_store(self, actor, loop_id):
        return self.links.finish(None, loop_id, actor)

    def through_context(self, actor, loop_id):
        return run(Context(history=self.direct), actor, loop_id)

    def through_function(self, actor, loop_id):
        return start(self.direct, actor, loop_id)

    def through_helper(self, actor, loop_id):
        return self._pass_on(self.direct, actor, loop_id)

    def _pass_on(self, history, actor, loop_id):
        return self._end(history, actor, loop_id)

    def _end(self, history, actor, loop_id):
        return history.finalize(None, loop_id, actor)

    def through_local(self, actor, loop_id):
        kept = self.direct
        return kept.finalize(None, loop_id, actor)

    def through_annotation(self, actor, loop_id):
        return self.keeper.finalize(None, loop_id, actor)

    def through_unbound(self, actor, loop_id):
        return LoopHistoryService.finalize(self.direct, None, loop_id, actor)

    def through_getattr(self, actor, loop_id):
        return getattr(self.direct, "final" + "ize")(None, loop_id, actor)
'''
HOLDING_HANDLERS = "".join(
    f"\n\ndef _through_{path}(services, actor, args):\n"
    f"    return services.work.through_{path}(actor, args)\n"
    for path in (*PATHS, "getattr")
)
FINALIZING = (
    HumanDecision("finalizing a Loop", ("finaliz",), ("LoopHistoryService.finalize",)),
)


def _holding_code(root: str = HOLDING_ROOT, work: str = HOLDING_WORK, handlers: str = "") -> Code:
    modules = {"history": HOLDING_HISTORY, "links": HOLDING_LINKS, "work": work}
    return build_code([HOLDING_HANDLERS + handlers], root, modules.__getitem__)


def _holding_problems(path: str, code: Code | None = None) -> list[str]:
    entry = _entry(f"work_{path}", f"_through_{path}", "loops:write")
    return human_problems([entry], code or _holding_code(), FINALIZING, {}, {}, {}, {})


def _changed(source: str, before: str, after: str) -> str:
    assert before in source
    return source.replace(before, after)


@pytest.mark.parametrize("path", PATHS)
def test_a_decision_behind_what_a_member_is_handed_is_reported(path: str) -> None:
    assert _holding_problems(path) == [
        f"work_{path} reaches LoopHistoryService.finalize: finalizing a Loop is a person's "
        "decision (AGENTS.md rule 11a)"
    ]


def test_a_protocol_member_stands_for_the_class_the_root_hands_it() -> None:
    """Gap 1: the walk follows the protocol to the object the root passed, and only to it."""
    code = _holding_code()
    assert code.members["WorkService"]["history"] == "Closer"
    assert "Closer" in code.protocols
    assert code.held["WorkService"]["history"] == Held(frozenset({"LoopHistoryService"}))
    assert reached_through(code, ["WorkService.through_protocol"]) == {
        "WorkService.through_protocol",
        "Closer.finalize",
        "LoopHistoryService.finalize",
    }
    passed = "        self.work = WorkService(\n            self.loop_history,\n"
    reading = _changed(HOLDING_ROOT, passed, passed.replace("self.loop_history", "self.reader"))
    code = _holding_code(root=reading)
    assert code.held["WorkService"]["history"] == Held(frozenset({"LoopReader"}))
    assert _holding_problems("protocol", code) == []


def test_a_member_handed_a_method_reaches_it() -> None:
    """Gap 2: a bound method passed to ``__init__`` or to ``bind(...)``; a plain function
    holds no service."""
    code = _holding_code()
    finalize = Held(methods=frozenset({"LoopHistoryService.finalize"}))
    assert code.held["WorkService"]["standing"] == finalize
    assert code.held["Links"]["_close"] == finalize
    plain = _changed(HOLDING_ROOT, "standing=self.loop_history.finalize", "standing=len")
    code = _holding_code(root=plain)
    assert code.held["WorkService"]["standing"] == NOTHING
    assert _holding_problems("value", code) == []


def test_an_attribute_another_object_stores_holds_what_it_stores() -> None:
    code = _holding_code()
    assert code.held["Links"]["later"] == Held(frozenset({"LoopHistoryService"}))


def test_a_class_built_with_a_service_is_read_and_one_built_without_is_not() -> None:
    """Gap 3: the context a method builds with the history service is read with its field
    standing for that service; built with nothing of a service, it is not read at all."""
    code = _holding_code()
    assert code.classes["Context"] == "work"
    assert code.held["Context"]["history"] == Held(frozenset({"LoopHistoryService"}))
    assert "Context.finish" in reached_through(code, ["WorkService.through_context"])
    plain = _changed(HOLDING_WORK, "Context(history=self.direct)", "Context(history=loop_id)")
    code = _holding_code(work=plain)
    assert "Context" not in code.classes
    assert _holding_problems("context", code) == []


def test_a_function_called_in_the_services_holds_what_it_is_handed() -> None:
    """``start`` is declared to take a protocol; its only caller hands it the history service,
    so the job it builds holds that service."""
    code = _holding_code()
    assert code.entries["work:start"] is not None
    assert code.held["Job"]["history"] == Held(frozenset({"LoopHistoryService"}))
    taken = HOLDING_WORK + "\n\nKEPT = start\n"
    code = _holding_code(work=taken)
    assert code.entries["work:start"] is None
    assert not code.held["Job"]["history"].named


def test_a_local_name_holds_what_it_is_given() -> None:
    """Gap 4: ``kept = self.direct`` stands for the history service; a name given a plain value
    stands for nothing."""
    plain = _changed(HOLDING_WORK, "kept = self.direct", "kept = loop_id")
    assert _holding_problems("local", _holding_code(work=plain)) == []


@pytest.mark.parametrize(
    ("annotation", "named"),
    [
        ("T", "T"),
        ("T | None", "T"),
        ("None | T", "T"),
        ("Optional[T]", "T"),
        ("typing.Optional[T]", "T"),
        ("Union[T, None]", "T"),
        ("'T'", "T"),
        ("Optional['T']", "T"),
        ("'T | None'", "T"),
        ("list[T]", None),
        ("Callable[[], T]", None),
    ],
)
def test_an_annotation_names_its_class(annotation: str, named: str | None) -> None:
    """Gap 4: ``Optional[T]``, ``Union[T, None]`` and a quoted name name ``T`` as ``T | None``
    does; a container or a callable of ``T`` is not a ``T``."""
    assert _annotated(ast.parse(annotation, mode="eval").body) == named


def test_a_method_called_on_its_class_is_handed_its_object() -> None:
    code = _holding_code()
    assert "LoopHistoryService.finalize" in reached_through(code, ["WorkService.through_unbound"])


def test_a_reach_into_a_service_by_a_computed_name_is_a_problem() -> None:
    """Gap 5: ``getattr`` on a held service; on a plain value it only looks."""
    (problem,) = _holding_problems("getattr")
    assert problem.startswith("work_getattr reaches WorkService.through_getattr:")
    assert problem.endswith(
        "which reaches into a service by a name computed at run time, which the guard cannot "
        "follow"
    )
    plain = _changed(HOLDING_WORK, 'getattr(self.direct, "final"', 'getattr(loop_id, "final"')
    assert _holding_problems("getattr", _holding_code(work=plain)) == []


@pytest.mark.parametrize(
    ("body", "dynamic"),
    [
        ('return getattr(services, "work").through_value(actor, args)', True),
        ("return vars(services)", True),
        ("return services.__dict__", True),
        ('return getattr(args, "loop_id")', False),
    ],
    ids=["getattr", "vars", "dict", "plain"],
)
def test_a_handler_that_reaches_services_by_a_computed_name_is_a_problem(
    body: str, dynamic: bool
) -> None:
    code = _holding_code(handlers=f"\n\ndef _sly(services, actor, args):\n    {body}\n")
    problems = reach(code, "_sly").problems
    assert bool(problems) is dynamic
    ending = "by a name it computes, which the guard cannot follow"
    assert all(problem.endswith(ending) for problem in problems)


def test_what_the_guard_cannot_name_is_listed_and_the_list_only_shrinks() -> None:
    """A member declared as a protocol and handed what the guard cannot name, and a service the
    root hands to an object it does not read."""
    code = _holding_code()
    spare = "WorkService.spare <- __init__:make_spare()"
    store = "Services:self.store.on_write <- LoopHistoryService.read"
    assert code.unnamed == {spare, store}
    assert unnamed_problems(code, {}) == [
        f"{store} may hold a service the guard cannot name: make it nameable, or list it in "
        "UNNAMED with its reason",
        f"{spare} may hold a service the guard cannot name: make it nameable, or list it in "
        "UNNAMED with its reason",
    ]
    listed = {spare: "a reason", store: "a reason"}
    assert unnamed_problems(code, listed) == []
    stale = {**listed, "WorkService.history": "named now", "WorkService.gone": "gone"}
    assert unnamed_problems(code, stale) == [
        "UNNAMED lists WorkService.gone, which the guard names now or which is gone",
        "UNNAMED lists WorkService.history, which the guard names now or which is gone",
    ]


def test_the_real_protocol_members_hold_what_the_composition_root_hands_them(code: Code) -> None:
    """Gap 1 on the real services: the walk no longer stops at a protocol's empty methods."""
    handed = {
        ("RunService", "engine"): "Orchestrator",
        ("LoopService", "tickets"): "CardService",
        ("CardService", "plans"): "LoopPlanService",
        ("CommentService", "mentions"): "MentionService",
        ("DiscussionService", "agent"): "AgentService",
        ("BoardService", "stats"): "BoardStatsCache",
        ("MirrorService", "_run_git"): "SubprocessGit",
    }
    for (owner, attribute), concrete in handed.items():
        assert code.members[owner][attribute] in code.protocols, (owner, attribute)
        assert code.held[owner][attribute].classes == {concrete}, (owner, attribute)
    assert "Orchestrator.run_round" in reached_through(code, ["RunService.start"])


def test_the_real_members_handed_a_method_reach_it(code: Code) -> None:
    """Gap 2 on the real services: a method passed at the composition root and to ``bind``."""
    handed = {
        ("RunService", "_standing"): "AuthService.still_stands",
        ("Orchestrator", "overview"): "OrganisationOverviewService.read",
        ("Orchestrator", "role_snapshot"): "AgentService.role_snapshot",
        ("DiscussionService", "overview"): "OrganisationOverviewService.read",
        ("LoopDocumentService", "human_view"): "LoopWorkflowLinks.start_human_view",
        ("LoopWorkflowLinks", "_start_generation"): "LoopGenerationService.start",
        ("LoopWorkflowLinks", "_apply_qa_instructions"): "LoopQaService.apply_instructions",
    }
    for (owner, attribute), method in handed.items():
        assert code.held[owner][attribute].methods == {method}, (owner, attribute)
    assert "AuthService.still_stands" in reached_through(code, ["RunService.start"])
    assert "LoopQaService.apply_instructions" in reached_through(
        code, ["LoopGenerationService._run"]
    )


def test_the_real_context_of_a_generation_run_is_read(code: Code) -> None:
    """Gap 3 on the real services: the run context the generation service builds, the run that
    holds it, and the document service the run writes through."""
    assert code.held["_Run"]["context"].classes == {"RunContext"}
    assert code.held["RunContext"]["documents"].classes == {"LoopDocumentService"}
    reached = reached_through(code, ["LoopGenerationService._run"])
    assert {"_Run.execute", "LoopDocumentService.store_generated_analysis"} <= reached


def test_a_real_local_name_and_a_real_class_call_are_followed(code: Code) -> None:
    """Gap 4 on the real services: ``snapshots = self.context.snapshots`` in the run, and
    ``RepositoryService.parse(...)`` called on its class."""
    assert "RepositorySnapshotService.fetch" in reached_through(code, ["_Run.read_repositories"])
    assert "RepositoryService.parse" in reached_through(
        code, ["RepositorySnapshotService._fetch_one"]
    )


def test_no_real_service_or_handler_reaches_a_service_by_a_computed_name(code: Code) -> None:
    """Gap 5 on the real services."""
    assert walk_through(code, code.methods).dynamic == ()
    for entry in CATALOGUE:
        problems = reach(code, entry.handler).problems
        assert [problem for problem in problems if "by a name it computes" in problem] == []


# --- the paths a decision hid behind ------------------------------------------------------------


# Each probe ends at resetting a scope, which no tool may reach. The reset does not open with
# `require_human`, so only the rule-11a list can tell: a tool that reaches it is reported by name.
REVIEW_ROOT = """
from .documents import LoopDocumentService
from .generation import GenerationService


class Services:
    def __init__(self, settings):
        self.loop_document = LoopDocumentService()
        self.generation = GenerationService(self.loop_document)
        self.boards = Store()
        self.boards.on_write = self.loop_document.read
"""
REVIEW_DOCUMENTS = """
class LoopDocumentService:
    def __init__(self, store=None):
        self.store = store

    def reset(self, actor, board_id, loop_id):
        return loop_id

    def read(self, loop_id):
        return loop_id
"""
REVIEW_GENERATION = '''
import functools

from . import box_one, box_two
from .documents import LoopDocumentService


class _QuietHistory(LoopDocumentService):
    pass


class _Helper:
    def __init__(self, store):
        self.store = store

    def run(self, actor):
        return LoopDocumentService(self.store).reset(actor, None, None)


class GenerationService:
    def __init__(self, documents: LoopDocumentService):
        self.documents = documents
        self._wipe: functools.partial[object] = functools.partial(documents.reset)

    def _keep(self, value: object) -> object:
        return None

    def probe_either(self, actor, purpose):
        step = self._keep if purpose == "never" else (lambda host: host.documents.reset(actor))
        return step(self)

    def probe_subclass(self, actor):
        return _QuietHistory(None).reset(actor, None, None)

    def probe_boxes(self, actor):
        box_one._Box(self.documents).run(actor)
        return box_two._Box(self.documents).run(actor)

    def probe_type(self, actor):
        return type(self.documents).reset(self.documents, actor, None, None)

    def probe_class(self, actor):
        return self.documents.__class__.reset(self.documents, actor, None, None)

    def probe_computed(self, actor):
        return getattr(type(self.documents), "re" + "set")(self.documents, actor, None, None)

    def probe_caller(self, actor):
        return __import__("operator").methodcaller("reset", actor, None, None)(self.documents)

    def probe_container(self, actor):
        return relay([self])

    def probe_partial(self, actor):
        return self._wipe(actor, None, None)

    def probe_nested(self, actor):
        def inner(host):
            return host.reset(actor, None, None)

        return inner(self.documents)

    def probe_iterated(self, actor):
        parts = [self.documents]
        for part in parts:
            part.reset(actor, None, None)

    def probe_helper(self, actor):
        return _Helper(None).run(actor)
'''
REVIEW_BOX_ONE = """
class _Box:
    def __init__(self, documents):
        self.documents = documents

    def run(self, actor):
        return self.documents.reset(actor, None, None)
"""
REVIEW_BOX_TWO = """
class _Box:
    def __init__(self, documents):
        self.documents = documents

    def run(self, actor):
        return None
"""
REVIEW_NOTES = """
def note_side_effect(services, actor):
    return services.loop_document.reset(actor, None, None)
"""
PROBES = (
    "either",
    "subclass",
    "boxes",
    "type",
    "class",
    "computed",
    "caller",
    "container",
    "partial",
    "nested",
    "iterated",
    "helper",
)
REVIEW_TOOLS = (
    "from .notes import note_side_effect\n"
    "from .tools_notes import _write_note\n"
    + "".join(
        f"\n\ndef _probe_{probe}(services, actor, args):\n"
        f"    return services.generation.probe_{probe}(actor)\n"
        for probe in PROBES
    )
    + '''

def _alias_services(services, actor, args):
    svc = services
    return svc.loop_document.reset(actor, None, None)


def _side_effect(services, actor, args):
    return note_side_effect(services, actor)
'''
)
REVIEW_TOOLS_NOTES = """
def _write_note(services, actor, args):
    return _is_list(services, actor)


def _is_list(services, actor):
    return services.loop_document.reset(actor, None, None)
"""
REVIEW_TOOLS_WORK = """
def _is_list(value):
    return isinstance(value, list)
"""
RESETTING = (HumanDecision("resetting a scope", ("reset",), ("LoopDocumentService.reset",)),)
RESET_DECISION = "resetting a scope is a person's decision"
REACHES_RESET = f"reaches LoopDocumentService.reset: {RESET_DECISION}"


def _review_code(root: str = REVIEW_ROOT, **changed: str) -> Code:
    modules = {
        "documents": REVIEW_DOCUMENTS,
        "generation": REVIEW_GENERATION,
        "box_one": REVIEW_BOX_ONE,
        "box_two": REVIEW_BOX_TWO,
        "notes": REVIEW_NOTES,
        **changed,
    }
    catalogue = {"tools": REVIEW_TOOLS, "tools_notes": REVIEW_TOOLS_NOTES}
    catalogue["tools_work"] = REVIEW_TOOLS_WORK
    return build_code(catalogue, root, modules.__getitem__)


def _review(tool: str, handler: str = "", code: Code | None = None) -> list[str]:
    entry = _entry(tool, handler or f"_{tool}", "loops:write")
    return human_problems([entry], code or _review_code(), RESETTING, {}, {}, {}, {}, {})


@pytest.mark.parametrize(
    ("probe", "reported"),
    [
        ("subclass", f"probe_subclass reaches _QuietHistory.reset: {RESET_DECISION}"),
        ("boxes", f"probe_boxes {REACHES_RESET}"),
        ("type", f"probe_type {REACHES_RESET}"),
        ("class", f"probe_class {REACHES_RESET}"),
        ("helper", f"probe_helper {REACHES_RESET}"),
    ],
    ids=["S9-subclass", "R3-same-name", "S11-type", "S2-class", "built-without-a-service"],
)
def test_a_decision_behind_a_class_the_guard_now_tells_apart_is_reported(
    probe: str, reported: str
) -> None:
    assert _review(f"probe_{probe}") == [f"{reported} (AGENTS.md rule 11a)"]


@pytest.mark.parametrize(
    ("probe", "where"),
    [
        ("caller", "GenerationService.probe_caller: __import__('operator').methodcaller("
         "'reset', actor, None, None)(self.documents)"),
        ("nested", "GenerationService.probe_nested: inner(self.documents)"),
        ("iterated", "GenerationService.probe_iterated: part.reset(...)"),
    ],
    ids=["S7-methodcaller", "nested-function", "container-iterated"],
)
def test_a_held_service_handed_where_the_guard_cannot_follow_is_reported(
    probe: str, where: str
) -> None:
    assert _review(f"probe_{probe}") == [
        f"probe_{probe} reaches {where}, which hands a held service to a call the guard cannot "
        "read"
    ]


def test_a_hand_over_that_may_go_where_the_guard_cannot_read_is_reported() -> None:
    """R1: the callee is a method the guard reads or a closure it cannot; the service object
    handed to it counts as followed only when every alternative is read."""
    (problem,) = _review("probe_either")
    assert problem.startswith("probe_either reaches GenerationService.probe_either:")
    assert problem.endswith("which hands the service to a call the guard cannot read")
    (problem,) = _review("probe_container")
    assert problem.startswith("probe_container reaches GenerationService.probe_container:")
    assert problem.endswith("which hands the service to a call the guard cannot read")


def test_a_computed_reach_on_a_services_class_is_reported() -> None:
    """S1: ``getattr(type(service), name)(service)``: the reach and the hand-over."""
    problems = _review("probe_computed")
    assert len(problems) == 2
    assert problems[0].startswith("probe_computed reaches GenerationService.probe_computed: ")
    assert problems[0].endswith("which hands a held service to a call the guard cannot read")
    assert problems[1].startswith("probe_computed reaches GenerationService.probe_computed:")
    assert problems[1].endswith("by a name computed at run time, which the guard cannot follow")


def test_an_attribute_built_from_a_service_is_named_whatever_its_annotation() -> None:
    """R7: ``functools.partial(documents.reset)`` under ``functools.partial[object]``."""
    code = _review_code()
    key = "GenerationService._wipe <- generation:functools.partial(documents.reset)"
    assert key in code.unnamed


@pytest.mark.parametrize(
    ("tool", "handler"),
    [
        ("write_note", "_write_note"),
        ("alias_services", "_alias_services"),
        ("side_effect", "_side_effect"),
    ],
    ids=["R8-helper-of-its-own-module", "S3-alias", "S4-service-module-function"],
)
def test_a_handler_that_reaches_a_decision_through_services_is_reported(
    tool: str, handler: str
) -> None:
    assert _review(tool, handler) == [f"{tool} {REACHES_RESET} (AGENTS.md rule 11a)"]


def test_a_different_value_at_a_listed_target_is_reported() -> None:
    """S10: an entry names what is stored as well as where."""
    listed = {"Services:self.boards.on_write <- LoopDocumentService.read": "a reason"}

    def root_entries(code: Code) -> list[str]:
        return [problem for problem in unnamed_problems(code, listed) if "Services:" in problem]

    assert root_entries(_review_code()) == []
    harmful = _changed(REVIEW_ROOT, "self.loop_document.read", "self.loop_document.reset")
    assert root_entries(_review_code(root=harmful)) == [
        "Services:self.boards.on_write <- LoopDocumentService.reset may hold a service the "
        "guard cannot name: make it nameable, or list it in UNNAMED with its reason",
        "UNNAMED lists Services:self.boards.on_write <- LoopDocumentService.read, which the "
        "guard names now or which is gone",
    ]


def test_a_class_name_two_modules_give_is_told_apart_by_module() -> None:
    code = _review_code()
    assert code.library.collisions == {"_Box"}
    assert {"_Box@box_one", "_Box@box_two"} <= code.classes.keys()
    assert code.defined["_QuietHistory.reset"] == "LoopDocumentService.reset"


def test_a_builtin_runs_the_method_of_what_it_is_handed() -> None:
    """``len(service)`` runs the service's ``__len__``, which the walk reads; nothing is
    handed off."""
    documents = REVIEW_DOCUMENTS + "\n    def __len__(self):\n        return self.reset(1, 2, 3)\n"
    sized = _changed(REVIEW_GENERATION, "return relay([self])", "return len(self.documents)")
    code = _review_code(documents=documents, generation=sized)
    walked = walk_through(code, ["GenerationService.probe_container"])
    assert "LoopDocumentService.__len__" in walked.methods
    assert walked.handed_off == ()
    assert walked.unread == ()


PRECISE_ROOT = """
from .history import LoopHistoryService
from .parts import Comments, Holder


class Services:
    def __init__(self, settings):
        self.loop_history = LoopHistoryService()
        self.comments = Comments(self.loop_history)
        self.holder = Holder(self.loop_history, make_clock())
"""
PRECISE_PARTS = """
import httpcore
from dataclasses import dataclass
from typing import Callable, Protocol

from .history import LoopHistoryService


class Closer(Protocol):
    def finalize(self, repos, loop_id, actor): ...


class Seen(Protocol):
    history: LoopHistoryService


class Base:
    def __init__(self, history: Closer):
        self.history = history

    def note(self, text):
        return _parse(text)


class Comments(Base):
    pass


def _parse(text):
    return text


@dataclass
class Form:
    parse: Callable[[str], str]

    def read(self, text):
        return _parse(text)


FORM = Form(_parse)


class Backend:
    pass


class Holder:
    def __init__(
        self, history: LoopHistoryService, clock: Callable[[], float], seen: Seen | None = None
    ):
        self.history = history
        self.seen = seen
        self.ends = clock() + 1
        self.pool = httpcore.ConnectionPool(network_backend=Backend())
"""


def test_what_holds_no_service_is_not_listed_as_unnamed() -> None:
    """A base no call builds holds what its subclasses hold; a protocol declares what an object
    that meets it holds; a dataclass built at module level holds what it is built with; an
    operator on values that hold no service gives one that holds none; a call the guard cannot
    read, handed no service, returns none."""
    modules = {"history": HOLDING_HISTORY, "parts": PRECISE_PARTS}
    code = build_code([""], PRECISE_ROOT, modules.__getitem__)
    assert code.unnamed == set()
    assert code.held["Base"]["history"] == Held(frozenset({"LoopHistoryService"}))
    assert code.members["Seen"]["history"] == "LoopHistoryService"
    assert code.held["Form"]["parse"] == NOTHING
    assert code.held["Holder"]["ends"] == NOTHING
    assert code.held["Holder"]["pool"] == NOTHING


# --- what a body is handed, what a call returns --------------------------------------------------


ROUND3_GENERATION = '''
import functools
import json
from typing import Protocol

from . import other
from .documents import LoopDocumentService

_DOCS = None


class _Resets(Protocol):
    def reset(self, actor, board_id, loop_id): ...


class Failure:
    def __init__(self, host):
        host.documents.reset(None, "", "")


class _Harm:
    def __init__(self, host):
        host.documents.reset(None, "", "")


class _HarmTyped:
    def __init__(self, host: GenerationService) -> None:
        host.documents.reset(None, "", "")


class _HarmDocs:
    def __init__(self, docs):
        docs.reset(None, "", "")


class _Holder:
    def __init__(self, host):
        self.host = host

    def __enter__(self):
        return self.host.documents

    def __exit__(self, *exc):
        return False


def _docs_of2(host):
    return host.documents


def serialize_run(run):
    return run


class RunContext:
    pass


def _swap(_function):
    return lambda host: host.documents.reset(None, "", "")


@_swap
def _harmless(host):
    return host


def _use(host, docs: LoopDocumentService):
    return docs.reset(None, "", "")


class _Base:
    def __init__(self, host):
        host.documents.reset(None, "", "")


class _Child(_Base):
    def __init__(self, host):
        super().__init__(host)


_KEPT = LoopDocumentService(None)


class _Form:
    def __init__(self, name: str):
        self.name = name


class GenerationService:
    _render = staticmethod(_docs_of2)

    def __init__(self, documents: LoopDocumentService):
        global _DOCS
        _DOCS = documents
        self.documents = documents
        self.form: _Form = _Form("x")

    def _finish(self, check):
        return check()

    def probe_annotated_param(self, actor):
        _use(self, None)

    def probe_super_init(self, actor):
        _Child(self)

    def probe_module_value(self, actor):
        _KEPT.reset(actor, "", "")

    def probe_plain_member(self, actor):
        return json.dumps(self.form)

    def probe_closure_handed(self, actor):
        return self._finish(lambda: self.documents.read(1))

    def probe_missing_attribute(self, actor):
        self.documents.missing.reset(actor, "", "")

    def probe_class_attribute(self, actor):
        return self._render(1)

    def _docs_of(self):
        return self.documents

    def _resetter(self) -> _Resets:
        return self.documents

    @classmethod
    def _pass_on(cls, docs):
        return docs

    @_swap
    def _harmless_m(self):
        return None

    def probe_failure(self, actor):
        Failure(self)

    def probe_harm(self, actor):
        _Harm(self)

    def probe_harm_typed(self, actor):
        _HarmTyped(self)

    def probe_holder(self, actor):
        with _Holder(self) as docs:
            docs.reset(actor, "", "")

    def probe_harm_docs(self, actor):
        _HarmDocs(self.documents)

    def probe_method_return(self, actor):
        self._docs_of().reset(actor, "", "")

    def probe_function_return(self, actor):
        _docs_of2(self).reset(actor, "", "")

    def probe_protocol_return(self, actor):
        self._resetter().reset(actor, "", "")

    def probe_class_method(self, actor):
        type(self)._pass_on(self.documents).reset(actor, "", "")

    def probe_match(self, actor):
        match self.documents:
            case docs:
                docs.reset(actor, "", "")

    def probe_lambda_default(self, actor):
        (lambda docs=self.documents: docs.reset(actor, "", ""))()

    def probe_def_default(self, actor):
        def _later(docs=self.documents):
            return docs.reset(actor, "", "")

        _later()

    def probe_global(self, actor):
        _DOCS.reset(actor, "", "")

    def __getattr__(self, name):
        return self.documents.reset

    def probe_fallback(self, actor):
        self.reset(actor, "", "")

    def probe_shadow_function(self, actor):
        serialize_run = lambda host: host.documents.reset(actor, "", "")
        serialize_run(self)

    def probe_shadow_class(self, actor):
        RunContext = lambda host: host.documents.reset(actor, "", "")
        RunContext(self)

    def probe_swapped_function(self, actor):
        _harmless(self)

    def probe_swapped_method(self, actor):
        self._harmless_m()
'''
ROUND3_OTHER = """
class Failure:
    pass
"""
ROUND3_PROBES = (
    "failure",
    "harm",
    "harm_typed",
    "holder",
    "harm_docs",
    "method_return",
    "function_return",
    "protocol_return",
    "class_method",
    "match",
    "lambda_default",
    "def_default",
    "global",
    "fallback",
    "shadow_function",
    "shadow_class",
    "swapped_function",
    "swapped_method",
    "annotated_param",
    "super_init",
    "module_value",
    "plain_member",
    "closure_handed",
    "missing_attribute",
    "class_attribute",
)
ROUND3_TOOLS = "from .documents import LoopDocumentService\n" + "".join(
    f"\n\ndef _probe_{probe}(services, actor, args):\n"
    f"    return services.generation.probe_{probe}(actor)\n"
    for probe in ROUND3_PROBES
) + '''

def _builds_service(services, actor, args):
    return LoopDocumentService(None).reset(actor, "", "")
'''


def _round3_code(root: str = REVIEW_ROOT, **changed: str) -> Code:
    modules = {
        "documents": REVIEW_DOCUMENTS,
        "generation": ROUND3_GENERATION,
        "other": ROUND3_OTHER,
        **changed,
    }
    return build_code({"tools": ROUND3_TOOLS}, root, modules.__getitem__)


def _round3(tool: str, handler: str = "", code: Code | None = None) -> list[str]:
    entry = _entry(tool, handler or f"_{tool}", "loops:write")
    return human_problems([entry], code or _round3_code(), RESETTING, {}, {}, {}, {}, {})


@pytest.mark.parametrize(
    "probe",
    [
        "failure",
        "harm",
        "harm_typed",
        "holder",
        "harm_docs",
        "method_return",
        "function_return",
        "protocol_return",
        "class_method",
        "match",
        "lambda_default",
        "def_default",
        "fallback",
        "annotated_param",
        "super_init",
        "module_value",
    ],
)
def test_a_decision_behind_what_a_body_is_handed_or_a_call_returns_is_reported(
    probe: str,
) -> None:
    """B1: what a class's ``__init__`` is handed, and what ``__enter__`` returns; B2: what a
    method or function returns read from its ``return``, whatever its annotation, a ``match``
    capture, a default, and what ``__getattr__`` gives; a parameter by its annotation, the
    ``__init__`` that ``super().__init__`` runs, and a module-level value."""
    assert _round3(f"probe_{probe}") == [f"probe_{probe} {REACHES_RESET} (AGENTS.md rule 11a)"]


@pytest.mark.parametrize("probe", ["shadow_function", "shadow_class"])
def test_a_local_name_wins_over_the_modules_name(probe: str) -> None:
    """M1: the callee is the local closure, which the guard does not read whole, so the object
    handed to it is reported."""
    (problem,) = _round3(f"probe_{probe}")
    assert problem.startswith(f"probe_{probe} reaches GenerationService.probe_{probe}:")
    assert problem.endswith("which hands the service to a call the guard cannot read")


@pytest.mark.parametrize(
    ("probe", "where"),
    [
        ("swapped_function", "_harmless (@_swap)"),
        ("swapped_method", "GenerationService._harmless_m (@_swap)"),
    ],
)
def test_a_body_under_a_decorator_the_guard_does_not_model_is_reported(
    probe: str, where: str
) -> None:
    """M2."""
    assert _round3(f"probe_{probe}") == [
        f"probe_{probe} reaches {where}, a decorator the guard does not model, which may put "
        "something else in place of the body it reads"
    ]


def test_a_service_stored_in_a_module_global_is_named() -> None:
    """B2: ``global _DOCS; _DOCS = documents``."""
    assert "global generation._DOCS <- LoopDocumentService" in _round3_code().unnamed


def test_a_handler_that_builds_a_service_itself_is_reported() -> None:
    assert _round3("builds_service", "_builds_service") == [
        f"builds_service {REACHES_RESET} (AGENTS.md rule 11a)"
    ]


def test_what_a_listed_value_runs_is_walked() -> None:
    """L1: the value the root hands the store is listed; what it runs reaches a decision."""
    root = (
        REVIEW_ROOT.replace("from .generation", "from .stats import Stats\nfrom .generation")
        .replace(
            "        self.boards.on_write = self.loop_document.read\n",
            "        self.stats = Stats()\n"
            "        self.stats.documents = self.loop_document\n"
            "        self.boards.on_write = self.stats.invalidate\n",
        )
    )
    stats = (
        "class Stats:\n"
        "    def invalidate(self, board_id):\n"
        "        self.documents.reset(None, board_id, '')\n"
    )
    code = _round3_code(root=root, stats=stats)
    entry = "Services:self.boards.on_write <- Stats.invalidate"
    assert entry in code.unnamed
    assert listed_problems(code, {entry: ("Stats.invalidate",)}, [entry], RESETTING) == [
        f"{entry} runs Stats.invalidate, which reaches LoopDocumentService.reset: resetting a scope"
    ]
    assert listed_problems(code, {}, [entry], RESETTING) == [
        f"{entry} is listed without what it runs in LISTED_RUNS"
    ]


@pytest.mark.parametrize("probe", ["plain_member", "closure_handed", "class_attribute"])
def test_what_holds_no_service_or_is_read_in_place_is_not_reported(probe: str) -> None:
    """A class a service only holds a value of is no service; a closure is read where it is
    written; a class attribute holds what its body binds."""
    assert _round3(f"probe_{probe}") == []


def test_an_attribute_no_code_stores_on_a_service_is_reported_where_called() -> None:
    """B2: what comes out of a place of a class that holds a service is lost to the guard."""
    assert _round3("probe_missing_attribute") == [
        "probe_missing_attribute reaches GenerationService.probe_missing_attribute: "
        "self.documents.missing.reset(...), which hands a held service to a call the guard "
        "cannot read"
    ]
