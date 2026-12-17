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
   ``require_person_or_fasttrack_decision`` given the board's ``workflow_mode``). For this rule
   the guard follows the service methods down through the service object (``walk_through``):
   ``self.<method>`` and ``self.<attribute>.<method>`` of a service ``__init__`` stores, called
   or only named (a bound method passed on as a value), the methods a class inherits from a
   class of a service module and what every ``__init__`` up that line stores included; and into
   a function or method that is handed the object or a service it holds (``close(self, ...)``,
   ``store(plans=self.plans)``), where the parameter that received it stands for it. A function
   beside a class that opens with ``require_human`` is reported like a method. Three things are
   a problem, never a silent end of the walk: a call that is handed the service object itself
   and that the guard cannot read, a call to a replaced base method (``super().<method>``), and
   a handler or helper that takes ``services.<attribute>`` other than to call a method on it. A
   rule-11a method reached below an exception by design is named in ``REACHED_BY_DESIGN`` with
   its reason and holds only while it opens with its Fasttrack branch: today only finalizing a
   Loop, which a close through a Fasttrack key reaches.

   What the walk does not read, so a decision behind it is not found by this rule: a service held
   under a ``Protocol`` or an unannotated name (the walk stops at the Protocol's own empty
   methods), a callable injected as a value (``bind(...)``, a function passed to ``__init__``), a
   service held by an object that is not a service (a context or a value built in a method), a
   held service handed to a call the guard cannot read, a service reached through a local name
   other than the one that received it (``plans = self.plans``, a name bound again), a property
   that returns a service, a method called on its class (``Service.method(self.held, ...)``), an
   annotation that is not ``T`` or ``T | None`` (``Optional[T]``, a quoted name), and dynamic
   access (``getattr``). Classes are known by name alone, the first module that names one, and a
   class with several bases is read base by base in the order written, not in Python's own
   order; no service class has two service bases today. ``refuses_a_token`` and
   ``_enforces_fasttrack_board_gate`` look for their check in the method and the methods of its
   class it calls, anywhere in them, not in the functions beside it. And a decision is known by
   the method that takes it: one written straight through a repository inside another method
   (the POC decisions an acceptance marks OK, the approval an execution policy gives) is that
   method's own, and is held by naming that method. The names listed per decision in
   ``HUMAN_DECISIONS`` still hold a tool that calls one directly.
5. **Tested.** A unit test other than this guard names the tool (its name as a string literal) or
   its handler (imported from, or read as an attribute of, the catalogue module). ``UNTESTED_TOOLS``
   lists the exceptions with their reason; an exception that is no longer needed fails.

