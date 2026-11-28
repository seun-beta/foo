"""Gitea: docs files and pull requests (content), team and collaborator access (identity).

Readers of anything in a repo are ``gitea:repo:<owner>/<name>``: members of the org
teams that include the repo, its collaborators, and every user if the repo is
public. Only Markdown files and CODEOWNERS are indexed (no source code).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from functools import cached_property
from typing import Any

from foo_coworkers.contracts import Source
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

    @cached_property
    def _orgs(self) -> list[str]:
        return [org["username"] for org in gitea_pages(self.http, "/admin/orgs")]

    @cached_property
    def _repos(self) -> list[Any]:
        """Repos that may be indexed (restricted ones left out)."""
        repos = [repo for org in self._orgs for repo in gitea_pages(self.http, f"/orgs/{org}/repos")]
        return [repo for repo in repos if not self.denylist.blocks("gitea", repo["full_name"])]

    def identity(self) -> Identity:
        identity = Identity()
        indexed = {repo["full_name"] for repo in self._repos}
        everyone = [user["login"] for user in gitea_pages(self.http, "/admin/users")]
        for org in self._orgs:
            for team in gitea_pages(self.http, f"/orgs/{org}/teams"):
                identity.groups.add(team["name"])
                team_repos = gitea_pages(self.http, f"/teams/{team['id']}/repos")
                repos = [repo["full_name"] for repo in team_repos]
                team_members = gitea_pages(self.http, f"/teams/{team['id']}/members")
                members = [member["login"] for member in team_members]
                for repo in indexed.intersection(repos):
                    identity.memberships.update((login, f"gitea:repo:{repo}") for login in members)
        for repo in self._repos:
            principal = f"gitea:repo:{repo['full_name']}"
            collaborators = gitea_pages(self.http, f"/repos/{repo['full_name']}/collaborators")
            readers = everyone if not repo["private"] else [user["login"] for user in collaborators]
            identity.memberships.update((login, principal) for login in readers)
        return identity

    def documents(self, since: datetime | None) -> Iterator[Doc]:
        for repo in self._repos:
            if since is None or datetime.fromisoformat(repo["updated_at"]) > since:
                yield from self._files(repo)
            yield from self._pulls(repo, since)

    def _files(self, repo: Any) -> Iterator[Doc]:
        name = repo["full_name"]
        tree = get(self.http, f"/repos/{name}/git/trees/{repo['default_branch']}", recursive="true")
        for entry in tree["tree"]:
            if entry["type"] != "blob" or not indexed_file(entry["path"]):
                continue
            path = entry["path"]
            raw = self.http.get(f"/repos/{name}/raw/{path}")
            raw.raise_for_status()
            commit = get(self.http, f"/repos/{name}/commits", path=path, limit=1)[0]
            yield Doc(
                doc_id=f"gitea:file:{name}:{path}",
                source="gitea",
                container=name,
                url=f"{repo['html_url']}/src/branch/{repo['default_branch']}/{path}",
                title=f"{name}: {path}",
                body=raw.text,
                updated_at=datetime.fromisoformat(commit["created"]),
                owner=None,
                visibility=frozenset({f"gitea:repo:{name}"}),
            )

    def _pulls(self, repo: Any, since: datetime | None) -> Iterator[Doc]:
        name = repo["full_name"]
        for pull in gitea_pages(self.http, f"/repos/{name}/pulls", state="all", sort="recentupdate"):
            if since and datetime.fromisoformat(pull["updated_at"]) <= since:
                return  # sorted newest first
            yield self._pull_doc(name, pull)

    def _pull_doc(self, name: str, pull: Any) -> Doc:
        comments = gitea_pages(self.http, f"/repos/{name}/issues/{pull['number']}/comments")
        lines = [pull["title"], pull["body"] or ""]
        lines += [f"{comment['user']['login']}: {comment['body']}" for comment in comments]
        return Doc(
            doc_id=f"gitea:pull:{name}:{pull['number']}",
            source="gitea",
            container=name,
            url=pull["html_url"],
            title=f"{name} PR #{pull['number']}: {pull['title']} ({pull['state']})",
            body="\n".join(lines),
            updated_at=datetime.fromisoformat(pull["updated_at"]),
            owner=pull["user"]["login"],
            visibility=frozenset({f"gitea:repo:{name}"}),
        )

    def repo_files(self, name: str) -> list[Doc] | None:
        """The repo's indexed files as they are now; None if the repo is gone or restricted."""
        if self.denylist.blocks("gitea", name):
            return None
        response = self.http.get(f"/repos/{name}")
        if response.status_code in GONE:
            return None
        response.raise_for_status()
        return list(self._files(response.json()))

    def pull(self, name: str, number: int) -> Doc | None:
        """One pull request as it is now; None if it is gone or its repo is restricted."""
        if self.denylist.blocks("gitea", name):
            return None
        response = self.http.get(f"/repos/{name}/pulls/{number}")
        if response.status_code in GONE:
            return None
        response.raise_for_status()
        return self._pull_doc(name, response.json())

    def check(self, doc_id: str, username: str | None) -> Check:
        _, kind, repo, item = doc_id.split(":", 3)
        if self.denylist.blocks("gitea", repo):
            return "gone"
        path = f"/repos/{repo}/contents/{item}" if kind == "file" else f"/repos/{repo}/pulls/{item}"
        response = self.http.get(path)
        if response.status_code == 404:
            return "gone"
        response.raise_for_status()
        if username is None:
            return "ok"
        as_user = self.http.get(path, headers={"Sudo": username})
        return "ok" if as_user.status_code == 200 else "denied"
