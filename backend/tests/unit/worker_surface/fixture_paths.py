"""Services that hide resetting a scope behind each path a review found, one probe a path."""

from __future__ import annotations

from tests.unit.worker_surface.fixture_services import _entry
from tests.unit.worker_surface.lists import HumanDecision
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.reading import build_code
from tests.unit.worker_surface.rules import human_problems

__all__ = [
    "REACHES_RESET",
    "RESETTING",
    "RESET_DECISION",
    "REVIEW_DOCUMENTS",
    "REVIEW_GENERATION",
    "REVIEW_ROOT",
    "_review",
    "_review_code",
]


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
