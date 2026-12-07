"""The app's OpenAPI document (``/docs``): every endpoint and the webhooks' docs. FastAPI only
documents its own routes, so each mounted MCP server is added here as one JSON-RPC endpoint with
its tools and an example per tool, and each websocket listener as a docs-only placeholder (the
app connects out, so there is nothing to call)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastmcp import FastMCP

from foo_coworkers.contracts import MCP_SECRET_HEADER, META_KEYS, META_PREFIX, USER_ID_HEADER

DESCRIPTION = """\
Four MCP servers (called by the Agents plugin), the webhooks of Gitea, Redmine and BookStack, the
`/coworker` slash command, and two websocket listeners (docs only: the app connects out).
"""
MCP_TAG = "MCP servers"
WEBHOOK_TAG = "Webhooks"
LISTENER_TAG = "Websocket listeners"
TAGS = [
    {"name": MCP_TAG, "description": "Called by the Agents plugin; one server per system."},
    {"name": WEBHOOK_TAG, "description": "Called by Gitea, Redmine and BookStack when something changes."},
    {"name": "Slash command", "description": "`/coworker`: Mattermost calls these."},
    {"name": LISTENER_TAG, "description": "Docs only: the app connects out to Mattermost's websocket."},
]
LISTENERS = {
    "/listeners/sync": (
        "Sync listener (docs only)",
        "Connects as the admin. Posts, edits, deletes and membership changes queue a sync task.",
    ),
    "/listeners/citations": (
        "Citation listener (docs only)",
        "One connection per coworker bot. Flags links in its replies that point outside our systems.",
    ),
}
WEBHOOK_SUMMARY = "Receive a Gitea, Redmine or BookStack webhook"
WEBHOOK_DESCRIPTION = """\
Called by the source when something changes (registered by `setup webhooks`). The app checks the
signature, queues one Celery `foo.sync_item` task per changed item and answers 200 at once. The
worker fetches the item's current state: payloads are never trusted or stored.

**`gitea`**
- Proof: `X-Gitea-Signature` = hex HMAC-SHA256 of the body with `FOO_SYNC__GITEA_SECRET`.
- Events (`X-Gitea-Event`): `push` and `repository` (re-read the repo's files), `pull_request`,
  `issue_comment` on a pull request.

**`redmine`**
- Proof: `X-Redmine-Signature-256` = `sha256=` + hex HMAC-SHA256 of the body with
  `FOO_SYNC__REDMINE_SECRET`.
- Events (`type`): `issue.created`, `issue.updated` (comments too), `issue.deleted`.

**`bookstack`**
- Proof: `?token=` equal to `FOO_SYNC__BOOKSTACK_SECRET` (BookStack can't sign).
- Events (`event`): page create, update, delete, restore and move; chapter move and delete, book
  update and delete (re-check the book's pages); `permissions_update`; role and user changes
  (re-read BookStack's roles).

Other events answer 200 and queue nothing. BookStack and Redmine deliver once and never retry; the
crawl every 3 hours catches what a webhook missed.

Sign a test body: `printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SECRET"`.
"""
WEBHOOK_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"description": "Body not understood"},
    401: {"description": "Bad signature or token"},
    404: {"description": "Unknown source"},
    413: {"description": "Body over 5 MB"},
}
WEBHOOK_EXTRA: dict[str, Any] = {
    "parameters": [
        {"name": "X-Gitea-Event", "in": "header", "schema": {"type": "string"}, "example": "push"},
        {"name": "X-Gitea-Signature", "in": "header", "schema": {"type": "string"}},
        {"name": "X-Redmine-Signature-256", "in": "header", "schema": {"type": "string"}},
        {"name": "token", "in": "query", "description": "BookStack only", "schema": {"type": "string"}},
    ],
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {"type": "object"},
                "examples": {
                    "gitea push": {
                        "value": {"ref": "refs/heads/main", "repository": {"full_name": "foo/inventory"}}
                    },
                    "gitea pull_request": {
                        "value": {
                            "action": "opened",
                            "pull_request": {"number": 1},
                            "repository": {"full_name": "foo/inventory"},
                        }
                    },
                    "redmine issue.updated": {
                        "value": {"type": "issue.updated", "data": {"issue": {"id": 250}}}
                    },
                    "bookstack page_update": {
                        "value": {
                            "event": "page_update",
                            "related_item": {"id": 2, "type": "page"},
                            "url": "http://localhost:6875/books/company-policies/page/data-retention-policy",
                        }
                    },
                },
            }
        },
    },
}
PLACEHOLDERS: dict[str, Any] = {"string": "", "integer": 0, "number": 0, "boolean": False, "array": []}
META_EXAMPLE = {META_PREFIX + key: "" for key in META_KEYS} | {META_PREFIX + "channel_type": "O"}


def rpc(method: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


async def mcp_operation(server: FastMCP) -> dict[str, Any]:
    tools = await server.list_tools()
    examples: dict[str, Any] = {"tools/list": {"value": rpc("tools/list", {})}}
    for tool in tools:
        schema = tool.parameters
        arguments = {
            name: PLACEHOLDERS[schema["properties"][name]["type"]] for name in schema.get("required", [])
        }
        params = {"name": tool.name, "arguments": arguments, "_meta": META_EXAMPLE}
        examples[tool.name] = {"value": rpc("tools/call", params)}
    listing = "\n".join(
        f"- `{tool.name}`: {(tool.description or '').partition(chr(10))[0]}" for tool in tools
    )
    headers = [
        {"name": MCP_SECRET_HEADER, "in": "header", "required": True, "schema": {"type": "string"}},
        {"name": USER_ID_HEADER, "in": "header", "required": True, "schema": {"type": "string"}},
    ]
    return {
        "tags": [MCP_TAG],
        "summary": f"{server.name} (MCP, JSON-RPC)",
        "description": f"{server.instructions or ''}\n\n**Tools**\n{listing}",
        "parameters": headers,
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"type": "object"}, "examples": examples}},
        },
        "responses": {
            "200": {
                "description": "JSON-RPC result",
                "content": {"application/json": {"schema": {"type": "object"}}},
            }
        },
    }


def listener_operation(summary: str, description: str) -> dict[str, Any]:
    return {
        "tags": [LISTENER_TAG],
        "summary": summary,
        "description": description,
        "responses": {"404": {"description": "Not a real route"}},
    }


async def install(app: FastAPI, servers: dict[str, FastMCP]) -> None:
    """Serve FastAPI's schema for ``app`` plus ``POST /<name>/mcp`` for each mounted server
    (FastAPI's "extending OpenAPI" pattern; the tool lists are read once, here)."""
    paths = {f"/{name}/mcp": {"post": await mcp_operation(server)} for name, server in servers.items()}
    paths |= {path: {"get": listener_operation(*text)} for path, text in LISTENERS.items()}

    def schema() -> dict[str, Any]:
        if not app.openapi_schema:
            app.openapi_schema = get_openapi(
                title=app.title, version=app.version, description=DESCRIPTION, routes=app.routes, tags=TAGS
            )
            app.openapi_schema["paths"].update(paths)
        return app.openapi_schema

    app.openapi = schema  # type: ignore[method-assign]
