"""Services that hand a decision to a body, or return it from a call, one probe a way."""

from __future__ import annotations

from tests.unit.worker_surface.fixture_paths import RESETTING, REVIEW_DOCUMENTS, REVIEW_ROOT
from tests.unit.worker_surface.fixture_services import _entry
from tests.unit.worker_surface.model import Code
from tests.unit.worker_surface.reading import build_code
from tests.unit.worker_surface.rules import human_problems

__all__ = [
    "_round3",
    "_round3_code",
]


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
