"""The lists: what the guard cannot name, what is handed off, what the listed values run, and
the kept decorators."""

from __future__ import annotations

from tests.unit.worker_surface.fixture_bodies import _round3_code
from tests.unit.worker_surface.fixture_members import HOLDING_HISTORY, _changed, _holding_code
from tests.unit.worker_surface.fixture_paths import RESETTING, REVIEW_ROOT, _review_code
from tests.unit.worker_surface.held import NOTHING, Held
from tests.unit.worker_surface.library import ROOT_MODULE, _module_closure
from tests.unit.worker_surface.lists import HANDED_OFF, KEPT_DECORATORS, LISTED_RUNS, UNNAMED
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.reading import build_code
from tests.unit.worker_surface.rules import handed_off_problems, listed_problems, unnamed_problems
from tests.unit.worker_surface.walking import _decorator_name, walk_through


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


def test_an_attribute_built_from_a_service_is_named_whatever_its_annotation() -> None:
    """R7: ``functools.partial(documents.reset)`` under ``functools.partial[object]``."""
    code = _review_code()
    key = "GenerationService._wipe <- generation:functools.partial(documents.reset)"
    assert key in code.unnamed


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


def test_a_service_stored_in_a_module_global_is_named() -> None:
    """B2: ``global _DOCS; _DOCS = documents``."""
    assert "global generation._DOCS <- LoopDocumentService" in _round3_code().unnamed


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
