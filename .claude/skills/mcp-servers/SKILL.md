---
name: mcp-servers
description: How to write, run, register and test our Python MCP servers (foo-knowledge, BookStack, Gitea, Redmine) behind the Mattermost Agents plugin. Covers the Python MCP SDK version split, streamable HTTP setup, how the requesting user's identity arrives and how to trust it, the missing channel context, approval policies by data sensitivity, and the stub-server test loop. Use when building or debugging any MCP tool server in this project.
---

# Our MCP servers

Why tools are MCP servers: `docs/DECISIONS.md` D-16. Identity: D-17. Channel audience: D-18. Plugin details: the `mattermost-agents` skill.

## Python SDK (2.x, verified 2026-11-28 with `mcp` 2.3.0)
- PyPI `mcp` **2.x renamed `FastMCP` to `MCPServer`**. Product code pins `mcp>=2.3,<3`; the D-19 spike still uses 1.x (`from mcp.server.fastmcp import FastMCP`), so don't copy its imports.
- Server: `server = MCPServer("name", instructions=...)`, tools with `@server.tool(description=...)`. Ours take both texts from `prompts/mcp/<server>.yaml` (`prompts.server_prompts("knowledge")`, D-54), never from docstrings: on Python 3.12 a docstring keeps its indentation, and the model would read it. `tests/mcp/test_prompts.py` checks every tool's description comes from the file. Sync tools run in a worker thread (`anyio.to_thread`), so blocking httpx/psycopg calls are fine. Raise `mcp.server.mcpserver.exceptions.ToolError` (we subclass it as `RefusedError`) to return `isError` with your message to the model.
- Inside a tool (`ctx: Context` parameter, `from mcp.server.mcpserver import Context`):
  - **headers:** `ctx.headers` (a Starlette `Headers`, case-insensitive; `None` on stdio).
  - **`_meta`:** `ctx.request_context.meta` is a plain dict (a `TypedDict`), not a pydantic model: no `.model_dump()`.
- HTTP app: `server.streamable_http_app(stateless_http=True, transport_security=TransportSecuritySettings(allowed_hosts=[...]))`, served with uvicorn; path `/mcp`. `run()`/`host=`/`port=` no longer go on the constructor.
- **Host-header protection:** with no `transport_security` and the default `host="127.0.0.1"`, 2.x turns protection on for localhost names only, so the plugin's `Host: host.docker.internal:<port>` gets rejected. Pass `allowed_hosts=["host.docker.internal:<port>", "localhost:<port>", "127.0.0.1:<port>"]` (what `foo_coworkers/mcp/serve.py` does).
- Client for tests: `mcp.Client(streamable_http_client(url, http_client=create_mcp_http_client(headers={...})))`, then `await c.call_tool(name, args, meta={...})` sends `_meta`.

## Networking
- Mattermost (in Docker) reaches a host process at `http://host.docker.internal:<port>/mcp`. **Binding the server to `127.0.0.1` works** (Docker Desktop forwards to host loopback; verified), so don't bind `0.0.0.0`. In compose, use the service name instead.
- Mattermost blocks private and reserved IPs for outbound calls. Every MCP host must be listed in `ServiceSettings.AllowedUntrustedInternalConnections` (space-separated hostnames/CIDRs). It's set to `host.docker.internal` now. A compose service name (e.g. `foo-knowledge`) will need adding too.

## Identity (verified, D-17)
- Every request: `X-Mattermost-UserID: <Mattermost user id of the requester>`, one MCP session per user. Map id → username via `GET /api/v4/users/<id>` (cache it), then act as that user in the source system (Gitea `Sudo`, Redmine `X-Redmine-Switch-User`, see `foo-env`).
- **The header is unsigned.** Require a shared-secret static header too (set `headers: {"X-Foo-Mcp-Key": ...}` on the server entry in the plugin config; verified sent) and reject requests without it. Don't publish the server's port outside the Docker network.
- **Admin static headers override `X-Mattermost-UserID`.** Never configure that header name in the plugin's `headers`.
- Discovery (`tools/list` from `GET /admin/mcp/tools`) arrives as the admin. Don't filter the tool list by user, because the plugin caches tool lists.

## Channel context: read it from `_meta` (D-27)
- Our **patched** Agents plugin (`plugin-patch/`) sends every remote tool call `_meta` keys `com.mattermost/channel_id`, `channel_type` (`D`/`G`/`P`/`O`), `team_id`, `bot_user_id`, `requesting_user_id`. In 2.x: `ctx.request_context.meta` (a dict).
- **DMs and group DMs carry no `team_id`** (the patch only sends it when the channel has a team; verified in a live DM). `CallContext.from_request` accepts that for `D`/`G` and sets `team_id=""`; it is still required for `O`/`P`.
- **Rules:**
  - Require `requesting_user_id == X-Mattermost-UserID`.
  - Take the coworker's scope from `bot_user_id` (D-04).
  - Apply the audience rule from D-18.
  - **No channel in `_meta`, or a requester mismatch → refuse the call.**
