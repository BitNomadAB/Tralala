"""Services whose members are handed a decision in each way the composition root can hand one."""

from __future__ import annotations

from tests.unit.worker_surface.fixture_services import _entry
from tests.unit.worker_surface.lists import HumanDecision
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.reading import build_code
from tests.unit.worker_surface.rules import human_problems

__all__ = [
    "HOLDING_HISTORY",
    "HOLDING_ROOT",
    "HOLDING_WORK",
    "PATHS",
    "_changed",
    "_holding_code",
    "_holding_problems",
]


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
