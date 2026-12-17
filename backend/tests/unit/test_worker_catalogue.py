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
fixtures run the same functions on small sources that each break one rule. The reader and the rules
live in ``tests/unit/worker_surface/``; this file holds the catalogue's checks, and the files beside
it (``test_worker_catalogue_*.py``) the scopes, the decisions, the lists and the reader's own
fixtures, grouped by what they guard. The real tree is read once per session (the ``code`` fixture
in ``conftest.py``).
"""

from __future__ import annotations

from app.api.llms_documents import tools_md
from app.api.mcp import tool_list
from app.core.config import Settings
from app.core.context import ActorContext
from app.services.agent_tools import AgentTool
from tests.unit.worker_surface.catalogue import (
    BACKEND_ROOT,
    CATALOGUE,
    EVERY_SCOPE,
    UNIT_ROOT,
    handler_name,
)
from tests.unit.worker_surface.fixture_services import _entry, _fixture_code
from tests.unit.worker_surface.lists import UNTESTED_TOOLS
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.rules import (
    TOOLS_DOCUMENT,
    coverage_problems,
    documentation_problems,
    handler_problems,
)

# This guard's own test files, which name the tools in their fixtures.
GUARD_FILES = "test_worker_catalogue"


def unit_test_sources() -> dict[str, str]:
    return {
        path.relative_to(BACKEND_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(UNIT_ROOT.rglob("test_*.py"))
        if not path.name.startswith(GUARD_FILES) and "__pycache__" not in path.parts
    }


def test_every_tool_has_a_handler_the_guard_can_read(code: Code) -> None:
    assert handler_problems(CATALOGUE, code) == []


def test_every_tool_is_in_the_tools_document_and_tools_list(settings: Settings) -> None:
    problems = documentation_problems(CATALOGUE, tools_md(settings), tool_list(EVERY_SCOPE))
    assert problems == []


def test_tools_list_offers_nothing_without_a_scope() -> None:
    nobody = ActorContext(actor_id="agent-2", actor_type="agent", actor_name="idle")
    assert tool_list(nobody) == []


def test_every_tool_is_named_by_a_unit_test() -> None:
    assert coverage_problems(CATALOGUE, unit_test_sources(), UNTESTED_TOOLS) == []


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
