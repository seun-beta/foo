---
name: mcp-servers
description: How to write, run, register and test our Python MCP servers (foo-knowledge, BookStack, Gitea, Redmine) behind the Mattermost Agents plugin. Covers the Python MCP SDK version split, streamable HTTP setup, how the requesting user's identity arrives and how to trust it, the missing channel context, approval policies by data sensitivity, and the stub-server test loop. Use when building or debugging any MCP tool server in this project.
---

# Our MCP servers

Why tools are MCP servers: `docs/DECISIONS.md` D-16. Identity: D-17. Channel audience: D-18. Plugin details: the `mattermost-agents` skill.

## fastmcp (D-64, verified 2026-11-28 with `fastmcp` 4.2.6 on `mcp` 2.3.0)
- Server: `server = FastMCP("name", instructions=...)`, async tools with `@server.tool(description=...)`. Descriptions and instructions are the Langfuse prompts `mcp/<server>/instructions` and `mcp/<server>/<tool>` (`prompts.text(...)` in `build_server`, D-75; a new tool needs its prompt in Langfuse and a seed in `foo_coworkers/llm_prompts/mcp.py`); `tests/mcp/test_prompts.py` checks them. Raise `fastmcp.exceptions.ToolError` (our `RefusedError` subclasses it) to return `isError` with the message.
- Inside a tool: `ctx: Context` (from `fastmcp`), `headers: dict[str, str] = CurrentHeaders()` (lower-cased names), raw `_meta` = `ctx.request_context.meta` (`mcp/deps.py` `tool_meta`).
- **Dependency injection:** `from fastmcp.dependencies import Depends, CurrentRequest`. Injected parameters stay out of the tool's schema (`test_injected_parameters_are_not_in_the_tool_schemas`). Nested `Depends` share one instance per call. **A plain async generator is not treated as a dependency with cleanup**; return an async context manager (`@asynccontextmanager`, or `db.session_scope(...)`) instead. Ours: `mcp/deps.py` `services` (from `request.state`), `session`, `knowledge`, `guard`; each server adds `knowledge_tools` / `redmine_tools`.
- Mounting: `server.http_app(path="/mcp", stateless_http=True, allowed_hosts=[public_host])`, mounted in FastAPI at `/knowledge` and `/redmine`; the app's lifespan must enter each mounted app's `lifespan`. Lifespan state (`yield {"services": ...}`) reaches the mounted apps as `request.state`. `allowed_hosts` are host names without ports; localhost names are always allowed.
- Client for tests: `fastmcp.Client(StreamableHttpTransport(url, headers={...}))`, `await c.call_tool(name, args, meta={...})` sends `_meta`. `await server.list_tools()` lists tools without HTTP.
- The Agents plugin (Go MCP client) talks to fastmcp servers unchanged (tools listed, calls verified 2026-11-28).

## Networking
- The app is the Compose service `app` (D-68), no published port: Mattermost reaches `http://app:8790/knowledge/mcp` and `/redmine/mcp`; fastmcp's `allowed_hosts` is `[app]` (`app.public_host`). A host test copy on 8792–8799 is reachable from Mattermost only at `host.docker.internal`, which is no longer in the allowed list below: test such copies with `fastmcp.Client` from the host, not through the plugin.
- Mattermost blocks private and reserved IPs for outbound calls. Every MCP host must be listed in `ServiceSettings.AllowedUntrustedInternalConnections` (space-separated hostnames/CIDRs). It's set to `app` (2026-11-29).

## Identity (verified, D-17)
- Every request: `X-Mattermost-UserID: <Mattermost user id of the requester>`, one MCP session per user. Map id → username via `GET /api/v4/users/<id>` (cache it), then act as that user in the source system (Gitea `Sudo`, Redmine `X-Redmine-Switch-User`, see `foo-env`).
- **The header is unsigned.** Require a shared-secret static header too (set `headers: {"X-Foo-Mcp-Key": ...}` on the server entry in the plugin config; verified sent) and reject requests without it. Don't publish the server's port outside the Docker network.
- **Admin static headers override `X-Mattermost-UserID`.** Never configure that header name in the plugin's `headers`.
- Discovery (`tools/list` from `GET /admin/mcp/tools`) arrives as the admin. Don't filter the tool list by user, because the plugin caches tool lists.

