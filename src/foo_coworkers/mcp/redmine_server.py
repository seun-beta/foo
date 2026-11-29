"""The foo-redmine MCP server: one write tool, ``create_ticket``, run as the requesting
user (D-17) and registered with the ``ask`` approval policy (D-06). Mounted in the app at
``/redmine/mcp`` (``app.py``).

Why ours and not ``jztan/redmine-mcp-server``: see D-36.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any, Protocol

import httpx
from fastmcp import Context, FastMCP
from fastmcp.dependencies import CurrentHeaders, Depends

from foo_coworkers.denylist import Denylist
from foo_coworkers.mcp import deps
from foo_coworkers.mcp.audit import AuditStore, WriteClaim
from foo_coworkers.mcp.guard import Call, Guard, RefusedError
from foo_coworkers.observability import tracing
from foo_coworkers.prompts import MESSAGES, server_prompts
from foo_coworkers.services import Services

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None


class RedmineError(Exception):
    """Redmine refused the request (for example the user can't add issues there)."""


class Redmine:
    """Redmine's REST API with the admin key (the shared admin client), acting as one user per
    request."""

    def __init__(self, client: httpx.AsyncClient, url: str, timeout: float, error_chars: int) -> None:
        self.url = url  # what people open: the ticket link is built from it (D-68)
        self._client = client
        self._timeout = timeout
        self._error_chars = error_chars

    async def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int:
        with tracing.span(
            "create-redmine-issue", input={"as_user": as_user, "project": project, "subject": subject}
        ) as span:
            response = await self._client.post(
                "/issues.json",
                headers={"X-Redmine-Switch-User": as_user},
                json={"issue": {"project_id": project, "subject": subject, "description": description}},
                timeout=self._timeout,
            )
            span.update(metadata={"status": response.status_code})
            if response.status_code in (403, 404, 422):
                raise RedmineError(
                    MESSAGES.redmine_said.format(
                        status=response.status_code, body=response.text[: self._error_chars]
                    )
                )
            response.raise_for_status()
            issue_id: int = response.json()["issue"]["id"]
            span.update(output={"issue_id": issue_id})
        return issue_id


class IssueCreator(Protocol):
    url: str

    async def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int: ...


class WriteKeys(Protocol):
    async def claim_write(self, key: str, tool: str, user_id: str) -> WriteClaim: ...
    async def finish_write(self, key: str, result: str) -> None: ...
    async def release_write(self, key: str) -> None: ...


def write_key(call: Call) -> str:
    """The same coworker, requester, conversation, tool and arguments give the same key,
    so a retried or repeated call doesn't create a second ticket (D-06, D-35)."""
    ctx = call.ctx
    parts = [ctx.bot_user_id, ctx.user_id, ctx.channel_id, call.tool, dict(call.arguments)]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


class RedmineTools:
    def __init__(self, guard: Guard, denylist: Denylist, redmine: IssueCreator, keys: WriteKeys) -> None:
        self._guard = guard
        self._denylist = denylist
        self._redmine = redmine
        self._keys = keys

    async def create_ticket(
        self, headers: Headers, meta: Meta, project: str, subject: str, description: str
    ) -> str:
        arguments = {"project": project, "subject": subject, "description": description}
        async with self._guard.call("create_ticket", headers, meta, arguments) as call:
            if not call.coworker.scope.allows("redmine", project):
                raise RefusedError(MESSAGES.ticket_project_out_of_scope.format(project=project))
            if self._denylist.blocks("redmine", project):
                raise RefusedError(MESSAGES.ticket_project_restricted.format(project=project))
            key = write_key(call)
            state, previous = await self._keys.claim_write(key, call.tool, call.ctx.user_id)
            if state == "done":
                call.detail = "repeat of an earlier write"
                return call.reply(MESSAGES.ticket_already_filed.format(previous=previous))
            if state == "running":
                raise RefusedError(MESSAGES.ticket_in_progress)
            try:
                issue_id = await self._redmine.create_issue(
                    as_user=call.ctx.username, project=project, subject=subject, description=description
                )
            except RedmineError as error:
                await self._keys.release_write(key)
                raise RefusedError(MESSAGES.ticket_refused_by_redmine.format(error=error)) from None
            except Exception:
                await self._keys.release_write(key)
                raise
            result = MESSAGES.ticket.format(issue_id=issue_id, url=self._redmine.url)
            await self._keys.finish_write(key, result)
            call.detail = f"created #{issue_id}"
            call.doc_ids = [f"redmine:issue:{issue_id}"]
            call.links = [f"{self._redmine.url}/issues/{issue_id}"]
            return call.reply(MESSAGES.ticket_filed.format(ticket=result))


PROMPTS = server_prompts("redmine")


def redmine_tools(
    services: Services = Depends(deps.services), guard: Guard = Depends(deps.guard)
) -> RedmineTools:
    settings = services.settings
    redmine = Redmine(
        services.knowledge.clients.redmine,
        settings.redmine_url,
        settings.mcp.redmine_timeout,
        settings.mcp.redmine_error_chars,
    )
    return RedmineTools(guard, settings.denylist, redmine, AuditStore(services.sessions))


def build_server() -> FastMCP:
    """The MCP server; what the model reads about it comes from prompts/mcp/redmine.yaml."""
    server = FastMCP("foo-redmine", instructions=PROMPTS.instructions)

    @server.tool(description=PROMPTS.tools["create_ticket"])
    async def create_ticket(
        project: str,
        subject: str,
        description: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: RedmineTools = Depends(redmine_tools),
    ) -> str:
        return await tools.create_ticket(headers, deps.tool_meta(ctx), project, subject, description)

    return server
