---
name: mcp-servers
description: How to write, run, register and test our Python MCP servers (foo-knowledge, BookStack, Gitea, Redmine) behind the Mattermost Agents plugin. Covers the Python MCP SDK version split, streamable HTTP setup, how the requesting user's identity arrives and how to trust it, the missing channel context, approval policies by data sensitivity, and the stub-server test loop. Use when building or debugging any MCP tool server in this project.
---

# Our MCP servers

Why tools are MCP servers: `docs/DECISIONS.md` D-16. Identity: D-17. Channel audience: D-18. Plugin details: the `mattermost-agents` skill.

## Python SDK
- PyPI `mcp` **2.x renamed `FastMCP` to `MCPServer`** (`from mcp.server.mcpserver import MCPServer`), and other APIs changed. Pick one major per server and pin it. The D-19 spike pins `mcp>=1.20,<2` and uses `from mcp.server.fastmcp import FastMCP`. **Product code uses 2.x, pinned `mcp>=2.3,<3` in `pyproject.toml`** (`from mcp.server.mcpserver import MCPServer`); read the migration guide (py.sdk.modelcontextprotocol.io/v2/migration). The 1.x notes below (stateless_http, transport_security, request_context) need re-checking against 2.x.
- Transport: **streamable HTTP** (the plugin has no stdio; SSE is only a fallback). The spike serves `mcp.streamable_http_app()` with uvicorn on `0.0.0.0:8787`, path `/mcp`.
- FastMCP turns on DNS-rebinding (Host header) protection by default. The plugin calls with `Host: host.docker.internal:8787`, so either set `TransportSecuritySettings(allowed_hosts=[...])` or disable it (spike only).
- Inside a tool, `ctx.request_context.request` is the Starlette request (headers), and `ctx.request_context.meta` is the `_meta` (always `None` from the plugin for remote servers).

## Networking
- Mattermost (in Docker) reaches a host process at `http://host.docker.internal:<port>/mcp`. In compose, use the service name instead.
- Mattermost blocks private and reserved IPs for outbound calls. Every MCP host must be listed in `ServiceSettings.AllowedUntrustedInternalConnections` (space-separated hostnames/CIDRs). It's set to `host.docker.internal` now. A compose service name (e.g. `foo-knowledge`) will need adding too.

## Identity (verified, D-17)
- Every request: `X-Mattermost-UserID: <Mattermost user id of the requester>`, one MCP session per user. Map id → username via `GET /api/v4/users/<id>` (cache it), then act as that user in the source system (Gitea `Sudo`, Redmine `X-Redmine-Switch-User`, see `foo-env`).
- **The header is unsigned.** Require a shared-secret static header too (set `headers: {"X-Foo-Mcp-Key": ...}` on the server entry in the plugin config; verified sent) and reject requests without it. Don't publish the server's port outside the Docker network.
- **Admin static headers override `X-Mattermost-UserID`.** Never configure that header name in the plugin's `headers`.
- Discovery (`tools/list` from `GET /admin/mcp/tools`) arrives as the admin. Don't filter the tool list by user, because the plugin caches tool lists.

## Channel context: read it from `_meta` (D-27)
- Our **patched** Agents plugin (`plugin-patch/`) sends every remote tool call `_meta` keys `com.mattermost/channel_id`, `channel_type` (`D`/`G`/`P`/`O`), `team_id`, `bot_user_id`, `requesting_user_id`. In FastMCP 1.x: `ctx.request_context.meta.model_dump()`.
- **Rules:**
  - Require `requesting_user_id == X-Mattermost-UserID`.
  - Take the coworker's scope from `bot_user_id` (D-04).
  - Apply the audience rule from D-18.
  - **No channel in `_meta`, or a requester mismatch → refuse the call.**
- Never add a `channel` parameter for access decisions. The model fills it in, and it can be faked (nano fell for it; gpt-5.5 resisted, but that's no guarantee).
- Approval policy: read tools → `auto_run_everywhere` (the `_meta` check is the guard); write tools → `ask` (D-06).

## Sessions
- Run servers in **stateless HTTP mode** (the stub now does, and its first call after a restart works) (`stateless_http=True` in FastMCP 1.x). With in-memory sessions, a server restart makes each user's next call fail with `session not found`: the plugin only reconnects on a closed connection, so the call fails and the next one reconnects.

## Register and test loop
1. Run the server (`uv run path/to/server.py`).
2. Add or update it in the plugin config with `plugin_api.py` (keep existing `id`s; new entries use `id: ""`), with `tool_configs` for each tool's policy.
3. `plugin_api.py GET /admin/mcp/tools` → check the server's `error` is null and the tools are listed (no LLM cost).
4. Grant the tools to an agent (`enabledMCPTools: [{server_origin: <baseURL>, tool_name}]`).
5. Post as a test user (DM or `@agent` in `d19-identity-test`), poll the thread, read your server's log. `spikes/d19_identity/drive.py dm|channel "msg" [--root ID] [--accept-after S]` does this for lee.kowalski.
6. After changing a server's tools: `POST /admin/mcp/tools/cache/clear` (empty body) **and** turn the server off and on again in the config (`enabled` false → true). Users' open sessions keep the old tool list until then.

The stub (`spikes/d19_identity/stub_mcp.py`) logs every HTTP request and tool call to `.local/d19_stub.jsonl`. Copy its `HeaderLogger` middleware when debugging a new server.
