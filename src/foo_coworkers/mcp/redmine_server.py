"""The foo-redmine MCP server: ``create_ticket`` and ``update_ticket``, run as the
requesting user via ``X-Redmine-Switch-User``, so Redmine's own roles decide, and
registered with the ``ask`` approval policy. Mounted in the app at ``/redmine/mcp``.

Why ours and not ``jztan/redmine-mcp-server``: the same guard as every tool in ~100 lines (DESIGN.md).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from fastmcp import Context, FastMCP
from fastmcp.dependencies import CurrentHeaders, Depends

from foo_coworkers import messages, prompts
from foo_coworkers.denylist import Denylist
from foo_coworkers.mcp import deps
from foo_coworkers.mcp.audit import AuditStore
from foo_coworkers.mcp.guard import Guard, RefusedError
from foo_coworkers.mcp.writes import SourceRefusedError, WriteKeys, Written, check_target, write_once
from foo_coworkers.services import Services

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None
REFUSALS = (403, 404, 412, 422)  # no right, not visible, unknown login (Switch-User), invalid


@dataclass(frozen=True)
class Issue:
    id: int
    subject: str
    project: str  # identifier


class Redmine:
    def __init__(self, client: httpx.AsyncClient, url: str, timeout: float, error_chars: int) -> None:
        self.url = url  # what people open: links are built from it
        self._client = client
        self._timeout = timeout
        self._error_chars = error_chars

    async def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int:
        body = {"issue": {"project_id": project, "subject": subject, "description": description}}
        response = await self._send("POST", "/issues.json", as_user, body)
        issue_id: int = response.json()["issue"]["id"]
        return issue_id

    async def project_visible(self, project: str, *, as_user: str) -> bool:
        """Redmine answers a new issue in a project the user can't see with 422 "Project cannot
        be blank", which reads like a bad request: ask first."""
        response = await self._client.get(
            f"/projects/{project}.json", headers={"X-Redmine-Switch-User": as_user}, timeout=self._timeout
        )
        if response.status_code in REFUSALS:
            return False
        response.raise_for_status()
        return True

    async def issue(self, issue_id: int, *, as_user: str) -> Issue | None:
        """The issue as ``as_user`` sees it, or None if it doesn't exist or they can't see it."""
        response = await self._client.get(
            f"/issues/{issue_id}.json", headers={"X-Redmine-Switch-User": as_user}, timeout=self._timeout
        )
        if response.status_code in REFUSALS:
            return None
        response.raise_for_status()
        issue = response.json()["issue"]
        project = await self._get(f"/projects/{issue['project']['id']}.json")
        return Issue(issue_id, issue["subject"], project["project"]["identifier"])

    async def statuses(self) -> dict[str, int]:
        found = await self._get("/issue_statuses.json")
        return {status["name"].lower(): status["id"] for status in found["issue_statuses"]}

    async def user_id(self, login: str) -> int | None:
        found = await self._get("/users.json", name=login)
        return next((user["id"] for user in found["users"] if user["login"] == login), None)

    async def update_issue(self, issue_id: int, *, as_user: str, fields: dict[str, Any]) -> None:
        await self._send("PUT", f"/issues/{issue_id}.json", as_user, {"issue": fields})

    async def _get(self, path: str, **params: Any) -> Any:
        response = await self._client.get(path, params=params, timeout=self._timeout)
        response.raise_for_status()
        return response.json()

    async def _send(self, method: str, path: str, as_user: str, body: dict[str, Any]) -> httpx.Response:
        response = await self._client.request(
            method, path, headers={"X-Redmine-Switch-User": as_user}, json=body, timeout=self._timeout
        )
        if response.status_code in REFUSALS:
            raise SourceRefusedError(
                messages.SOURCE_SAID.format(
                    status=response.status_code, body=response.text[: self._error_chars]
                )
            )
        response.raise_for_status()
        return response


class Tickets(Protocol):
    url: str

    async def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int: ...
    async def project_visible(self, project: str, *, as_user: str) -> bool: ...
    async def issue(self, issue_id: int, *, as_user: str) -> Issue | None: ...
    async def statuses(self) -> dict[str, int]: ...
    async def user_id(self, login: str) -> int | None: ...
    async def update_issue(self, issue_id: int, *, as_user: str, fields: dict[str, Any]) -> None: ...


