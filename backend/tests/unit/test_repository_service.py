"""RepositoryService's rules on an in-memory registry: the list, board links, edits, the GitHub
check, resealing, and the Git-over-HTTPS provider (its URL rules and its ls-remote check).

The service runs its real code; only the repositories, the unit of work, the clock, the id source
and the GitHub call are replaced. Tokens are sealed with the real ``core.secrets``, so a test can
open what the service stored. URL parsing and the entry shape are in ``test_repositories.py``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field

import pytest

from app.core.config import Settings
from app.core.context import ActorContext, scopes_for_role
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailure
from app.core.secrets import open_secret, open_secret_state, seal_secret
from app.repositories.code_repositories import MirrorRecord
from app.repositories.registry import RegistryUnitOfWork
from app.schemas.repositories import RepositoryCreate, RepositoryUpdate
from app.services.repo_mirror import MirrorService
from app.services.repo_mirror_git import authorization_header
from app.services.repositories import GitHubGet, JsonObject, RepositoryService
from app.services.repository_problems import problem_text
from tests.unit.clocks import clock_at
from tests.unit.fakes.mirror import FakeGit, FakeMirrorFiles, FakeRemote
from tests.unit.fakes.registry import (
    CREATED,
    FakeRegistryRepositories,
    FakeRegistryUnitOfWork,
    RegistryState,
    board_row,
    registry_unit_of_work,
    repository_row,
)
from tests.unit.log_lines import events, lines

NOW = "2026-11-03T10:00:00Z"
TOKEN = "ghp-acme-1111"
OTHER_SECRET = "an-earlier-installation-secret-" + "q" * 24
ADMIN = ActorContext(
    actor_id="admin-1",
    actor_type="user",
    actor_name="Ada",
    scopes=scopes_for_role("admin"),
    role="admin",
)
READER = ActorContext(
    actor_id="agent-2", actor_type="agent", actor_name="Reader", scopes=frozenset({"boards:read"})
)
API = "https://api.github.com/repos"


def unit_of_work_is_what_the_service_needs(state: RegistryState) -> RegistryUnitOfWork:
    """Never called: pyright proves the fake unit of work fits the Protocol the service takes."""
    return registry_unit_of_work(state)


@dataclass(slots=True)
class GitHub:
    """Answers each URL as told (404 otherwise) and remembers what it was asked."""

    answers: dict[str, tuple[int, JsonObject | None]] = field(
        default_factory=dict[str, tuple[int, JsonObject | None]]
    )
    calls: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])

    def __call__(self, url: str, *, token: str | None) -> tuple[int, JsonObject | None]:
        self.calls.append((url, token))
        return self.answers.get(url, (404, None))


def github_fits(github: GitHub) -> GitHubGet:
    """Never called: pyright proves the stand-in fits the Protocol."""
    return github


class Ids:
    """new-1, new-2, ... in call order."""

    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"new-{self.issued}"


@dataclass(slots=True)
class Repositories:
    state: RegistryState
    store: FakeRegistryUnitOfWork
    github: GitHub
    service: RepositoryService
    settings: Settings


def make_repositories(settings: Settings) -> Repositories:
    """``app`` (sealed token, linked to ``zeta``), ``lib`` (disabled) and ``Alpha``; boards
    ``zeta`` and ``alpha``."""
    state = RegistryState()
    state.boards = {
        "zeta": board_row("zeta", name="Zeta"),
        "alpha": board_row("alpha", name="alpha"),
    }
    state.code_repositories = {
        "app": repository_row(
            "app",
            name="app",
            url="https://github.com/acme/app",
            token_ciphertext=seal_secret(settings, TOKEN),
            token_hint="••••1111",
        ),
        "lib": repository_row("lib", name="Lib", enabled=False),
        "alpha-repo": repository_row("alpha-repo", name="Alpha"),
    }
    store = FakeRegistryUnitOfWork(state)
    github = GitHub()
    service = RepositoryService(
        settings, store, clock=clock_at(NOW), new_id=Ids(), github_get=github
    )
    return Repositories(state, store, github, service, settings)


@pytest.fixture
def repos(settings: Settings) -> Repositories:
    made = make_repositories(settings)
    made.service.set_board_links("zeta", ["app", "lib"])
    made.service.set_board_links("alpha", ["app"])
    return made


# --- queries -------------------------------------------------------------------------------------


def test_the_list_is_by_name_without_regard_to_case_and_names_the_boards(
    repos: Repositories,
) -> None:
    entries = repos.service.list()
    assert [entry["id"] for entry in entries] == ["alpha-repo", "app", "lib"]
    assert entries[1]["boards"] == [
        {"id": "alpha", "name": "alpha"},
        {"id": "zeta", "name": "Zeta"},
    ]
    assert entries[0]["boards"] == []


def test_a_board_lists_only_what_it_links(repos: Repositories) -> None:
    assert [entry["id"] for entry in repos.service.list(board_id="zeta")] == ["app", "lib"]
    assert [entry["id"] for entry in repos.service.for_board("zeta")] == ["app"]
    with pytest.raises(NotFound) as caught:
        repos.service.list(board_id="nothing")
    assert caught.value.code == "board_not_found"


def test_without_health_the_hint_and_the_last_check_stay_hidden(repos: Repositories) -> None:
    entry = repos.service.get("app", with_health=False)
    assert "token_hint" not in entry
    assert "last_check_status" not in entry
    assert entry["has_token"] is True
    assert "token_hint" in repos.service.get("app")


def test_an_unknown_repository_is_not_found(repos: Repositories) -> None:
    with pytest.raises(NotFound) as caught:
        repos.service.get("nothing")
    assert caught.value.code == "repository_not_found"
    assert repos.service.token("nothing") is None


def test_the_token_opens_only_for_an_outbound_call(repos: Repositories) -> None:
    assert repos.service.token("app") == TOKEN
    assert repos.service.token("lib") is None


# --- board links ---------------------------------------------------------------------------------


def test_a_selection_replaces_the_previous_one_once_per_repository(repos: Repositories) -> None:
    repos.service.set_board_links("zeta", ["alpha-repo", "app", "alpha-repo"])
    assert [entry["id"] for entry in repos.service.list(board_id="zeta")] == ["alpha-repo", "app"]
    links = [link for link in repos.state.repository_links.values() if link.board_id == "zeta"]
    assert {link.created_at for link in links} == {NOW}


def test_a_selection_naming_an_unknown_repository_writes_nothing(repos: Repositories) -> None:
    with pytest.raises(NotFound) as caught:
        repos.service.set_board_links("zeta", ["alpha-repo", "nothing"])
    assert caught.value.code == "repository_not_found"
    assert [entry["id"] for entry in repos.service.list(board_id="zeta")] == ["app", "lib"]


# --- create, update, delete ----------------------------------------------------------------------


def test_a_new_repository_is_named_after_its_url_and_its_token_is_sealed(
    repos: Repositories, caplog: pytest.LogCaptureFixture
) -> None:
    payload = RepositoryCreate(url=" https://github.com/acme/tool.git ", token="ghp-tool-2222")
    with caplog.at_level(logging.INFO, logger="tralala.repositories"):
        entry = repos.service.create(ADMIN, payload)
    row = repos.state.code_repositories["new-1"]
    assert (row.name, row.url, row.branch, row.provider) == (
        "tool",
        "https://github.com/acme/tool.git",
        None,
        "github",
    )
    assert open_secret(repos.settings, row.token_ciphertext or "") == "ghp-tool-2222"
    assert (row.token_hint, row.enabled, row.created_at, row.updated_at) == (
        "••••2222",
        1,
        NOW,
        NOW,
    )
    assert (entry["has_token"], entry["boards"]) == (True, [])
    assert events(caplog.records) == [
        {
            "event": "repository_created",
            "repository_id": row.id,
            "provider": "github",
            "has_token": True,
        }
    ]
    assert "ghp-tool-2222" not in json.dumps(lines(caplog.records))


def test_a_new_repository_takes_its_name_and_branch_trimmed(repos: Repositories) -> None:
    payload = RepositoryCreate(
        url="https://github.com/acme/tool", name="  Tool  ", branch="  ", enabled=False
    )
    repos.service.create(ADMIN, payload)
    row = repos.state.code_repositories["new-1"]
    assert (row.name, row.branch, row.enabled, row.token_ciphertext) == ("Tool", None, 0, None)


def test_a_url_already_in_the_list_is_refused(repos: Repositories) -> None:
    with pytest.raises(Conflict) as caught:
        repos.service.create(ADMIN, RepositoryCreate(url="https://github.com/acme/app"))
    assert caught.value.code == "repository_duplicate"
    with pytest.raises(ValidationFailure):
        repos.service.create(ADMIN, RepositoryCreate(url="http://github.com/acme/x"))
    assert set(repos.state.code_repositories) == {"app", "lib", "alpha-repo"}


def test_an_edit_always_stamps_the_time(repos: Repositories) -> None:
    repos.service.update(ADMIN, "lib", RepositoryUpdate())
    assert repos.state.code_repositories["lib"].updated_at == NOW


def test_an_edit_writes_what_it_names(repos: Repositories) -> None:
    repos.service.update(
        ADMIN,
        "lib",
        RepositoryUpdate(name=" Library ", branch=" main ", enabled=True, token="ghp-lib-3333"),
    )
    row = repos.state.code_repositories["lib"]
    assert (row.name, row.branch, row.enabled, row.token_hint) == (
        "Library",
        "main",
        1,
        "••••3333",
    )
    assert open_secret(repos.settings, row.token_ciphertext or "") == "ghp-lib-3333"
    repos.service.update(ADMIN, "lib", RepositoryUpdate(branch="  "))
    assert repos.state.code_repositories["lib"].branch is None


def test_a_token_is_cleared_on_request_but_not_together_with_a_new_one(
    repos: Repositories,
) -> None:
    with pytest.raises(ValidationFailure) as caught:
        repos.service.update(ADMIN, "app", RepositoryUpdate(token="x", clear_token=True))
    assert caught.value.details == {"field": "token"}
    repos.service.update(ADMIN, "app", RepositoryUpdate(clear_token=True))
    row = repos.state.code_repositories["app"]
    assert (row.token_ciphertext, row.token_hint) == (None, None)


def test_a_new_url_is_parsed_and_must_not_be_another_repositorys(repos: Repositories) -> None:
    with pytest.raises(Conflict):
        repos.service.update(ADMIN, "lib", RepositoryUpdate(url="https://github.com/acme/app"))
    with pytest.raises(ValidationFailure):
        repos.service.update(ADMIN, "lib", RepositoryUpdate(url="https://github.com/acme"))
    repos.service.update(ADMIN, "app", RepositoryUpdate(url=" https://github.com/acme/app "))
    assert repos.state.code_repositories["app"].url == "https://github.com/acme/app"


class RacingStore(FakeRegistryUnitOfWork):
    """Another administrator adds ``url`` after the service looked and before it writes."""

    def __init__(self, state: RegistryState, url: str) -> None:
        super().__init__(state)
        self.url: str | None = url

    @contextmanager
    def writer(self) -> Generator[FakeRegistryRepositories]:
        url, self.url = self.url, None
        if url is not None:
            with super().writer() as repos:
                repos.code_repositories.add(repository_row("racer", name="Racer", url=url))
        with super().writer() as repos:
            yield repos


def racing(settings: Settings, url: str) -> Repositories:
    made = make_repositories(settings)
    store = RacingStore(made.state, url)
    service = RepositoryService(
        settings, store, clock=clock_at(NOW), new_id=Ids(), github_get=made.github
    )
    return Repositories(made.state, store, made.github, service, settings)


def test_a_url_added_meanwhile_refuses_the_new_repository(settings: Settings) -> None:
    raced = racing(settings, "https://github.com/acme/new")
    with pytest.raises(Conflict) as caught:
        raced.service.create(ADMIN, RepositoryCreate(url="https://github.com/acme/new"))
    assert caught.value.code == "repository_duplicate"
    assert [row.id for row in raced.state.code_repositories.values()].count("new-1") == 0
    assert "racer" in raced.state.code_repositories


def test_a_url_added_meanwhile_refuses_the_edit(settings: Settings) -> None:
    raced = racing(settings, "https://github.com/acme/new")
    with pytest.raises(Conflict) as caught:
        raced.service.update(ADMIN, "lib", RepositoryUpdate(url="https://github.com/acme/new"))
    assert caught.value.code == "repository_duplicate"
    assert raced.state.code_repositories["lib"].url != "https://github.com/acme/new"


def test_a_deleted_repository_leaves_every_board_that_linked_it(repos: Repositories) -> None:
    assert repos.service.delete(ADMIN, "app") is True
    assert [entry["id"] for entry in repos.service.list(board_id="zeta")] == ["lib"]
    with pytest.raises(NotFound):
        repos.service.delete(ADMIN, "app")


def test_each_command_asks_for_boards_admin(repos: Repositories) -> None:
    with pytest.raises(Forbidden):
        repos.service.create(READER, RepositoryCreate(url="https://github.com/acme/x"))
    with pytest.raises(Forbidden):
        repos.service.update(READER, "app", RepositoryUpdate(name="x"))
    with pytest.raises(Forbidden):
        repos.service.delete(READER, "app")
    with pytest.raises(Forbidden):
        repos.service.check(READER, "app")
    assert repos.github.calls == []


# --- the GitHub check ----------------------------------------------------------------------------


def test_a_readable_repository_reports_what_github_says_with_the_stored_token(
    repos: Repositories,
) -> None:
    repos.github.answers[f"{API}/acme/app"] = (
        200,
        {"default_branch": "main", "private": True, "size": 123, "token": "never shown"},
    )
    repos.github.answers[f"{API}/acme/app/commits/main"] = (200, {"sha": "a" * 40})
    result = repos.service.check(ADMIN, "app")
    assert result == {
        "status": "ok",
        "detail": "acme/app is readable, its code included",
        "default_branch": "main",
        "private": True,
        "size_kb": 123,
        "checked_at": NOW,
    }
    # The metadata, then the commit a run reads: the contents, not only that the repository exists.
    assert repos.github.calls == [
        (f"{API}/acme/app", TOKEN),
        (f"{API}/acme/app/commits/main", TOKEN),
    ]
    row = repos.state.code_repositories["app"]
    assert (row.last_check_status, row.last_check_detail, row.last_checked_at, row.updated_at) == (
        "ok",
        "acme/app is readable, its code included",
        NOW,
        NOW,
    )


@pytest.mark.parametrize("status", [404, 403])
def test_a_key_that_sees_the_repository_but_not_its_code_fails_the_check(
    repos: Repositories, status: int
) -> None:
    repos.github.answers[f"{API}/acme/app"] = (200, {"default_branch": "main", "private": True})
    repos.github.answers[f"{API}/acme/app/commits/main"] = (status, None)
    result = repos.service.check(ADMIN, "app")
    assert (result["status"], result["detail"]) == (
        "contents_hidden",
        "The key can see acme/app but not its files: give it read access to the repository's "
        "contents",
    )
    assert repos.state.code_repositories["app"].last_check_status == "contents_hidden"


def test_a_branch_that_does_not_exist_is_reported_as_missing(repos: Repositories) -> None:
    repos.state.code_repositories["app"] = repos.state.code_repositories["app"].__replace__(
        branch="feature"
    )
    repos.github.answers[f"{API}/acme/app"] = (200, {})
    result = repos.service.check(ADMIN, "app")
    assert (result["status"], result["detail"], result["size_kb"]) == (
        "branch_missing",
        "Branch 'feature' does not exist",
        None,
    )
    assert repos.github.calls[1] == (f"{API}/acme/app/branches/feature", TOKEN)
    repos.github.answers[f"{API}/acme/app/branches/feature"] = (200, {"name": "feature"})
    repos.github.answers[f"{API}/acme/app/commits/feature"] = (200, {"sha": "b" * 40})
    found = repos.service.check(ADMIN, "app")
    assert (found["status"], found["size_kb"], found["private"]) == ("ok", 0, False)


@pytest.mark.parametrize(
    ("answer", "status", "detail"),
    [
        ((401, None), "unauthorized", problem_text("unauthorized", "acme/lib")),
        ((404, None), "not_found", problem_text("not_found", "acme/lib", has_token=False)),
        ((403, None), "forbidden", problem_text("forbidden", "acme/lib", has_token=False)),
        ((429, None), "rate_limited", problem_text("rate_limited", "acme/lib", has_token=False)),
        ((502, None), "unreachable", problem_text("unreachable", "acme/lib") + " (HTTP 502)"),
        ((200, None), "unreachable", problem_text("unreachable", "acme/lib") + " (HTTP 200)"),
    ],
)
def test_a_refusal_is_named_by_its_class_never_by_githubs_words(
    repos: Repositories, answer: tuple[int, JsonObject | None], status: str, detail: str
) -> None:
    repos.github.answers[f"{API}/acme/lib"] = answer
    result = repos.service.check(ADMIN, "lib")
    assert result == {
        "status": status,
        "detail": detail,
        "default_branch": None,
        "private": None,
        "size_kb": None,
        "checked_at": NOW,
    }
    assert repos.github.calls == [(f"{API}/acme/lib", None)]
    assert repos.state.code_repositories["lib"].last_check_status == status


def test_the_check_says_what_the_key_needs_in_the_words_a_run_uses(
    repos: Repositories,
) -> None:
    repos.github.answers[f"{API}/acme/app"] = (404, None)
    detail = repos.service.check(ADMIN, "app")["detail"]
    assert detail == (
        "The key cannot see acme/app: give it read access to the repository's contents"
    )
    assert detail == problem_text("not_found", "acme/app")


def test_a_rejected_token_that_passed_an_earlier_check_has_probably_expired(
    repos: Repositories,
) -> None:
    row = repos.state.code_repositories["lib"]
    repos.state.code_repositories["lib"] = row.__replace__(last_check_status="ok")
    repos.github.answers[f"{API}/acme/lib"] = (401, None)
    detail = repos.service.check(ADMIN, "lib")["detail"]
    assert detail.startswith(
        "The host rejected the key for acme/lib; it worked before, so it has probably expired"
    )


def test_a_size_that_is_not_a_number_fails_as_int_would(repos: Repositories) -> None:
    repos.github.answers[f"{API}/acme/app"] = (200, {"size": [1]})
    repos.github.answers[f"{API}/acme/app/commits/HEAD"] = (200, {"sha": "a" * 40})
    with pytest.raises(TypeError):
        repos.service.check(ADMIN, "app")
    repos.github.answers[f"{API}/acme/app"] = (200, {"size": "12"})
    assert repos.service.check(ADMIN, "app")["size_kb"] == 12


def test_an_unknown_repository_is_not_checked(repos: Repositories) -> None:
    with pytest.raises(NotFound):
        repos.service.check(ADMIN, "nothing")
    assert repos.github.calls == []


# --- secret rotation -----------------------------------------------------------------------------


def test_tokens_sealed_with_the_previous_secret_move_to_the_current_one(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    previous = settings.model_copy(update={"secret_key": OTHER_SECRET})
    rotated = settings.model_copy(update={"previous_secret_key": OTHER_SECRET})
    repos = make_repositories(rotated)
    current = repos.state.code_repositories["app"]
    repos.state.code_repositories["lib"] = repos.state.code_repositories["lib"].__replace__(
        token_ciphertext=seal_secret(previous, "ghp-old-4444")
    )
    repos.state.code_repositories["alpha-repo"] = repos.state.code_repositories[
        "alpha-repo"
    ].__replace__(token_ciphertext="not-a-sealed-value")
    with caplog.at_level(logging.WARNING, logger="tralala.repositories"):
        assert repos.service.reseal_tokens() == 1
    moved = repos.state.code_repositories["lib"]
    assert open_secret_state(rotated, moved.token_ciphertext or "") == ("ghp-old-4444", True)
    assert moved.updated_at == NOW
    assert repos.state.code_repositories["app"] == current
    assert repos.state.code_repositories["alpha-repo"].updated_at == CREATED
    assert {"event": "repository_token_unopenable", "repository_id": "alpha-repo"} in events(
        caplog.records
    )
    assert repos.service.reseal_tokens() == 0


# --- Git over HTTPS (the mirror provider) --------------------------------------------------------

MIRROR_URL = "https://git.example.com/team/app.git"
MIRROR_SHA = "c" * 40


@dataclass(slots=True)
class MirroredRepositories:
    repos: Repositories
    remote: FakeRemote
    git: FakeGit


def make_mirrored(settings: Settings, *, mirror: bool = True) -> MirroredRepositories:
    """``make_repositories`` with ``git.example.com`` allowed and a mirror over the fake git."""
    allowed = settings.model_copy(update={"repository_hosts": "git.example.com, GIT.example.net "})
    repos = make_repositories(allowed)
    remote = FakeRemote(head="master", token=TOKEN)
    remote.push("master", MIRROR_SHA, {"README.md": b"# App\n"})
    files = FakeMirrorFiles()
    git = FakeGit(files, {MIRROR_URL: remote})
    probe = MirrorService(
        git,
        files,
        hosts=allowed.allowed_repository_hosts,
        max_bytes=10_000,
        timeout_seconds=120,
        clock=clock_at(NOW),
    )
    repos.service = RepositoryService(
        allowed,
        repos.store,
        clock=clock_at(NOW),
        new_id=Ids(),
        github_get=repos.github,
        mirror=probe if mirror else None,
    )
    return MirroredRepositories(repos, remote, git)


def _add_mirrored(made: MirroredRepositories, **fields: str | None) -> str:
    payload = RepositoryCreate(provider="git_https", url=MIRROR_URL, token=TOKEN)
    entry = made.repos.service.create(ADMIN, payload.model_copy(update=fields))
    return entry["id"]


def test_a_mirrored_repository_takes_any_allowed_https_host(settings: Settings) -> None:
    made = make_mirrored(settings)
    entry = made.repos.service.create(
        ADMIN, RepositoryCreate(provider="git_https", url=" https://git.example.net/x/tool.git ")
    )
    row = made.repos.state.code_repositories[entry["id"]]
    assert (row.provider, row.name, row.url, row.default_branch) == (
        "git_https",
        "tool",
        "https://git.example.net/x/tool.git",
        None,
    )
    assert (entry["provider"], entry["default_branch"], entry.get("mirror_error")) == (
        "git_https",
        None,
        None,
    )


def test_a_host_outside_the_allowlist_is_refused_when_the_repository_is_added(
    settings: Settings,
) -> None:
    made = make_mirrored(settings)
    with pytest.raises(ValidationFailure) as caught:
        made.repos.service.create(
            ADMIN, RepositoryCreate(provider="git_https", url="https://code.example.org/a/b.git")
        )
    assert caught.value.code == "host_not_allowed"
    assert caught.value.details == {
        "field": "url",
        "allowed": ["git.example.com", "git.example.net"],
    }
    assert set(made.repos.state.code_repositories) == {"app", "lib", "alpha-repo"}
    assert made.git.calls == []


@pytest.mark.parametrize(
    "url",
    [
        "http://git.example.com/team/app.git",
        "https://user:secret@git.example.com/team/app.git",
        "https://git.example.com/",
    ],
)
def test_a_mirrored_url_must_be_plain_https(settings: Settings, url: str) -> None:
    made = make_mirrored(settings)
    with pytest.raises(ValidationFailure) as caught:
        made.repos.service.create(ADMIN, RepositoryCreate(provider="git_https", url=url))
    assert (caught.value.code, caught.value.details) == ("validation_failed", {"field": "url"})


def test_a_mirrored_branch_and_a_new_url_are_held_to_the_same_rules(settings: Settings) -> None:
    made = make_mirrored(settings)
    with pytest.raises(ValidationFailure) as branch:
        _add_mirrored(made, branch="--upload-pack=x")
    assert branch.value.details == {"field": "branch"}
    repository_id = _add_mirrored(made, branch="release/1.0")
    with pytest.raises(ValidationFailure) as moved:
        made.repos.service.update(
            ADMIN, repository_id, RepositoryUpdate(url="https://code.example.org/team/app.git")
        )
    assert moved.value.code == "host_not_allowed"
    with pytest.raises(ValidationFailure):
        made.repos.service.update(ADMIN, repository_id, RepositoryUpdate(branch="a..b"))
    made.repos.service.update(ADMIN, repository_id, RepositoryUpdate(branch="main"))
    assert made.repos.state.code_repositories[repository_id].branch == "main"


def test_the_mirror_check_asks_the_remote_only_and_stores_the_default_branch(
    settings: Settings,
) -> None:
    made = make_mirrored(settings)
    repository_id = _add_mirrored(made)
    result = made.repos.service.check(ADMIN, repository_id)
    assert result == {
        "status": "ok",
        "detail": "Readable; the main branch is 'master'",
        "default_branch": "master",
        "private": None,
        "size_kb": None,
        "checked_at": NOW,
    }
    assert made.git.commands == ["ls-remote"]
    assert made.git.calls[0].env["GIT_CONFIG_VALUE_0"] == authorization_header(TOKEN)
    row = made.repos.state.code_repositories[repository_id]
    assert (row.default_branch, row.last_check_status, row.last_checked_at) == ("master", "ok", NOW)
    assert made.repos.github.calls == []


def test_the_mirror_check_names_a_missing_branch_and_a_refusal(settings: Settings) -> None:
    made = make_mirrored(settings)
    repository_id = _add_mirrored(made, branch="feature")
    missing = made.repos.service.check(ADMIN, repository_id)
    assert (missing["status"], missing["detail"], missing["default_branch"]) == (
        "branch_missing",
        "Branch 'feature' does not exist",
        "master",
    )
    made.remote.token = "another-token"
    refused = made.repos.service.check(ADMIN, repository_id)
    assert (refused["status"], refused["detail"], refused["default_branch"]) == (
        "auth_failed",
        problem_text("auth_failed", made.repos.state.code_repositories[repository_id].name),
        None,
    )
    row = made.repos.state.code_repositories[repository_id]
    assert (row.default_branch, row.last_check_status) == ("master", "auth_failed")


def test_without_git_the_mirror_check_says_so(settings: Settings) -> None:
    made = make_mirrored(settings, mirror=False)
    repository_id = _add_mirrored(made)
    result = made.repos.service.check(ADMIN, repository_id)
    assert (result["status"], result["detail"]) == (
        "git_missing",
        problem_text("git_missing", made.repos.state.code_repositories[repository_id].name),
    )


def test_a_fetch_and_a_failure_are_recorded_on_the_row(settings: Settings) -> None:
    made = make_mirrored(settings)
    repository_id = _add_mirrored(made)
    record = MirrorRecord(
        default_branch="master", last_sha=MIRROR_SHA, fetched_at=NOW, mirror_bytes=1_000
    )
    made.repos.service.record_fetch(repository_id, record)
    made.repos.service.record_mirror_error(repository_id, "timeout")
    entry = made.repos.service.get(repository_id)
    assert (
        entry.get("default_branch"),
        entry.get("last_sha"),
        entry.get("fetched_at"),
        entry.get("mirror_bytes"),
        entry.get("mirror_error"),
    ) == ("master", MIRROR_SHA, NOW, 1_000, "timeout")
    made.repos.service.record_fetch(repository_id, record.__replace__(default_branch=None))
    row = made.repos.state.code_repositories[repository_id]
    assert (row.default_branch, row.mirror_error) == ("master", None)
