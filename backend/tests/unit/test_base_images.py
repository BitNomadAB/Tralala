"""The images start from exact base images, and Dependabot proposes new ones.

A tag such as ``python:3.13-slim`` moves under its name, so two builds of one commit could start
from different bases. Every ``FROM`` names its tag for the reader and its digest for the build
(``image:tag@sha256:...``), and Dependabot's ``docker`` entries propose the next digest the same way
it proposes library updates.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DOCKERFILES = ("backend/Dockerfile", "frontend/Dockerfile")
DEPENDABOT = REPO_ROOT / ".github" / "dependabot.yml"

_FROM = re.compile(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", re.MULTILINE | re.IGNORECASE)
_PINNED = re.compile(r"^[a-z0-9./_-]+:[\w.-]+@sha256:[0-9a-f]{64}$")
_ENTRY = re.compile(r"^\s*-\s*package-ecosystem:\s*(\S+)\s*\n\s*directory:\s*(\S+)", re.MULTILINE)


def _base_images(dockerfile: str) -> list[str]:
    text = (REPO_ROOT / dockerfile).read_text(encoding="utf-8")
    stages: set[str] = set()
    images: list[str] = []
    for line in text.splitlines():
        match = _FROM.match(line)
        if match is None:
            continue
        image = match.group(1)
        alias = re.search(r"\sAS\s+(\S+)\s*$", line, re.IGNORECASE)
        if image not in stages:  # a later stage built FROM an earlier one carries no tag
            images.append(image)
        if alias is not None:
            stages.add(alias.group(1))
    return images


@pytest.mark.parametrize("dockerfile", DOCKERFILES)
def test_every_base_image_names_its_tag_and_its_digest(dockerfile: str) -> None:
    images = _base_images(dockerfile)
    assert images, f"{dockerfile} has no FROM line"
    unpinned = [image for image in images if not _PINNED.match(image)]
    assert unpinned == [], f"{dockerfile}: pin as image:tag@sha256:<digest>: {unpinned}"


def test_dependabot_proposes_base_images_for_every_dockerfile_folder() -> None:
    entries = set(_ENTRY.findall(DEPENDABOT.read_text(encoding="utf-8")))
    folders = {"/" + dockerfile.rsplit("/", 1)[0] for dockerfile in DOCKERFILES}
    assert {("docker", folder) for folder in folders} <= entries
