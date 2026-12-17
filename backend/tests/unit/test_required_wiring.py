"""Every part a service needs is given to it when it is built (SE038).

A dependency attached after construction is ``None`` in any composition or test world that forgets
the line, and a service that checks ``is None`` before using it skips the work without a word:
events go unrecorded, a round never starts, a mention is never queued. So:

1. No class in ``app/services`` starts an attribute at ``None`` in its ``__init__`` for something
   to fill in later. The listed exceptions are state the object itself sets (a thread it starts)
   or the slots of the one documented two-phase build, ``LoopWorkflowLinks``, whose every slot
   raises when it is read before the composition root bound it. The list only shrinks.
2. The composition root (``app/services/__init__.py``) assigns nothing into an object it already
   built: a service is complete when its constructor returns. Where two services need each other,
   one of them takes the other through ``LoopWorkflowLinks`` (``bind``) or a smaller object both
   are built from; the listed exception is the storage layer's write hook.

Each guard has fixtures that prove it fails.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.core.context import ActorContext
from app.core.errors import ServiceUnavailable
from app.services.loop_links import LoopWorkflowLinks

BACKEND_ROOT = Path(__file__).resolve().parents[2]
SERVICES = BACKEND_ROOT / "app" / "services"
ROOT = SERVICES / "__init__.py"

_LINKS = (
    "a slot of LoopWorkflowLinks, the documented two-phase build: the composition root binds "
    "every slot once, and reading one before raises ServiceUnavailable"
)
# ``<file>::<Class>.<attribute>`` with why it starts at None; the list only shrinks.
STARTS_EMPTY: dict[str, str] = {
    "app/services/backup_scheduler.py::BackupScheduler._thread": "the timer thread start() opens",
    "app/services/log_store.py::LogHandler.writer_thread": "the id of the thread that writes",
    "app/services/log_store.py::LogStore._thread": "the writer thread start() opens",
    "app/services/loop_links.py::LoopWorkflowLinks._start_generation": _LINKS,
    "app/services/loop_links.py::LoopWorkflowLinks._apply_qa_instructions": _LINKS,
    "app/services/loop_links.py::LoopWorkflowLinks._start_human_view": _LINKS,
}
# ``self.<built>.<attribute>`` the composition root may still set, with why; the list only shrinks.
ROOT_ASSIGNMENTS: dict[str, str] = {
    "self.boards.on_write": (
        "the storage layer's write hook: the stats cache reads through the board unit of work "
        "over the same manager, so the manager is told only once both exist"
    ),
}


def _is_none(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _self_attribute(node: ast.expr) -> str | None:
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    ):
        return node.attr
    return None


def empty_findings(source: str) -> list[str]:
    """``<Class>.<attribute>`` for every attribute an ``__init__`` starts at ``None``."""
    found: list[str] = []
    for cls in ast.walk(ast.parse(source)):
        if not isinstance(cls, ast.ClassDef):
            continue
        for init in cls.body:
            if not isinstance(init, ast.FunctionDef) or init.name != "__init__":
                continue
            for node in ast.walk(init):
                targets: list[ast.expr] = []
                if isinstance(node, ast.AnnAssign) and _is_none(node.value):
                    targets = [node.target]
                elif isinstance(node, ast.Assign) and _is_none(node.value):
                    targets = node.targets
                for target in targets:
                    name = _self_attribute(target)
                    if name is not None:
                        found.append(f"{cls.name}.{name}")
    return found


def late_findings(source: str) -> list[str]:
    """Every ``self.<built>.<attribute>`` a ``Services.__init__`` assigns."""
    found: list[str] = []
    for cls in ast.walk(ast.parse(source)):
        if not isinstance(cls, ast.ClassDef) or cls.name != "Services":
            continue
        for init in cls.body:
            if not isinstance(init, ast.FunctionDef) or init.name != "__init__":
                continue
            for node in ast.walk(init):
                targets: list[ast.expr] = []
                if isinstance(node, ast.Assign):
                    targets = node.targets
                elif isinstance(node, ast.AnnAssign | ast.AugAssign):
                    targets = [node.target]
                found.extend(
                    ast.unparse(target)
                    for target in targets
                    if isinstance(target, ast.Attribute) and _self_attribute(target.value)
                )
    return found


def _modules() -> list[Path]:
    return sorted(SERVICES.rglob("*.py"))


def _relative(path: Path) -> str:
    return path.relative_to(BACKEND_ROOT).as_posix()


@pytest.mark.parametrize("path", _modules(), ids=_relative)
def test_no_service_starts_a_dependency_empty_for_later(path: Path) -> None:
    found = {
        f"{_relative(path)}::{name}" for name in empty_findings(path.read_text(encoding="utf-8"))
    }
    listed = {key for key in STARTS_EMPTY if key.startswith(f"{_relative(path)}::")}
    assert found <= listed, (
        f"an attribute starts at None to be filled in later; take it in the constructor: "
        f"{sorted(found - listed)}"
    )
    assert listed <= found, f"no longer starts at None: remove its exception: {listed - found}"


def test_the_composition_root_assigns_nothing_into_a_built_service() -> None:
    found = late_findings(ROOT.read_text(encoding="utf-8"))
    assert sorted(found) == sorted(ROOT_ASSIGNMENTS), (
        "the composition root sets a part after construction; give it to the constructor: "
        f"{sorted(set(found) - set(ROOT_ASSIGNMENTS))}"
    )


# --- the guards fail where they should ------------------------------------------------------------


def test_the_empty_guard_flags_a_dependency_left_for_later() -> None:
    source = (
        "class A:\n"
        "    def __init__(self, store):\n"
        "        self.store = store\n"
        "        self.events: EventService | None = None\n"
        "        self.runs = None\n"
    )
    assert empty_findings(source) == ["A.events", "A.runs"]


def test_the_empty_guard_accepts_a_dependency_given_at_construction() -> None:
    source = (
        "class A:\n"
        "    def __init__(self, events: EventService, limit: int | None = None):\n"
        "        self.events = events\n"
        "        self.limit = limit\n"
        "    def run(self):\n"
        "        self.last = None\n"
    )
    assert empty_findings(source) == []


def test_the_root_guard_flags_a_part_set_after_construction() -> None:
    source = (
        "class Services:\n"
        "    def __init__(self, settings):\n"
        "        self.comment = CommentService(settings)\n"
        "        self.mention = MentionService(settings)\n"
        "        self.comment.mentions = self.mention\n"
        "        self.links.bind(start=self.mention.start)\n"
    )
    assert late_findings(source) == ["self.comment.mentions"]


def test_every_call_of_the_workflow_links_raises_before_it_is_bound() -> None:
    """The one two-phase build skips nothing either: a call read before the composition root
    bound it is refused, never answered with nothing."""
    links = LoopWorkflowLinks()
    actor = ActorContext(actor_id="a", actor_type="user", actor_name="A")
    with pytest.raises(ServiceUnavailable):
        _ = links.start_generation
    with pytest.raises(ServiceUnavailable):
        _ = links.apply_qa_instructions
    with pytest.raises(ServiceUnavailable):
        links.start_human_view(actor, "board", loop_id="loop", kind="analysis")
