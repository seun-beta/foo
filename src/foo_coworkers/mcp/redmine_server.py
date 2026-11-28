"""The foo-redmine MCP server: one write tool, ``create_ticket``, run as the requesting
user (D-17) and registered with the ``ask`` approval policy (D-06).

    uv run python -m foo_coworkers.mcp.redmine_server      # http://127.0.0.1:8791/mcp

Why ours and not ``jztan/redmine-mcp-server``: see D-36.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any, Protocol

import httpx
import psycopg
from mcp.server.mcpserver import Context, MCPServer

from foo_coworkers import security
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import connect
from foo_coworkers.denylist import Denylist
from foo_coworkers.mcp.audit import AuditStore, WriteClaim
from foo_coworkers.mcp.guard import Call, Guard, RefusedError
from foo_coworkers.mcp.mattermost import MattermostDirectory
from foo_coworkers.mcp.serve import serve
from foo_coworkers.prompts import MESSAGES, server_prompts
from foo_coworkers.settings import get_settings

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None


class RedmineError(Exception):
    """Redmine refused the request (for example the user can't add issues there)."""


class Redmine:
    """Redmine's REST API with the admin key, acting as one user per request."""

    def __init__(self, url: str, admin_api_key: str, timeout: float, error_chars: int) -> None:
        self.url = url.rstrip("/")
        self._client = httpx.Client(
            base_url=self.url, headers={"X-Redmine-API-Key": admin_api_key}, timeout=timeout
        )
        self._error_chars = error_chars

    def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int:
        response = self._client.post(
            "/issues.json",
            headers={"X-Redmine-Switch-User": as_user},
            json={"issue": {"project_id": project, "subject": subject, "description": description}},
        )
        if response.status_code in (403, 404, 422):
            raise RedmineError(
                MESSAGES.redmine_said.format(
                    status=response.status_code, body=response.text[: self._error_chars]
                )
            )
        response.raise_for_status()
        issue_id: int = response.json()["issue"]["id"]
        return issue_id


class IssueCreator(Protocol):
    url: str

    def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int: ...


class WriteKeys(Protocol):
    def claim_write(self, key: str, tool: str, user_id: str) -> WriteClaim: ...
    def finish_write(self, key: str, result: str) -> None: ...
    def release_write(self, key: str) -> None: ...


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

    def create_ticket(
        self, headers: Headers, meta: Meta, project: str, subject: str, description: str
    ) -> str:
        arguments = {"project": project, "subject": subject, "description": description}
        with self._guard.call("create_ticket", headers, meta, arguments) as call:
            if not call.coworker.scope.allows("redmine", project):
                raise RefusedError(MESSAGES.ticket_project_out_of_scope.format(project=project))
            if self._denylist.blocks("redmine", project):
                raise RefusedError(MESSAGES.ticket_project_restricted.format(project=project))
            key = write_key(call)
            state, previous = self._keys.claim_write(key, call.tool, call.ctx.user_id)
            if state == "done":
                call.detail = "repeat of an earlier write"
                return MESSAGES.ticket_already_filed.format(previous=previous)
            if state == "running":
                raise RefusedError(MESSAGES.ticket_in_progress)
            try:
                issue_id = self._redmine.create_issue(
                    as_user=call.ctx.username, project=project, subject=subject, description=description
                )
            except RedmineError as error:
                self._keys.release_write(key)
                raise RefusedError(MESSAGES.ticket_refused_by_redmine.format(error=error)) from None
            except Exception:
                self._keys.release_write(key)
                raise
            result = MESSAGES.ticket.format(issue_id=issue_id, url=self._redmine.url)
            self._keys.finish_write(key, result)
            call.detail = f"created #{issue_id}"
            call.doc_ids = [f"redmine:issue:{issue_id}"]
            call.links = [f"{self._redmine.url}/issues/{issue_id}"]
            return MESSAGES.ticket_filed.format(ticket=result)


PROMPTS = server_prompts("redmine")


def build_server(tools: RedmineTools) -> MCPServer:
    """The MCP server; what the model reads about it comes from prompts/mcp/redmine.yaml."""
    server = MCPServer("foo-redmine", instructions=PROMPTS.instructions)

    @server.tool(description=PROMPTS.tools["create_ticket"])
    def create_ticket(project: str, subject: str, description: str, ctx: Context) -> str:
        return tools.create_ticket(ctx.headers, ctx.request_context.meta, project, subject, description)

    return server


def main() -> None:
    settings = get_settings()
    audit = AuditStore(connect)
    guard = Guard(
        secret=settings.mcp_shared_secret,
        registry=DbCoworkerRegistry(psycopg.connect(settings.db_url, autocommit=True)),
        access=_NoReads(),
        denylist=settings.denylist,
        directory=MattermostDirectory(
            settings.mm_url,
            settings.mm_admin_user,
            settings.mm_admin_password,
            settings.mcp.directory_timeout,
        ),
        audit=audit,
        security=security.build(settings),
    )
    redmine = Redmine(
        settings.redmine_url,
        settings.redmine_admin_api_key,
        settings.mcp.redmine_timeout,
        settings.mcp.redmine_error_chars,
    )
    serve(
        build_server(RedmineTools(guard, settings.denylist, redmine, audit)),
        settings.mcp.redmine_port,
        settings.mcp,
    )


class _NoReads:
    """foo-redmine returns no documents, so the audience rule never runs here."""

    def readers(self, ctx: Any) -> set[str]:
        raise AssertionError("foo-redmine never filters documents")

    def all_can_read(self, readers: set[str], visibility: Any) -> bool:
        raise AssertionError("foo-redmine never filters documents")


if __name__ == "__main__":
    main()