class RedmineTools:
    def __init__(self, guard: Guard, denylist: Denylist, redmine: Tickets, keys: WriteKeys) -> None:
        self._guard = guard
        self._denylist = denylist
        self._redmine = redmine
        self._keys = keys

    async def create_ticket(
        self, headers: Headers, meta: Meta, project: str, subject: str, description: str
    ) -> str:
        arguments = {"project": project, "subject": subject, "description": description}
        async with self._guard.call("create_ticket", headers, meta, arguments) as call:
            check_target(call, self._denylist, "redmine", project)
            if not await self._redmine.project_visible(project, as_user=call.ctx.username):
                raise RefusedError(messages.TICKET_PROJECT_NOT_VISIBLE.format(project=project))

            async def create() -> Written:
                issue_id = await self._redmine.create_issue(
                    as_user=call.ctx.username, project=project, subject=subject, description=description
                )
                url = f"{self._redmine.url}/issues/{issue_id}"
                text = messages.TICKET_FILED.format(issue_id=issue_id, subject=subject, url=url)
                return Written(text, url, f"redmine:issue:{issue_id}", f"created #{issue_id}")

            return await write_once(call, self._keys, "Redmine", create)

    async def update_ticket(
        self,
        headers: Headers,
        meta: Meta,
        issue_id: int,
        notes: str | None,
        status: str | None,
        assignee: str | None,
    ) -> str:
        arguments = {"issue_id": issue_id, "notes": notes, "status": status, "assignee": assignee}
        async with self._guard.call("update_ticket", headers, meta, arguments) as call:
            if not (notes or status or assignee):
                raise RefusedError(messages.TICKET_NO_CHANGE)
            issue = await self._redmine.issue(issue_id, as_user=call.ctx.username)
            if issue is None:
                raise RefusedError(messages.TICKET_NOT_VISIBLE.format(issue_id=issue_id))
            check_target(call, self._denylist, "redmine", issue.project)
            fields = await self._fields(notes, status, assignee)

            async def update() -> Written:
                await self._redmine.update_issue(issue_id, as_user=call.ctx.username, fields=fields)
                url = f"{self._redmine.url}/issues/{issue_id}"
                changes = ", ".join(
                    part
                    for part in (
                        notes and "added a comment",
                        status and f"status {status}",
                        assignee and f"assigned to {assignee}",
                    )
                    if part
                )
                text = messages.TICKET_UPDATED.format(
                    issue_id=issue_id, subject=issue.subject, url=url, changes=changes
                )
                return Written(text, url, f"redmine:issue:{issue_id}", f"updated #{issue_id}: {changes}")

            return await write_once(call, self._keys, "Redmine", update)

    async def _fields(self, notes: str | None, status: str | None, assignee: str | None) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        if notes:
            fields["notes"] = notes
        if status:
            statuses = await self._redmine.statuses()
            if status.lower() not in statuses:
                raise RefusedError(
                    messages.TICKET_UNKNOWN_STATUS.format(status=status, statuses=", ".join(sorted(statuses)))
                )
            fields["status_id"] = statuses[status.lower()]
        if assignee:
            user_id = await self._redmine.user_id(assignee)
            if user_id is None:
                raise RefusedError(messages.TICKET_UNKNOWN_USER.format(login=assignee))
            fields["assigned_to_id"] = user_id
        return fields


def redmine_tools(
    services: Services = Depends(deps.services), guard: Guard = Depends(deps.guard)
) -> RedmineTools:
    settings = services.settings
    redmine = Redmine(
        services.knowledge.clients.redmine,
        settings.redmine_url,
        settings.mcp.redmine_timeout,
        settings.mcp.source_error_chars,
    )
    return RedmineTools(guard, settings.denylist, redmine, AuditStore(services.sessions))


def build_server() -> FastMCP:
    server = FastMCP("foo-redmine", instructions=prompts.text("mcp/redmine/instructions"))

    @server.tool(description=prompts.text("mcp/redmine/create_ticket"))
    async def create_ticket(
        project: str,
        subject: str,
        description: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: RedmineTools = Depends(redmine_tools),
    ) -> str:
        return await tools.create_ticket(headers, deps.tool_meta(ctx), project, subject, description)

    @server.tool(description=prompts.text("mcp/redmine/update_ticket"))
    async def update_ticket(
        issue_id: int,
        ctx: Context,
        notes: str | None = None,
        status: str | None = None,
        assignee: str | None = None,
        headers: dict[str, str] = CurrentHeaders(),
        tools: RedmineTools = Depends(redmine_tools),
    ) -> str:
        return await tools.update_ticket(headers, deps.tool_meta(ctx), issue_id, notes, status, assignee)

    return server
