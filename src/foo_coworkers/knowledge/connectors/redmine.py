"""Redmine: issues with their comments (content) and project memberships (identity).

Readers of an issue are ``redmine:project:<identifier>``. A public project is
readable by every Redmine user (the built-in "Non member" role can view issues), so
its members are all active users; a private project's are its memberships, with
groups expanded. A private issue is narrowed to its author and assignee.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from functools import cached_property
from typing import Any

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge.clients import Clients, get, redmine_pages
from foo_coworkers.knowledge.connectors.base import GONE, Check
from foo_coworkers.knowledge.model import Doc, Identity


class Redmine:
    source: Source = "redmine"

    def __init__(self, clients: Clients) -> None:
        self.http = clients.redmine
        self.settings = clients.settings
        self.denylist = clients.settings.denylist

    @cached_property
    def _logins(self) -> dict[int, str]:
        return {user["id"]: user["login"] for user in redmine_pages(self.http, "/users.json", "users")}

    @cached_property
    def _projects(self) -> dict[int, Any]:
        """Projects that may be indexed (restricted ones left out), by id."""
        return {
            project["id"]: project
            for project in redmine_pages(self.http, "/projects.json", "projects")
            if not self.denylist.blocks("redmine", project["identifier"])
        }

    def identity(self) -> Identity:
        identity = Identity()
        for project in self._projects.values():
            principal = f"redmine:project:{project['identifier']}"
            for login in self._readers(project):
                identity.memberships.add((login, principal))
        return identity

    def _readers(self, project: Any) -> set[str]:
        if project["is_public"]:
            return set(self._logins.values())
        user_ids = []
        path = f"/projects/{project['id']}/memberships.json"
        for membership in redmine_pages(self.http, path, "memberships"):
            if "user" in membership:
                user_ids.append(membership["user"]["id"])
            else:
                group = get(self.http, f"/groups/{membership['group']['id']}.json", include="users")
                user_ids.extend(user["id"] for user in group["group"]["users"])
        # Locked users are not in the active-users map, so they read nothing.
        return {self._logins[user_id] for user_id in user_ids if user_id in self._logins}

    def documents(self, since: datetime | None) -> Iterator[Doc]:
        for project in self._projects.values():
            params: dict[str, Any] = {"project_id": project["id"], "status_id": "*"}
            if since:
                params["updated_on"] = f">={since:%Y-%m-%dT%H:%M:%SZ}"
            for issue in redmine_pages(self.http, "/issues.json", "issues", **params):
                detail = get(self.http, f"/issues/{issue['id']}.json", include="journals")["issue"]
                yield self._doc(detail, project["identifier"])

    def issue(self, issue_id: int) -> Doc | None:
        """One issue as it is now; None if it is gone or in a restricted project."""
        response = self.http.get(f"/issues/{issue_id}.json", params={"include": "journals"})
        if response.status_code in GONE:
            return None
        response.raise_for_status()
        issue = response.json()["issue"]
        project = self._projects.get(issue["project"]["id"])
        return self._doc(issue, project["identifier"]) if project else None

    def project_readers(self, identifier: str) -> tuple[str, set[str]] | None:
        """A project's principal and who can read it now; None if it is gone or restricted.
        Redmine sends no membership events, so sync refreshes this with each issue."""
        project = next((item for item in self._projects.values() if item["identifier"] == identifier), None)
        if project is None:
            return None
        return f"redmine:project:{identifier}", self._readers(project)

    def _doc(self, issue: Any, project: str) -> Doc:
        lines = [issue["subject"], issue["description"] or ""]
        lines += [
            f"{journal['user']['name']}: {journal['notes']}"
            for journal in issue["journals"]
            if journal["notes"]
        ]
        assignee = self._logins.get(issue["assigned_to"]["id"]) if issue.get("assigned_to") else None
        visibility = {f"redmine:project:{project}"}
        if issue["is_private"]:
            author = self._logins.get(issue["author"]["id"])
            visibility = {f"user:{login}" for login in (author, assignee) if login}
        return Doc(
            doc_id=f"redmine:issue:{issue['id']}",
            source="redmine",
            container=project,
            url=f"{self.settings.redmine_url}/issues/{issue['id']}",
            title=f"#{issue['id']} {issue['subject']}",
            body="\n".join(lines),
            updated_at=datetime.fromisoformat(issue["updated_on"]),
            owner=assignee,
            visibility=frozenset(visibility),
        )

    def check(self, doc_id: str, username: str | None) -> Check:
        path = f"/issues/{doc_id.rsplit(':', 1)[1]}.json"
        response = self.http.get(path)
        if response.status_code == 404:
            return "gone"
        response.raise_for_status()
        project_id = response.json()["issue"]["project"]["id"]
        if project_id not in self._project_ids_now():
            return "gone"
        if username is None:
            return "ok"
        as_user = self.http.get(path, headers={"X-Redmine-Switch-User": username})
        return "ok" if as_user.status_code == 200 else "denied"

    def _project_ids_now(self) -> set[int]:
        projects = redmine_pages(self.http, "/projects.json", "projects")
        return {
            project["id"]
            for project in projects
            if not self.denylist.blocks("redmine", project["identifier"])
        }