Every rule is a function over plain data (catalogue entries and source text), so the negative
fixtures at the bottom run the same functions on small sources that each break one rule.
"""

from __future__ import annotations

import ast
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


class Library:
    """The service modules, each read and parsed once, when it is first asked for."""

    def __init__(self, read_module: Callable[[str], str]) -> None:
        self._read = read_module
        self._trees: dict[str, ast.Module | None] = {}
        self._names: dict[str, ModuleNames | None] = {}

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


@dataclass(frozen=True, slots=True)
class Code:
    """The syntax the guard reads: the catalogue module, the composition root and the services."""

    functions: Mapping[str, Function]  # module-level functions of the catalogue module's files
    services: Mapping[str, str]  # `Services` attribute -> the class it is built from
    # "Class.method" of every class the composition root builds and of every service class one of
    # them holds (followed transitively through `members`)
    methods: Mapping[str, Function]
    # class -> `self` attribute -> the service class `__init__` stores there
    members: Mapping[str, Mapping[str, str]]
    # "Class.method" -> the service module its body is in: the class's own, or a base class's
    homes: Mapping[str, str]
    library: Library  # the service modules, for the functions a method hands its `self` to


@dataclass(frozen=True, slots=True)
class Reach:
    """What one handler does, read from its body and from the bodies it hands the actor to."""

    opening: frozenset[str]  # scopes checked by the opening `actor.require` statements
    checked: frozenset[str]  # every scope an `actor.require` in those bodies names
    methods: frozenset[str]  # every service method reached, as "Class.method"
    problems: tuple[str, ...]
    beside: tuple[Body, ...] = ()  # the functions beside a class the walk read for a service
    unread: tuple[str, ...] = ()  # where a service is handed to a call the guard cannot read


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
        if not (isinstance(node, ast.ClassDef) and node.name == "Services"):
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


def _annotated(annotation: ast.expr | None) -> str | None:
    """The class an annotation names: ``T``, or the ``T`` of ``T | None``."""
    if isinstance(annotation, ast.Name):
        return annotation.id
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        for side in (annotation.left, annotation.right):
            if isinstance(side, ast.Name):
                return side.id
    return None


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


def lineage(
    library: Library, module: str, class_name: str
) -> list[tuple[str, ast.ClassDef, dict[str, str]]]:
    """The class and the base classes the guard can read, nearest first (the class, then each
    base in the order it is named, a base's own bases before the next one): the module that
    defines each, its syntax and the classes that module names. A base that is not a class of a
    service module (``Protocol``, a class of another package) is left out."""
    found: list[tuple[str, ast.ClassDef, dict[str, str]]] = []
    pending = [(module, class_name)]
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
        siblings = _sibling_classes(tree, home)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == name:
                found.append((home, node, siblings))
                pending[:0] = [
                    (siblings[base.id], base.id)
                    for base in node.bases
                    if isinstance(base, ast.Name) and base.id in siblings
                ]
    return found


def build_code(catalogue: Sequence[str], root: str, read_module: Callable[[str], str]) -> Code:
    """The catalogue's functions, the composition root, and every service class it builds or one
    of those holds, followed until no new class turns up. A class has the methods it defines and
    the ones it inherits (``lineage``), the nearest definition of each, and holds what any
    ``__init__`` up that line stores."""
    functions: dict[str, Function] = {}
    for source in catalogue:
        functions.update(module_functions(source))
    attributes, imported = composition(root)
    where: dict[str, str] = dict(imported)
    library = Library(read_module)
    methods: dict[str, Function] = {}
    members: dict[str, Mapping[str, str]] = {}
    homes: dict[str, str] = {}
    pending = sorted(set(attributes.values()))
    read: set[str] = set()
    while pending:
        class_name = pending.pop(0)
        module = where.get(class_name)
        if class_name in read or module is None:
            continue  # built from elsewhere (storage, repositories); reach() reports a call to it
        read.add(class_name)
        held: dict[str, str] | None = None
        for home, node, siblings in lineage(library, module, class_name):
            for item in node.body:
                if not isinstance(item, Function):
                    continue
                if item.name == "__init__":
                    # Every `__init__` up the line may store a service (`super().__init__(...)`
                    # runs the next one); the nearest class to store an attribute names it.
                    held = {} if held is None else held
                    for attribute, held_class in held_by(item).items():
                        if held_class in siblings and attribute not in held:
                            held[attribute] = held_class
                            where.setdefault(held_class, siblings[held_class])
                            pending.append(held_class)
                if f"{class_name}.{item.name}" in methods:
                    continue  # a nearer class defines it
                methods[f"{class_name}.{item.name}"] = item
                homes[f"{class_name}.{item.name}"] = home
        if held is not None:
            members[class_name] = held
    return Code(functions, attributes, methods, members, homes, library)


def read_service_module(module: str) -> str:
    return (SERVICES_ROOT / f"{module}.py").read_text(encoding="utf-8")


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


def _service_call(call: ast.Call, services: str | None) -> tuple[str, str] | None:
    """`services.<attribute>.<method>(...)` as (attribute, method)."""
    func = call.func
    if (
        services is not None
        and isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Attribute)
        and isinstance(func.value.value, ast.Name)
        and func.value.value.id == services
    ):
        return func.value.attr, func.attr
    return None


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


def held_method(code: Code, body: Body, reference: ast.Attribute) -> str | None:
    """``host.<method>`` or ``host.<attribute>.<method>`` in a body, as the "Class.method" the
    guard read; None for anything else, for an attribute that holds no service and for a name
    that is no method of the class."""
    holder = reference.value
    key: str | None = None
    if isinstance(holder, ast.Name) and holder.id == body.host:
        key = f"{body.owner}.{reference.attr}"
    elif (
        isinstance(holder, ast.Attribute)
        and isinstance(holder.value, ast.Name)
        and holder.value.id == body.host
    ):
        held = code.members.get(body.owner, {}).get(holder.attr)
        key = None if held is None else f"{held}.{reference.attr}"
    return key if key in code.methods else None


def _method_body(code: Code, key: str, host: str = "self") -> Body:
    return Body(key.split(".", 1)[0], host, code.homes.get(key, ""), key, True)


def _function_of(code: Code, body: Body) -> Function | None:
    if body.is_method:
        return code.methods.get(body.name)
    names = code.library.names(body.module)
    return None if names is None else names.functions.get(body.name)


def _stands_for(code: Code, body: Body, value: ast.expr) -> str | None:
    """The service class ``value`` is an object of in the body: the host itself, or a service
    the host's class holds (``host.<attribute>``)."""
    if isinstance(value, ast.Name) and value.id == body.host:
        return body.owner
    if (
        isinstance(value, ast.Attribute)
        and isinstance(value.value, ast.Name)
        and value.value.id == body.host
    ):
        return code.members.get(body.owner, {}).get(value.attr)
    return None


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


def _callee(code: Code, body: Body, call: ast.Call) -> tuple[Body, Function, int] | None:
    """What ``call`` runs, when the guard can read it: a service method (``host.<method>``,
    ``host.<attribute>.<method>``), or a module-level function of a service module, named
    directly (``function(...)``, however it was imported) or through its module
    (``module.function(...)``). With the body it would be read as before anything is handed to
    it, and the number of leading parameters the call does not fill (a method's ``self``)."""
    func = call.func
    if isinstance(func, ast.Attribute):
        key = held_method(code, body, func)
        if key is not None:
            method = code.methods[key]
            return _method_body(code, key), method, 0 if _is_static(method) else 1
    found: tuple[str, Function] | None = None
    if isinstance(func, ast.Name):
        found = code.library.function(body.module, func.id)
    elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        names = code.library.names(body.module)
        sibling = None if names is None else names.modules.get(func.value.id)
        if sibling is not None:
            found = code.library.function(sibling, func.attr)
    if found is None:
        return None
    module, function = found
    return Body("", "", module, function.name, False), function, 0


def handed_to(code: Code, body: Body, call: ast.Call) -> list[tuple[ast.expr, Body]]:
    """The bodies ``call`` hands a service object to, each with the argument that carries it:
    the body's own service (``function(self, ...)``) or one it holds
    (``function(plans=self.plans)``), positionally or by keyword, to a function or a method the
    guard can read (``_callee``). In the body it arrives in, the parameter that received it stands
    for an object of that service class."""
    callee = _callee(code, body, call)
    if callee is None:
        return []
    target, function, offset = callee
    return [
        (value, Body(owner, parameter, target.module, target.name, target.is_method))
        for value, parameter in _bindings(call, function, offset)
        if (owner := _stands_for(code, body, value)) is not None
    ]


def _is_static(function: Function) -> bool:
    return any(
        isinstance(decorator, ast.Name) and decorator.id == "staticmethod"
        for decorator in function.decorator_list
    )


# Calls that look at an object and run nothing of it.
LOOKS_ONLY = frozenset({"isinstance", "id", "type", "repr", "str"})


def _hands_its_host(body: Body, call: ast.Call) -> list[ast.expr]:
    """The arguments of ``call`` that are the body's service object itself, or that unpack
    something it is in (``*parts``, ``**options``), which the guard cannot bind to a parameter."""
    if isinstance(call.func, ast.Name) and call.func.id in LOOKS_ONLY:
        return []
    named = (*call.args, *(keyword.value for keyword in call.keywords if keyword.arg))
    unpacked = (
        *(argument for argument in call.args if isinstance(argument, ast.Starred)),
        *(keyword.value for keyword in call.keywords if keyword.arg is None),
    )
    return [
        *(value for value in named if isinstance(value, ast.Name) and value.id == body.host),
        *(
            value
            for value in unpacked
            if any(isinstance(node, ast.Name) and node.id == body.host for node in ast.walk(value))
        ),
    ]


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


def walk_through(code: Code, methods: Iterable[str]) -> Walked:
    """``methods`` and everything they reach through the service object, all the way down, each
    body read once per name that stands for a service in it:

    - a method of the object's class or of a service it holds that the body names,
      ``self.<method>`` and ``self.<attribute>.<method>``, called or only named (a bound method
      passed on as a value is run by whoever takes it), inherited methods included;
    - a function or method the body hands the object, or a service it holds, to (``handed_to``),
      which reaches the same way through the parameter that received it and may hand it on.

    A call that is handed the service object itself and that the guard cannot read (a callee
    it has no source of, an unpacked argument) and a call to a replaced base method
    (``super().<method>``) end the walk there and are named in ``unread``, so the guard never
    passes in silence on them."""
    pending = [_method_body(code, key) for key in methods]
    seen: set[Body] = set()
    unread: set[str] = set()
    while pending:
        body = pending.pop()
        function = _function_of(code, body)
        if body in seen or function is None:
            continue
        seen.add(body)
        for node in ast.walk(function):
            if isinstance(node, ast.Attribute):
                key = held_method(code, body, node)
                if key is not None:
                    pending.append(_method_body(code, key))
            if not isinstance(node, ast.Call):
                continue
            handed = handed_to(code, body, node)
            pending += [new for _, new in handed]
            followed = [value for value, _ in handed]
            if _calls_a_base(node) or any(
                all(value is not other for other in followed)
                for value in _hands_its_host(body, node)
            ):
                unread.add(f"{body.name}:{node.lineno}")
    return Walked(
        frozenset(body.name for body in seen if body.is_method),
        tuple(sorted({body for body in seen if not body.is_method}, key=_body_order)),
        tuple(sorted(unread)),
    )


def _body_order(body: Body) -> tuple[str, str, str, str]:
    return (body.module, body.name, body.owner, body.host)


def reached_through(code: Code, methods: Iterable[str]) -> frozenset[str]:
    """Every service method ``walk_through`` reads from ``methods``."""
    return walk_through(code, methods).methods


def _taken_as_values(
    code: Code, function: Function, name: str, services: str | None
) -> list[str]:
    """A handler or helper reaches a service only by calling a method on it,
    ``services.<attribute>.<method>(...)``. A service taken any other way (kept under a name,
    handed to a function, reached into, a method taken without calling it) is a problem: the
    guard would not see what is called on it."""
    if services is None:
        return []
    called = {
        id(call.func.value)
        for call in _calls(function)
        if isinstance(call.func, ast.Attribute) and _service_call(call, services) is not None
    }
    return [
        f"{name}:{node.lineno} takes services.{node.attr} other than to call a method on it, "
        "which the guard cannot follow"
        for node in ast.walk(function)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == services
        and node.attr in code.services
        and id(node) not in called
    ]


def reach(code: Code, handler: str) -> Reach:
    """Follow the handler into catalogue-module helpers and into the service methods it calls:
    one level for its scopes (rule 3), and all the way down through ``self`` for the methods it
    reaches (rule 4, ``walk_through``)."""
    opening: set[str] = set()
    checked: set[str] = set()
    methods: set[str] = set()
    problems: list[str] = []
    parameters = _parameters(code.functions[handler])
    pending: list[tuple[str, str | None, str | None]] = [(handler, parameters[0], parameters[1])]
    seen: set[tuple[str, str | None, str | None]] = set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        name, services, actor = current
        function = code.functions[name]
        if actor is not None:
            opening |= _opening_scopes(function, actor)
            found, unreadable = _required(function, actor, name)
            checked |= found
            problems += unreadable
        problems += _taken_as_values(code, function, name, services)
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
                if bound is not None:
                    opening |= _opening_scopes(method, bound)
                    found, unreadable = _required(method, bound, key)
                    checked |= found
                    problems += unreadable
            elif isinstance(call.func, ast.Name) and call.func.id in code.functions:
                helper = code.functions[call.func.id]
                pending.append(
                    (
                        call.func.id,
                        _receiver(call, helper, services, 0),
                        _receiver(call, helper, actor, 0),
                    )
                )
    walked = walk_through(code, methods)
    return Reach(
        frozenset(opening),
        frozenset(checked),
        walked.methods,
        tuple(problems),
        walked.beside,
        walked.unread,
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
) -> list[str]:
    reserved: dict[str, str] = {}
    for decision in decisions:
        for method in decision.methods:
            reserved.setdefault(method, decision.action)
    excepted = [
        method
        for mapping in (editor, fasttrack, by_design)
        for methods in mapping.values()
        for method in sorted(methods)
    ]
    problems = [
        f"the rule-11a list names {method}, which the services no longer define"
        for method in dict.fromkeys([*reserved, *gated, *excepted])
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
        allowed_editor = editor.get(entry.name, frozenset[str]())
        allowed_fasttrack = fasttrack.get(entry.name, frozenset[str]())
        designed = by_design.get(entry.name, {})
        found = reach(code, entry.handler)
        for method in sorted(found.methods):
            if method in allowed_editor:
                if not _opens_with_editor_check(code.methods[method]):
                    problems.append(
                        f"{entry.name} reaches {method}, which no longer opens with "
                        f"{EDITOR_CHECK} (the exception for deciding in the editor)"
                    )
            elif method in allowed_fasttrack:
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
            elif method in designed:
                if not opens_with_fasttrack_branch(code.methods[method]):
                    problems.append(
                        f"{entry.name} reaches {method}, which no longer opens with its Fasttrack "
                        f"branch ({FASTTRACK_CHECK} with workflow_mode, else require_human)"
                    )
            elif method in gated:
                if not refuses_a_token(code, method):
                    problems.append(
                        f"{entry.name} reaches {method}, which no longer refuses a token for "
                        f"{gated[method]} (AGENTS.md rule 11a)"
                    )
            elif method in reserved:
                problems.append(
                    f"{entry.name} reaches {method}: {reserved[method]} is a person's decision "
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
        [path.read_text(encoding="utf-8") for path in CATALOGUE_FILES],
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
