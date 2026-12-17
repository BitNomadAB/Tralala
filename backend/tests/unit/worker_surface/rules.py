"""The guard's rules, each a function over catalogue entries and source text."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping, Sequence

from tests.unit.worker_surface.bodies import _parameters
from tests.unit.worker_surface.catalogue import CATALOGUE_MODULE, Entry
from tests.unit.worker_surface.lists import (
    EDITOR_DECISIONS,
    FASTTRACK_DECISIONS,
    GATED,
    HANDED_OFF,
    HUMAN_DECISIONS,
    REACHED_BY_DESIGN,
    HumanDecision,
)
from tests.unit.worker_surface.model import Code, Walked
from tests.unit.worker_surface.openings import (
    EDITOR_CHECK,
    FASTTRACK_CHECK,
    _enforces_fasttrack_board_gate,
    _opens_with_editor_check,
    _opens_with_fasttrack_check,
    _opens_with_require_human,
    opens_with_fasttrack_branch,
    refuses_a_token,
)
from tests.unit.worker_surface.reach import reach
from tests.unit.worker_surface.walking import walk_through

__all__ = [
    "TOOLS_DOCUMENT",
    "coverage_problems",
    "documentation_problems",
    "handed_off_problems",
    "handler_problems",
    "human_problems",
    "listed_problems",
    "rule_11a_decisions",
    "scope_problems",
    "unnamed_problems",
]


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
