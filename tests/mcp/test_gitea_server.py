import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest

from foo_coworkers.mcp.gitea_server import FileChange, GiteaTools, Pull, State
from foo_coworkers.mcp.guard import RefusedError
from foo_coworkers.mcp.writes import SourceRefusedError
from foo_coworkers.settings import get_settings
from tests.mcp.conftest import ADA, PRIVATE_MIXED, Env, headers, meta

REPO = "foo/billing"
WHEN = datetime(2026, 11, 1, tzinfo=UTC)
PULL = Pull(7, "billing: retry idempotency", "sam.eng", "open", "main", "fix", "Adds a key.", WHEN, WHEN)


@dataclass
class FakeGitea:
    url: str = "http://gitea"
    accounts: set[str] = field(default_factory=lambda: {"lee.kowalski"})
    files: dict[str, str] = field(default_factory=lambda: {"README.md": "# Billing\n"})
    changed: list[dict[str, Any]] = field(default_factory=list)
    opened: list[dict[str, Any]] = field(default_factory=list)
    comments: list[tuple[int, str, str]] = field(default_factory=list)
    refuse_pull: bool = False

    async def has_account(self, username: str) -> bool:
        return username in self.accounts

    async def default_branch(self, repo: str, *, as_user: str) -> str | None:
        return "main" if repo == REPO else None

    async def file(self, repo: str, path: str, ref: str, *, as_user: str) -> str | None:
        return self.files.get(path)

    async def file_sha(self, repo: str, path: str, ref: str, *, as_user: str) -> str | None:
        return f"sha-{path}" if path in self.files else None

    async def pulls(self, repo: str, state: State, limit: int, *, as_user: str) -> list[Pull]:
        return [PULL]

    async def pull(self, repo: str, number: int, *, as_user: str) -> Pull | None:
        return PULL if number == 7 else None

    async def pull_files(self, repo: str, number: int, *, as_user: str) -> list[str]:
        return ["src/main.py"]

    async def pull_diff(self, repo: str, number: int, *, as_user: str) -> str:
        return "+ key = request.idempotency_key"

    async def change_files(self, repo: str, body: dict[str, Any], *, as_user: str) -> None:
        self.changed.append({**body, "as_user": as_user})

    async def open_pull(self, repo: str, body: dict[str, Any], *, as_user: str) -> int:
        if self.refuse_pull:
            raise SourceRefusedError("403: no write access")
        self.opened.append({**body, "as_user": as_user})
        return 12

    async def comment(self, repo: str, number: int, text: str, *, as_user: str) -> None:
        self.comments.append((number, text, as_user))


def make(env: Env) -> tuple[GiteaTools, FakeGitea]:
    env.access.principals["lee.kowalski"] = env.access.principals["lee.kowalski"] | {f"gitea:repo:{REPO}"}
    gitea = FakeGitea()
    settings = get_settings()
    return GiteaTools(env.guard, settings.denylist, gitea, env.audit, settings.mcp), gitea


async def test_get_file_reads_live_as_the_requester_with_a_link(env: Env) -> None:
    tools, _ = make(env)
    out = await tools.get_file(headers(), meta(), "billing", "README.md")  # the org is added
    assert out.startswith(
        "[foo/billing: README.md](http://gitea/foo/billing/src/branch/main/README.md) at main"
    )
    assert "# Billing" in out


async def test_reads_are_refused_when_not_everyone_in_the_channel_can_read_the_repo(env: Env) -> None:
    tools, _ = make(env)  # ada, in the same private channel, can't read foo/billing
    with pytest.raises(RefusedError, match="not everyone in this channel"):
        await tools.get_file(headers(), meta(PRIVATE_MIXED, "P"), REPO, "README.md")


async def test_a_requester_without_a_gitea_account_is_refused(env: Env) -> None:
    tools, _ = make(env)
    with pytest.raises(RefusedError, match="ada.ali has no Gitea account"):
        await tools.list_pull_requests(headers(ADA), meta(user_id=ADA), REPO, "open")


async def test_out_of_scope_repos_are_refused(env: Env) -> None:
    tools, _ = make(env)
    with pytest.raises(RefusedError, match="may act in: foo/billing"):
        await tools.get_file(headers(), meta(), "foo/identity", "README.md")


async def test_list_and_get_pull_requests(env: Env) -> None:
    tools, _ = make(env)
    listed = await tools.list_pull_requests(headers(), meta(), REPO, "open")
    assert listed == (
        "- [#7 billing: retry idempotency](http://gitea/foo/billing/pulls/7) by sam.eng, "
        "opened 2026-11-01, updated 2026-11-01"
    )
    pull = await tools.get_pull_request(headers(), meta(), REPO, 7)
    assert "Adds a key." in pull and "src/main.py" in pull and "idempotency_key" in pull


async def test_open_pull_request_makes_a_draft_from_a_new_branch_once(env: Env) -> None:
    tools, gitea = make(env)
    files = [
        FileChange(path="README.md", content="# Billing\nRetries are safe.\n"),
        FileChange(path="docs/x.md", content="x"),
    ]
    out = await tools.open_pull_request(
        headers(), meta(), REPO, "Document retries", "Why: support asked.", files
    )
    [change] = gitea.changed
    assert change["branch"] == "main" and change["new_branch"].startswith("coworker/probe/")
    assert change["as_user"] == "lee.kowalski"
    update, create = change["files"]
    assert (update["operation"], update["sha"]) == ("update", "sha-README.md")
    assert base64.b64decode(update["content"]).decode() == "# Billing\nRetries are safe.\n"
    assert create["operation"] == "create" and "sha" not in create
    [opened] = gitea.opened
    assert (opened["title"], opened["base"], opened["head"]) == (
        "WIP: Document retries",
        "main",
        change["new_branch"],
    )
    assert out.startswith(
        "Opened draft pull request [foo/billing#12 WIP: Document retries](http://gitea/foo/billing/pulls/12)"
    )
    again = await tools.open_pull_request(
        headers(), meta(), REPO, "Document retries", "Why: support asked.", files
    )
    assert again.startswith("Already done") and len(gitea.opened) == 1


async def test_a_refused_pull_request_can_be_retried(env: Env) -> None:
    tools, gitea = make(env)
    gitea.refuse_pull = True
    files = [FileChange(path="README.md", content="new")]
    with pytest.raises(RefusedError, match="Refused by Gitea: 403"):
        await tools.open_pull_request(headers(), meta(), REPO, "t", "b", files)
    gitea.refuse_pull = False
    assert (await tools.open_pull_request(headers(), meta(), REPO, "t", "b", files)).startswith("Opened")


async def test_comment_on_pull_request(env: Env) -> None:
    tools, gitea = make(env)
    out = await tools.comment_on_pull_request(headers(), meta(), REPO, 7, "Looks good once tests pass.")
    assert gitea.comments == [(7, "Looks good once tests pass.", "lee.kowalski")]
    assert out == "Commented on [foo/billing#7](http://gitea/foo/billing/pulls/7)."
    with pytest.raises(RefusedError, match="foo/billing#8 doesn't exist"):
        await tools.comment_on_pull_request(headers(), meta(), REPO, 8, "x")
