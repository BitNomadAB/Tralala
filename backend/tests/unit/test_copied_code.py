"""The code copied in from another project is listed, marked and under its notice.

AGENTS.md forbids pasted code with one named exception: shadcn/ui components under MIT, added with
shadcn's tool into ``frontend/src/components/ui``. ``tools/deps/copied_code.toml`` lists them.
These tests hold the list to the tree:

- every listed file exists, lies in that folder and opens with the origin line;
- every source file that carries the origin line is listed, so a copied file cannot hide;
- NOTICE holds shadcn's copyright line and MIT permission text beside the Required Notice.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

import pytest
from pydantic import ConfigDict, TypeAdapter, ValidationError, with_config

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
COPIED_CODE = BACKEND_ROOT / "tools" / "deps" / "copied_code.toml"
NOTICE = REPO_ROOT / "NOTICE"

# The only folder copied components may live in, and the sources searched for unlisted ones.
COMPONENT_FOLDER = "frontend/src/components/ui/"
SOURCE_FOLDER = "frontend/src"
SOURCE_SUFFIXES = {".ts", ".tsx", ".css"}
MARKER = "Origin: shadcn/ui"

# What NOTICE must keep: the project's own line, and shadcn's notice and licence in full.
REQUIRED_NOTICE = "Required Notice: Copyright 2026 BitNomad AB (https://bitnomad.se)"
SHADCN_NOTICE = (
    "Copyright (c) 2023 shadcn",
    "Permission is hereby granted, free of charge, to any person obtaining a copy",
    "The above copyright notice and this permission notice shall be included in all",
    'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR',
)


@dataclass(frozen=True)
class CopiedCode:
    origin: str
    files: tuple[str, ...]


@with_config(ConfigDict(extra="forbid", strict=True))
class _CopiedCodeData(TypedDict):
    origin: str
    files: list[str]


_COPIED_CODE = TypeAdapter(_CopiedCodeData)


def parse(text: str) -> CopiedCode:
    data = _COPIED_CODE.validate_python(tomllib.loads(text))
    if MARKER not in data["origin"]:
        raise ValueError(f"origin must name {MARKER!r}")
    return CopiedCode(data["origin"], tuple(data["files"]))


def _first_line(path: Path) -> str:
    return path.read_text(encoding="utf-8").split("\n", 1)[0].rstrip("\r")


def listed_problems(copied: CopiedCode, root: Path) -> list[str]:
    problems: list[str] = []
    for name in copied.files:
        path = root / name
        if not name.startswith(COMPONENT_FOLDER):
            problems.append(f"{name}: copied code lives only in {COMPONENT_FOLDER}")
        elif not path.is_file():
            problems.append(f"{name}: listed but not a file")
        elif _first_line(path) != copied.origin:
            problems.append(f"{name}: its first line is not the origin line")
    if len(set(copied.files)) != len(copied.files):
        problems.append("a file is listed twice")
    return problems


def unlisted_problems(copied: CopiedCode, root: Path) -> list[str]:
    listed = set(copied.files)
    return [
        f"{name}: carries the origin line but is not listed"
        for path in sorted((root / SOURCE_FOLDER).rglob("*"))
        if path.suffix in SOURCE_SUFFIXES
        and "node_modules" not in path.parts
        and MARKER in path.read_text(encoding="utf-8")
        and (name := path.relative_to(root).as_posix()) not in listed
    ]


def notice_problems(notice: str) -> list[str]:
    return [
        f"NOTICE lacks {line!r}" for line in (REQUIRED_NOTICE, *SHADCN_NOTICE) if line not in notice
    ]


# --- the repository ------------------------------------------------------------------------------


COPIED = parse(COPIED_CODE.read_text(encoding="utf-8"))


def test_every_listed_file_exists_and_carries_the_origin_line() -> None:
    problems = listed_problems(COPIED, REPO_ROOT)
    assert problems == [], "fix tools/deps/copied_code.toml:\n" + "\n".join(problems)


def test_every_file_with_the_origin_line_is_listed() -> None:
    problems = unlisted_problems(COPIED, REPO_ROOT)
    assert problems == [], "list it in tools/deps/copied_code.toml:\n" + "\n".join(problems)


def test_notice_holds_shadcns_licence_beside_the_required_notice() -> None:
    assert notice_problems(NOTICE.read_text(encoding="utf-8")) == []


# --- the checks catch what they are for -----------------------------------------------------------


ORIGIN = "// Origin: shadcn/ui, MIT License; see NOTICE."


def _tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(text.encode("utf-8"))
    return root


def test_a_marked_listed_file_passes(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"frontend/src/components/ui/a.tsx": f"{ORIGIN}\nexport {{}}\n"})
    copied = CopiedCode(ORIGIN, ("frontend/src/components/ui/a.tsx",))
    assert listed_problems(copied, root) == []
    assert unlisted_problems(copied, root) == []


def test_the_list_check_flags_a_missing_unmarked_misplaced_or_repeated_file(
    tmp_path: Path,
) -> None:
    root = _tree(
        tmp_path,
        {
            "frontend/src/components/ui/plain.tsx": "export {}\n",
            "frontend/src/lib/elsewhere.ts": f"{ORIGIN}\n",
        },
    )
    files = (
        "frontend/src/components/ui/gone.tsx",
        "frontend/src/components/ui/plain.tsx",
        "frontend/src/lib/elsewhere.ts",
        "frontend/src/components/ui/plain.tsx",
    )
    assert listed_problems(CopiedCode(ORIGIN, files), root) == [
        "frontend/src/components/ui/gone.tsx: listed but not a file",
        "frontend/src/components/ui/plain.tsx: its first line is not the origin line",
        "frontend/src/lib/elsewhere.ts: copied code lives only in frontend/src/components/ui/",
        "frontend/src/components/ui/plain.tsx: its first line is not the origin line",
        "a file is listed twice",
    ]


def test_the_tree_check_flags_a_marked_file_that_is_not_listed(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"frontend/src/components/ui/hidden.tsx": f"{ORIGIN}\n"})
    assert unlisted_problems(CopiedCode(ORIGIN, ()), root) == [
        "frontend/src/components/ui/hidden.tsx: carries the origin line but is not listed"
    ]


def test_the_notice_check_flags_a_missing_licence() -> None:
    assert notice_problems(f"{REQUIRED_NOTICE}\n") == [
        f"NOTICE lacks {line!r}" for line in SHADCN_NOTICE
    ]


@pytest.mark.parametrize(
    "text",
    [
        'origin = "// from somewhere"\nfiles = []\n',
        'origin = "// Origin: shadcn/ui"\nfiles = "a.tsx"\n',
        'origin = "// Origin: shadcn/ui"\nfiles = [1]\n',
        'origin = "// Origin: shadcn/ui"\nfiles = []\nlicence = "MIT"\n',
    ],
)
def test_a_malformed_list_is_refused(text: str) -> None:
    with pytest.raises((ValidationError, ValueError)):
        parse(text)