## Channel context: read it from `_meta` (D-27)
- Our **patched** Agents plugin (`plugin-patch/`) sends every remote tool call `_meta` keys `com.mattermost/channel_id`, `channel_type` (`D`/`G`/`P`/`O`), `team_id`, `bot_user_id`, `requesting_user_id`. In fastmcp: `ctx.request_context.meta` (a dict).
- **DMs and group DMs carry no `team_id`** (the patch only sends it when the channel has a team; verified in a live DM). `CallContext.from_request` accepts that for `D`/`G` and sets `team_id=""`; it is still required for `O`/`P`.
- **Rules:**
  - Require `requesting_user_id == X-Mattermost-UserID`.
  - Take the coworker's scope from `bot_user_id` (D-04).
  - Apply the audience rule from D-18.
  - **No channel in `_meta`, or a requester mismatch → refuse the call.**
- Never add a `channel` parameter for access decisions. The model fills it in, and it can be faked (nano fell for it; gpt-5.5 resisted, but that's no guarantee).
- Approval policy: read tools → `auto_run_everywhere` (the `_meta` check is the guard); write tools → `ask` (D-06).

## Sessions
- Run servers in **stateless HTTP mode** (`stateless_http=True` on `http_app`). With in-memory sessions, a server restart makes each user's next call fail with `session not found`: the plugin only reconnects on a closed connection, so the call fails and the next one reconnects.

## Our servers (WS-2), mounted in the app (`app.py`, port 8790)
| Server | Path | Tools |
|---|---|---|
| `foo-knowledge` | `/knowledge/mcp` | `search_knowledge`, `find_conflicts`, `get_document`, `who_owns`, `route_request` (all `auto_run_everywhere`) |
| `foo-redmine` | `/redmine/mcp` | `create_ticket` (`ask`) |
- Every tool goes through `foo_coworkers/mcp/guard.py` (`Guard.call(...)` context manager): context → coworker → denylisted channel → tool body → audit row. Results pass `Guard.visible()` (scope, denylist, audience rule).
- Register (idempotent, keeps ids, toggles off/on, prints each server's tools as the plugin sees them): `uv run python scripts/register_mcp.py`.
- **Security layer (WS-7, D-59 to D-62):** the `Guard` takes `security=services.security_checks()` (`SecurityChecks`: limiter, screen, links; tests use `security.fakes.passing_checks()`). `Guard.call` counts rate limits; `visible`/`visible_claims` screen results (injection / sensitive data → title and text replaced by a note, citation kept) and add their urls to `call.links`, recorded for the citation check on an `ok` call. A tool that makes a link itself sets `call.links` (create_ticket does). The app **refuses to start** while a file in `settings.security.secret_files` is group/world readable (`chmod 600`). The classifier needs `OPENAI_API_KEY`; if it fails, the tool call errors.
- Citation listener: runs in the app's lifespan (one websocket per coworker bot, as the bot; tokens revoked when the app stops with Ctrl-C/SIGTERM; revoke leftovers via `GET /users/<bot>/tokens`, description "citation check"). It only sees posts in channels the bot is a member of: `provision` adds each bot to the channels its template allows by name (D-66); `block` coworkers are only checked in DMs and channels they belong to. Links in an agent's `customInstructions` (read from `GET /agents` at start) count as given (D-67). Scan the index: `uv run python -m foo_coworkers.security scan` (~200 classifier calls the first time, cached after).
- The plugin persists a streamed reply **once**, at the end (one `posted` for the empty post, then the final text); every LLM reply carries `props.llm_requester_user_id`, our scheduler's posts don't.
- To stop a test copy of the app, kill the PID from `lsof -tiTCP:<port> -sTCP:LISTEN`.
- Wiring: `Services.open(settings)` in the app's lifespan; per call, `mcp/deps.py` builds the guard and tools over one session. Tests build `KnowledgeTools`/`RedmineTools` directly from `foo_coworkers/mcp/fakes.py`.
- Audit rows: `docker exec takehome-foo-db-1 psql -U foo -d foo -c "select * from audit.tool_calls order by id desc limit 10"`.
- An `ask` tool in a channel: after Accept, the result waits for **Share / Keep private** before the bot replies, so a script that only accepts sees no reply.

## Register and test loop
1. Run the server (`uv run path/to/server.py`).
2. Add or update it in the plugin config (`scripts/register_mcp.py` for ours; otherwise `plugin_api.py`, keeping existing `id`s; new entries use `id: ""`), with `tool_configs` for each tool's policy.
3. `plugin_api.py GET /admin/mcp/tools` → check the server's `error` is null and the tools are listed (no LLM cost).
4. Grant the tools to an agent (`enabledMCPTools: [{server_origin: <baseURL>, tool_name}]`).
5. Post as a test user (DM or `@agent` in a test channel), poll the thread, read your server's log. Run your own copy on a free port in 8792–8799, never the lead's 8790–8791.
6. After changing a server's tools: `POST /admin/mcp/tools/cache/clear` (empty body) **and** turn the server off and on again in the config (`enabled` false → true). Users' open sessions keep the old tool list until then.

