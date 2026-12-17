"""Small service modules and handlers the negative fixtures build on, each breaking one rule."""

from __future__ import annotations

import textwrap

from tests.unit.worker_surface.catalogue import Entry
from tests.unit.worker_surface.lists import GATED, HumanDecision
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.reading import build_code
from tests.unit.worker_surface.rules import human_problems

__all__ = [
    "DEEP_QA",
    "EDITOR_REVIEW",
    "FIXTURE_ARCHIVING",
    "FIXTURE_CARDS",
    "FIXTURE_CLOSING",
    "FIXTURE_DECISIONS",
    "FIXTURE_DOCUMENTS",
    "FIXTURE_FINISHING",
    "FIXTURE_HANDLERS",
    "FIXTURE_LOOPS",
    "FIXTURE_PARTS",
    "FIXTURE_ROOT",
    "FIXTURE_STEPS",
    "HANDING_QA",
    "INHERITING_QA",
    "_closing_with",
    "_entry",
    "_fixture_code",
    "_human",
]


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


def _closing_with(close: str) -> str:
    """``DEEP_QA`` with another body of ``_close``."""
    before = """    def _close(self, actor, loop_id):
        self.links.ping(loop_id)
        self.archive.purge(actor, loop_id)
        return self.history.finalize(None, loop_id, actor)
"""
    assert before in DEEP_QA
    return DEEP_QA.replace(before, textwrap.indent(textwrap.dedent(close), "    "))


FIXTURE_ARCHIVING = """
def close(host, actor, loop_id):
    host.archive.purge(actor, loop_id)
"""
