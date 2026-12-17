"""Which repository URLs are accepted: a GitHub https URL, or an https Git URL on a host the
installation allows, never with credentials in it."""

from __future__ import annotations

from urllib.parse import urlsplit

from ..core.errors import ValidationFailure
from .repo_mirror_git import ERROR_TEXT, git_url_problem

ALLOWED_HOSTS = frozenset({"github.com", "www.github.com"})


def parse_github_url(url: str) -> tuple[str, str]:
    """Return ``(owner, name)`` for a GitHub https URL and reject everything else."""
    candidate = (url or "").strip()
    if not candidate:
        raise ValidationFailure("Repository URL is required")
    parts = urlsplit(candidate)
    if parts.scheme != "https":
        raise ValidationFailure("Repository URL must use https", details={"field": "url"})
    if parts.username or parts.password:
        raise ValidationFailure("Repository URL must not embed credentials")
    host = (parts.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise ValidationFailure(
            "Only github.com repositories are supported",
            details={"allowed": sorted(ALLOWED_HOSTS)},
        )
    segments = [segment for segment in parts.path.split("/") if segment]
    if len(segments) != 2:
        raise ValidationFailure(
            "Repository URL must be https://github.com/<owner>/<repository>",
            details={"field": "url"},
        )
    owner, name = segments
    if name.endswith(".git"):
        name = name[: -len(".git")]
    if not owner or not name:
        raise ValidationFailure("Repository URL must name an owner and a repository")
    return owner, name


def parse_git_https_url(url: str, hosts: frozenset[str]) -> str:
    """Return the repository's name for an https Git URL on an allowed host; refuse the rest."""
    problem = git_url_problem(url or "", hosts)
    if problem == "host_not_allowed":
        raise ValidationFailure(
            ERROR_TEXT[problem],
            code=problem,
            details={"field": "url", "allowed": sorted(hosts)},
        )
    if problem is not None:
        raise ValidationFailure(
            "Repository URL must be an https URL of a Git repository, without credentials",
            details={"field": "url"},
        )
    last = [segment for segment in urlsplit(url.strip()).path.split("/") if segment][-1]
    return last[: -len(".git")] if last.endswith(".git") and len(last) > 4 else last