- Never add a `channel` parameter for access decisions. The model fills it in, and it can be faked (nano fell for it; gpt-5.5 resisted, but that's no guarantee).
- Approval policy: read tools → `auto_run_everywhere` (the `_meta` check is the guard); write tools → `ask` (D-06).

## Sessions
- Run servers in **stateless HTTP mode** (`stateless_http=True` on `streamable_http_app` in 2.x). With in-memory sessions, a server restart makes each user's next call fail with `session not found`: the plugin only reconnects on a closed connection, so the call fails and the next one reconnects.

## Our servers (WS-2)
| Server | Port | Tools | Run |
|---|---|---|---|
| `foo-knowledge` | 8790 | `search_knowledge`, `find_conflicts`, `get_document`, `who_owns`, `route_request` (all `auto_run_everywhere`) | `uv run python -m foo_coworkers.mcp.knowledge_server` |
| `foo-redmine` | 8791 | `create_ticket` (`ask`) | `uv run python -m foo_coworkers.mcp.redmine_server` |
- Every tool goes through `foo_coworkers/mcp/guard.py` (`Guard.call(...)` context manager): context → coworker → denylisted channel → tool body → audit row. Results pass `Guard.visible()` (scope, denylist, audience rule).
- Register (idempotent, keeps ids, toggles off/on, prints each server's tools as the plugin sees them): `uv run python scripts/register_mcp.py`.
- **Security layer (WS-7, D-59 to D-62):** the `Guard` takes `security=security.build(settings)` (`SecurityChecks`: limiter, screen, links; tests use `security.fakes.passing_checks()`). `Guard.call` counts rate limits; `visible`/`visible_claims` screen results (injection / sensitive data → title and text replaced by a note, citation kept) and add their urls to `call.links`, recorded for the citation check on an `ok` call. A tool that makes a link itself sets `call.links` (create_ticket does). The servers **refuse to start** while a file in `settings.security.secret_files` is group/world readable (`chmod 600`). The classifier needs `OPENAI_API_KEY`; if it fails, the tool call errors.
- Citation listener: `uv run python -m foo_coworkers.security listen` (one websocket per coworker bot, as the bot; tokens revoked on Ctrl-C/SIGTERM). Started with `&` from a script, SIGINT is ignored: stop it with `kill <pid of the python3 process>` (SIGTERM), not `pkill -INT`, or the bot tokens stay (revoke them via `GET /users/<bot>/tokens`, description "citation check"). Scan the index: `uv run python -m foo_coworkers.security scan` (~200 classifier calls the first time, cached after).
- The plugin persists a streamed reply **once**, at the end (one `posted` for the empty post, then the final text); every LLM reply carries `props.llm_requester_user_id`, our scheduler's posts don't.
- To stop a test server copy, kill the PID from `lsof -tiTCP:<port> -sTCP:LISTEN`; a `pgrep -f knowledge_server` also matches the lead's servers.
- Wiring: `main()` in each server builds the real pieces: `knowledge.build(settings)` (index, graph, access) and `DbCoworkerRegistry` (coworkers from foo-db, written by `provision`). Tests use `foo_coworkers/mcp/fakes.py`.
- Audit rows: `docker exec takehome-foo-db-1 psql -U foo -d foo -c "select * from audit.tool_calls order by id desc limit 10"`.
- An `ask` tool in a channel: after Accept, the result waits for **Share / Keep private** before the bot replies, so a script that only accepts sees no reply.

## Register and test loop
1. Run the server (`uv run path/to/server.py`).
2. Add or update it in the plugin config (`scripts/register_mcp.py` for ours; otherwise `plugin_api.py`, keeping existing `id`s; new entries use `id: ""`), with `tool_configs` for each tool's policy.
3. `plugin_api.py GET /admin/mcp/tools` → check the server's `error` is null and the tools are listed (no LLM cost).
4. Grant the tools to an agent (`enabledMCPTools: [{server_origin: <baseURL>, tool_name}]`).
5. Post as a test user (DM or `@agent` in `d19-identity-test`), poll the thread, read your server's log. `spikes/d19_identity/drive.py dm|channel "msg" [--root ID] [--accept-after S]` does this for lee.kowalski.
6. After changing a server's tools: `POST /admin/mcp/tools/cache/clear` (empty body) **and** turn the server off and on again in the config (`enabled` false → true). Users' open sessions keep the old tool list until then.

The stub (`spikes/d19_identity/stub_mcp.py`) logs every HTTP request and tool call to `.local/d19_stub.jsonl`. Copy its `HeaderLogger` middleware when debugging a new server.
