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
   the guard follows the service methods all the way down, through ``self.<method>``, through
   ``self.<attribute>.<method>`` of a service ``__init__`` stores, and into a module-level
   function of a service module that a method hands its ``self`` to, where the parameter that
   received it stands for ``self`` (``reached_through``), so a decision a reached method hands to
   another service is found however deep it is, also when the method's body lives in a function
   beside the class. A rule-11a
   method reached below an exception by design is named in ``REACHED_BY_DESIGN`` with its reason
   and holds only while it opens with its Fasttrack branch: today only finalizing a Loop, which a
   close through a Fasttrack key reaches.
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
    homes: Mapping[str, str]  # class -> the service module that defines it
    library: Library  # the service modules, for the functions a method hands its `self` to


@dataclass(frozen=True, slots=True)
class Reach:
    """What one handler does, read from its body and from the bodies it hands the actor to."""

    opening: frozenset[str]  # scopes checked by the opening `actor.require` statements
    checked: frozenset[str]  # every scope an `actor.require` in those bodies names
    methods: frozenset[str]  # every service method reached, as "Class.method"
    problems: tuple[str, ...]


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


def build_code(catalogue: Sequence[str], root: str, read_module: Callable[[str], str]) -> Code:
    """The catalogue's functions, the composition root, and every service class it builds or one
    of those holds, followed until no new class turns up."""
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
        tree = library.tree(module)
        if tree is None:
            continue
        siblings = _sibling_classes(tree, module)
        for node in tree.body:
            if not (isinstance(node, ast.ClassDef) and node.name == class_name):
                continue
            homes[class_name] = module
            for item in node.body:
                if not isinstance(item, Function):
                    continue
                methods[f"{class_name}.{item.name}"] = item
                if item.name != "__init__":
                    continue
                held = {
                    attribute: held_class
                    for attribute, held_class in held_by(item).items()
                    if held_class in siblings
                }
                members[class_name] = held
                for held_class in held.values():
                    where.setdefault(held_class, siblings[held_class])
                    pending.append(held_class)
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


def held_call(code: Code, owner: str, call: ast.Call, host: str = "self") -> str | None:
    """``self.<method>(...)`` or ``self.<attribute>.<method>(...)`` in a method of ``owner``, as
    "Class.method"; None for anything else or for an attribute that holds no service. In a
    function the method handed its ``self`` to, ``host`` is the parameter that received it."""
    func = call.func
    if not isinstance(func, ast.Attribute):
        return None
    holder = func.value
    if isinstance(holder, ast.Name) and holder.id == host:
        return f"{owner}.{func.attr}"
    if (
        isinstance(holder, ast.Attribute)
        and isinstance(holder.value, ast.Name)
        and holder.value.id == host
    ):
        held = code.members.get(owner, {}).get(holder.attr)
        return None if held is None else f"{held}.{func.attr}"
    return None


@dataclass(frozen=True, slots=True)
class Body:
    """A body the walk reads for a service: a method, or a module-level function that a method
    handed its ``self`` to."""

    owner: str  # the service class whose object the body holds
    host: str  # the name it holds it under: "self", or the parameter that received it
    module: str  # the service module the body is in
    name: str  # "Class.method" of a method, the function's own name otherwise
    is_method: bool


def _method_body(code: Code, key: str) -> Body:
    owner = key.split(".", 1)[0]
    return Body(owner, "self", code.homes.get(owner, ""), key, True)


def _function_of(code: Code, body: Body) -> Function | None:
    if body.is_method:
        return code.methods.get(body.name)
    names = code.library.names(body.module)
    return None if names is None else names.functions.get(body.name)


def handed_to(code: Code, body: Body, call: ast.Call) -> Body | None:
    """The module-level function of a service module that ``call`` hands the body's service
    object to, as ``function(self, ...)``, ``module.function(self, ...)`` or by keyword, with the
    parameter that receives it; None when the call hands it to nothing the guard can read."""
    func = call.func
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
    host = _receiver(call, function, body.host, 0)
    return None if host is None else Body(body.owner, host, module, function.name, False)


def reached_through(code: Code, methods: Iterable[str]) -> frozenset[str]:
    """``methods`` and every service method they reach through ``self``, all the way down: a
    method of their own class (``self.<method>``), a method of a service they hold
    (``self.<attribute>.<method>``), and whatever a module-level function reaches the same way
    through the parameter a method handed its ``self`` to (``handed_to``, which may hand it on),
    each body read once."""
    pending = [_method_body(code, key) for key in methods]
    seen: set[Body] = set()
    while pending:
        body = pending.pop()
        function = _function_of(code, body)
        if body in seen or function is None:
            continue
        seen.add(body)
        for call in _calls(function):
            target = held_call(code, body.owner, call, body.host)
            if target is not None:
                pending.append(_method_body(code, target))
                continue
            handed = handed_to(code, body, call)
            if handed is not None:
                pending.append(handed)
    return frozenset(body.name for body in seen if body.is_method)


def reach(code: Code, handler: str) -> Reach:
    """Follow the handler into catalogue-module helpers and into the service methods it calls:
    one level for its scopes (rule 3), and all the way down through ``self`` for the methods it
    reaches (rule 4, ``reached_through``)."""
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
    return Reach(
        frozenset(opening), frozenset(checked), reached_through(code, methods), tuple(problems)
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
        for method in sorted(reach(code, entry.handler).methods):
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


def test_a_function_the_guard_cannot_read_ends_the_walk_there() -> None:
    code = _fixture_code(qa=HANDING_QA, closing=FIXTURE_CLOSING)  # no module `steps`
    assert reached_through(code, ["LoopQaService.accept_implementation"]) == {
        "LoopQaService.accept_implementation",
        "LoopQaService._close",
        "LoopQaService._finish",
        "LoopHistoryService.finalize",
    }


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
