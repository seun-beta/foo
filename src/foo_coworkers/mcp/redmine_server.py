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

from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import connect
from foo_coworkers.denylist import DEFAULT_DENYLIST, Denylist
from foo_coworkers.mcp.audit import AuditStore, WriteClaim
from foo_coworkers.mcp.guard import Call, Guard, RefusedError
from foo_coworkers.mcp.mattermost import MattermostDirectory
from foo_coworkers.mcp.serve import serve
from foo_coworkers.settings import get_settings

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None


class RedmineError(Exception):
    """Redmine refused the request (for example the user can't add issues there)."""


class Redmine:
    """Redmine's REST API with the admin key, acting as one user per request."""

    def __init__(self, url: str, admin_api_key: str) -> None:
        self.url = url.rstrip("/")
        self._client = httpx.Client(
            base_url=self.url, headers={"X-Redmine-API-Key": admin_api_key}, timeout=20
        )

    def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int:
        response = self._client.post(
            "/issues.json",
            headers={"X-Redmine-Switch-User": as_user},
            json={"issue": {"project_id": project, "subject": subject, "description": description}},
        )
        if response.status_code in (403, 404, 422):
            raise RedmineError(f"Redmine said {response.status_code}: {response.text[:300]}")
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
                raise RefusedError(f"Refused: this coworker may not file tickets in {project!r}.")
            if self._denylist.blocks("redmine", project):
                raise RefusedError(f"Refused: {project!r} is a restricted project.")
            key = write_key(call)
            state, previous = self._keys.claim_write(key, call.tool, call.ctx.user_id)
            if state == "done":
                call.detail = "repeat of an earlier write"
                return f"Already filed: {previous} (this exact request was filed before, so not filed again)."
            if state == "running":
                raise RefusedError("Refused: the same ticket is being filed right now.")
            try:
                issue_id = self._redmine.create_issue(
                    as_user=call.ctx.username, project=project, subject=subject, description=description
                )
            except RedmineError as e:
                self._keys.release_write(key)
                raise RefusedError(f"Refused by Redmine: {e}") from None
            except Exception:
                self._keys.release_write(key)
                raise
            result = f"Ticket #{issue_id}: {self._redmine.url}/issues/{issue_id}"
            self._keys.finish_write(key, result)
            call.detail = f"created #{issue_id}"
            call.doc_ids = [f"redmine:issue:{issue_id}"]
            return f"Filed {result}"


def build_server(tools: RedmineTools) -> MCPServer:
    server = MCPServer("foo-redmine", instructions="File Redmine tickets on behalf of the user who asked.")

    @server.tool()
    def create_ticket(project: str, subject: str, description: str, ctx: Context) -> str:
        """File a Redmine ticket as the user who asked. ``project`` is the Redmine project
        identifier (for example ``it``). The user must approve the call first."""
        return tools.create_ticket(ctx.headers, ctx.request_context.meta, project, subject, description)

    return server


def main() -> None:
    settings = get_settings()
    audit = AuditStore(connect)
    guard = Guard(
        secret=settings.mcp_shared_secret,
        registry=DbCoworkerRegistry(psycopg.connect(settings.db_url, autocommit=True)),
        access=_NoReads(),
        denylist=DEFAULT_DENYLIST,
        directory=MattermostDirectory(settings.mm_url, settings.mm_admin_user, settings.mm_admin_password),
        audit=audit,
    )
    redmine = Redmine(settings.redmine_url, settings.redmine_admin_api_key)
    serve(build_server(RedmineTools(guard, DEFAULT_DENYLIST, redmine, audit)), settings.mcp_redmine_port)


class _NoReads:
    """foo-redmine returns no documents, so the audience rule never runs here."""

    def readers(self, ctx: Any) -> set[str]:
        raise AssertionError("foo-redmine never filters documents")

    def all_can_read(self, readers: set[str], visibility: Any) -> bool:
        raise AssertionError("foo-redmine never filters documents")


if __name__ == "__main__":
    main()
