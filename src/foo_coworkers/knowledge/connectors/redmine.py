"""Redmine: issues with their comments (content) and project memberships (identity).

Readers of an issue are ``redmine:project:<identifier>``. A public project is
readable by every Redmine user (the built-in "Non member" role can view issues), so
its members are all active users; a private project's are its memberships, with
groups expanded. A private issue is narrowed to its author and assignee.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge import texts
from foo_coworkers.knowledge.clients import Clients, get, redmine_pages
from foo_coworkers.knowledge.connectors.base import GONE, Check
from foo_coworkers.knowledge.model import Doc, Identity


class Redmine:
    source: Source = "redmine"

    def __init__(self, clients: Clients) -> None:
        self.http = clients.redmine
        self.settings = clients.settings
        self.denylist = clients.settings.denylist
        self._logins: dict[int, str] | None = None
        self._projects: dict[int, Any] | None = None

    async def logins(self) -> dict[int, str]:
        if self._logins is None:
            users = await redmine_pages(self.http, "/users.json", "users")
            self._logins = {user["id"]: user["login"] for user in users}
        return self._logins

    async def projects(self) -> dict[int, Any]:
        if self._projects is None:
            self._projects = await self._indexable_projects()
        return self._projects

    async def _indexable_projects(self) -> dict[int, Any]:
        projects = await redmine_pages(self.http, "/projects.json", "projects")
        return {
            project["id"]: project
            for project in projects
            if not self.denylist.blocks("redmine", project["identifier"])
        }

    async def identity(self) -> Identity:
        identity = Identity()
        for project in (await self.projects()).values():
            principal = f"redmine:project:{project['identifier']}"
            for login in await self._readers(project):
                identity.memberships.add((login, principal))
        return identity

    async def _readers(self, project: Any) -> set[str]:
        logins = await self.logins()
        if project["is_public"]:
            return set(logins.values())
        user_ids = []
        path = f"/projects/{project['id']}/memberships.json"
        for membership in await redmine_pages(self.http, path, "memberships"):
            if "user" in membership:
                user_ids.append(membership["user"]["id"])
            else:
                group = await get(self.http, f"/groups/{membership['group']['id']}.json", include="users")
                user_ids.extend(user["id"] for user in group["group"]["users"])
        # Locked users are not in the active-users map, so they read nothing.
        return {logins[user_id] for user_id in user_ids if user_id in logins}

    async def documents(self, since: datetime | None) -> AsyncIterator[Doc]:
        for project in (await self.projects()).values():
            params: dict[str, Any] = {"project_id": project["id"], "status_id": "*"}
            if since:
                params["updated_on"] = f">={since:%Y-%m-%dT%H:%M:%SZ}"
            for issue in await redmine_pages(self.http, "/issues.json", "issues", **params):
                detail = (await get(self.http, f"/issues/{issue['id']}.json", include="journals"))["issue"]
                yield await self._doc(detail, project["identifier"])

    async def issue(self, issue_id: int) -> Doc | None:
        response = await self.http.get(f"/issues/{issue_id}.json", params={"include": "journals"})
        if response.status_code in GONE:
            return None
        response.raise_for_status()
        issue = response.json()["issue"]
        project = (await self.projects()).get(issue["project"]["id"])
        return await self._doc(issue, project["identifier"]) if project else None

    async def project_readers(self, identifier: str) -> tuple[str, set[str]] | None:
        """A project's principal and who can read it now; None if it is gone or restricted.
        Redmine sends no membership events, so sync refreshes this with each issue."""
        projects = (await self.projects()).values()
        project = next((item for item in projects if item["identifier"] == identifier), None)
        if project is None:
            return None
        return f"redmine:project:{identifier}", await self._readers(project)

    async def _doc(self, issue: Any, project: str) -> Doc:
        logins = await self.logins()
        lines = [issue["subject"], issue["description"] or ""]
        lines += [
            f"{journal['user']['name']}: {journal['notes']}"
            for journal in issue["journals"]
            if journal["notes"]
        ]
        assignee = logins.get(issue["assigned_to"]["id"]) if issue.get("assigned_to") else None
        visibility = {f"redmine:project:{project}"}
        if issue["is_private"]:
            author = logins.get(issue["author"]["id"])
            visibility = {f"user:{login}" for login in (author, assignee) if login}
        return Doc(
            doc_id=f"redmine:issue:{issue['id']}",
            source="redmine",
            container=project,
            url=f"{self.settings.redmine_url}/issues/{issue['id']}",
            title=f"#{issue['id']} {issue['subject']}",
            context=texts.CONTEXT_TICKET.format(
                tracker=issue["tracker"]["name"], project=issue["project"]["name"]
            ),
            body="\n".join(lines),
            updated_at=datetime.fromisoformat(issue["updated_on"]),
            owner=assignee,
            visibility=frozenset(visibility),
            status=issue["status"]["name"],
        )

    async def check(self, doc_id: str, username: str) -> Check:
        path = f"/issues/{doc_id.rsplit(':', 1)[1]}.json"
        response = await self.http.get(path)
        if response.status_code == 404:
            return "gone"
        response.raise_for_status()
        project_id = response.json()["issue"]["project"]["id"]
        if project_id not in await self._indexable_projects():  # the projects now, not cached
            return "gone"
        as_user = await self.http.get(path, headers={"X-Redmine-Switch-User": username})
        return "ok" if as_user.status_code == 200 else "denied"
