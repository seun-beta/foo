"""Gitea: docs files and pull requests (content), team and collaborator access (identity).

Readers of anything in a repo are ``gitea:repo:<owner>/<name>``: members of the org
teams that include the repo, its collaborators, and every user if the repo is
public. Only Markdown files and CODEOWNERS are indexed (no source code).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge import texts
from foo_coworkers.knowledge.clients import Clients, get, gitea_pages
from foo_coworkers.knowledge.connectors.base import GONE, Check
from foo_coworkers.knowledge.model import Doc, Identity


def indexed_file(path: str) -> bool:
    return path.endswith(".md") or path.rsplit("/", 1)[-1] == "CODEOWNERS"


class Gitea:
    source: Source = "gitea"

    def __init__(self, clients: Clients) -> None:
        self.http = clients.gitea
        self.settings = clients.settings
        self.denylist = clients.settings.denylist
        self._orgs: list[str] | None = None
        self._repos: list[Any] | None = None

    async def orgs(self) -> list[str]:
        if self._orgs is None:
            self._orgs = [org["username"] for org in await gitea_pages(self.http, "/admin/orgs")]
        return self._orgs

    async def repos(self) -> list[Any]:
        if self._repos is None:
            repos = [
                repo
                for org in await self.orgs()
                for repo in await gitea_pages(self.http, f"/orgs/{org}/repos")
            ]
            self._repos = [repo for repo in repos if not self.denylist.blocks("gitea", repo["full_name"])]
        return self._repos

    async def identity(self) -> Identity:
        identity = Identity()
        repos = await self.repos()
        indexed = {repo["full_name"] for repo in repos}
        everyone = [user["login"] for user in await gitea_pages(self.http, "/admin/users")]
        for org in await self.orgs():
            for team in await gitea_pages(self.http, f"/orgs/{org}/teams"):
                identity.groups.add(team["name"])
                team_repos = await gitea_pages(self.http, f"/teams/{team['id']}/repos")
                team_members = await gitea_pages(self.http, f"/teams/{team['id']}/members")
                members = [member["login"] for member in team_members]
                for repo in indexed.intersection(repo["full_name"] for repo in team_repos):
                    identity.memberships.update((login, f"gitea:repo:{repo}") for login in members)
        for repo in repos:
            principal = f"gitea:repo:{repo['full_name']}"
            collaborators = await gitea_pages(self.http, f"/repos/{repo['full_name']}/collaborators")
            readers = everyone if not repo["private"] else [user["login"] for user in collaborators]
            identity.memberships.update((login, principal) for login in readers)
        return identity

    async def documents(self, since: datetime | None) -> AsyncIterator[Doc]:
        for repo in await self.repos():
            if since is None or datetime.fromisoformat(repo["updated_at"]) > since:
                for doc in await self._files(repo):
                    yield doc
            for doc in await self._pulls(repo, since):
                yield doc

    async def _files(self, repo: Any) -> list[Doc]:
        name = repo["full_name"]
        tree = await get(self.http, f"/repos/{name}/git/trees/{repo['default_branch']}", recursive="true")
        docs = []
        for entry in tree["tree"]:
            if entry["type"] != "blob" or not indexed_file(entry["path"]):
                continue
            path = entry["path"]
            raw = await self.http.get(f"/repos/{name}/raw/{path}")
            raw.raise_for_status()
            commit = (await get(self.http, f"/repos/{name}/commits", path=path, limit=1))[0]
            # Links from gitea_url: Gitea builds html_url from the request's Host (gitea:3000 in Compose).
            docs.append(
                Doc(
                    doc_id=f"gitea:file:{name}:{path}",
                    source="gitea",
                    container=name,
                    url=f"{self.settings.gitea_url}/{name}/src/branch/{repo['default_branch']}/{path}",
                    title=f"{name}: {path}",
                    context=texts.CONTEXT_REPO_FILE.format(repo=name),
                    body=raw.text,
                    updated_at=datetime.fromisoformat(commit["created"]),
                    owner=None,
                    visibility=frozenset({f"gitea:repo:{name}"}),
                )
            )
        return docs

    async def _pulls(self, repo: Any, since: datetime | None) -> list[Doc]:
        name = repo["full_name"]
        docs = []
        for pull in await gitea_pages(self.http, f"/repos/{name}/pulls", state="all", sort="recentupdate"):
            if since and datetime.fromisoformat(pull["updated_at"]) <= since:
                break  # sorted newest first
            docs.append(await self._pull_doc(name, pull))
        return docs

    async def _pull_doc(self, name: str, pull: Any) -> Doc:
        comments = await gitea_pages(self.http, f"/repos/{name}/issues/{pull['number']}/comments")
        lines = [pull["title"], pull["body"] or ""]
        lines += [f"{comment['user']['login']}: {comment['body']}" for comment in comments]
        return Doc(
            doc_id=f"gitea:pull:{name}:{pull['number']}",
            source="gitea",
            container=name,
            url=f"{self.settings.gitea_url}/{name}/pulls/{pull['number']}",
            title=f"{name} PR #{pull['number']}: {pull['title']} ({pull['state']})",
            context=texts.CONTEXT_PULL.format(repo=name),
            body="\n".join(lines),
            updated_at=datetime.fromisoformat(pull["updated_at"]),
            owner=pull["user"]["login"],
            visibility=frozenset({f"gitea:repo:{name}"}),
        )

    async def repo_files(self, name: str) -> list[Doc] | None:
        if self.denylist.blocks("gitea", name):
            return None
        response = await self.http.get(f"/repos/{name}")
        if response.status_code in GONE:
            return None
        response.raise_for_status()
        return await self._files(response.json())

    async def pull(self, name: str, number: int) -> Doc | None:
        if self.denylist.blocks("gitea", name):
            return None
        response = await self.http.get(f"/repos/{name}/pulls/{number}")
        if response.status_code in GONE:
            return None
        response.raise_for_status()
        return await self._pull_doc(name, response.json())

    async def check(self, doc_id: str, username: str) -> Check:
        _, kind, repo, item = doc_id.split(":", 3)
        if self.denylist.blocks("gitea", repo):
            return "gone"
        path = f"/repos/{repo}/contents/{item}" if kind == "file" else f"/repos/{repo}/pulls/{item}"
        response = await self.http.get(path)
        if response.status_code == 404:
            return "gone"
        response.raise_for_status()
        as_user = await self.http.get(path, headers={"Sudo": username})
        return "ok" if as_user.status_code == 200 else "denied"
