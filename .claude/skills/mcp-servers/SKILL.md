---
name: mcp-servers
description: How to write, run, register and test our fastmcp servers (foo-knowledge, foo-redmine) mounted in the FastAPI app behind the Mattermost Agents plugin. Covers fastmcp patterns and dependency injection, how the requesting user and channel arrive and how to trust them, the guard every tool goes through, approval policies, and the change-and-check loop. Use when building or debugging any MCP tool.
---

# Our MCP servers

Why MCP: D-16. Identity: D-17. Audience rule: D-18. Channel in `_meta`: D-27. What the plugin sends: `mattermost-agents`.

| Server | Mounted at | Tools |
|---|---|---|
| `foo-knowledge` | `http://app:8790/knowledge/mcp` | `search_knowledge`, `find_conflicts`, `get_document`, `who_owns`, `route_request` (`auto_run_everywhere`) |
| `foo-redmine` | `http://app:8790/redmine/mcp` | `create_ticket` (`ask`) |

Read tools auto-run (the `_meta` check is the guard); write tools ask (D-06).

## fastmcp (4.x on `mcp` 2.x)
- `server = FastMCP("name", instructions=...)`, async tools with `@server.tool(description=...)`. Instructions and descriptions are Langfuse prompts `mcp/<server>/instructions` and `mcp/<server>/<tool>`: a new tool needs a seed in `llm_prompts/mcp.py` (`tests/mcp/test_prompts.py` checks them).
- Raise `fastmcp.exceptions.ToolError` (our `RefusedError` subclasses it) to return `isError`.
- In a tool: `ctx: Context`, `headers = CurrentHeaders()` (lower-cased), `_meta` = `ctx.request_context.meta` (`mcp/deps.py` `tool_meta`).
- `Depends` from `fastmcp.dependencies`: injected parameters stay out of the schema; nested `Depends` share one instance per call. A plain async generator is **not** a dependency with cleanup: return an async context manager. Ours (`mcp/deps.py`): `services`, `session`, `knowledge`, `guard`, plus `knowledge_tools` / `redmine_tools`.
- Mounting: `server.http_app(path="/mcp", stateless_http=True, allowed_hosts=[app])`, mounted at `/knowledge` and `/redmine`; the app's lifespan enters each mounted lifespan, and its state reaches tools as `request.state`. Stateless mode matters: with sessions in memory, an app restart breaks each user's next call.

## Trust rules
- Require the shared-secret header `X-Foo-Mcp-Key`; `X-Mattermost-UserID` alone is unsigned. Never publish the app's port.
- Require `_meta` `requesting_user_id == X-Mattermost-UserID`; take the coworker from `bot_user_id` (D-04). `team_id` may be missing only for `D`/`G` channels.
- **No channel in `_meta`, or a mismatch → refuse.** Never add a `channel` parameter for access decisions: the model fills it and can be talked into lying.
- Map user id → username through Mattermost (cached), then act as that user in the source (Gitea `Sudo`, Redmine `X-Redmine-Switch-User`).
- Discovery (`tools/list`) arrives as the admin; don't filter the tool list by user (the plugin caches it).

## The guard (`mcp/guard.py`)
- Every tool runs inside `Guard.call(...)`: trusted context → coworker → rate limits → denylisted channel → tool body → audit row (`audit.tool_calls`).
- Results pass `Guard.visible()` / `visible_claims()`: coworker scope, denylist, audience rule, then the security screen (injection or sensitive data → title and text replaced by a note, citation kept). Their URLs go into `call.links`, recorded for the citation check; a tool that makes a link itself (create_ticket) adds it.
- The screen's classifier needs `OPENAI_API_KEY`; if it fails, the tool call errors. Pre-scan the index: `uv run python -m foo_coworkers.security scan`.
- **Citation listener** (app lifespan): one websocket per coworker bot; flags a reply whose links weren't returned to it (links in the agent's instructions or the thread's scheduled report count as given). It sees only channels the bot is in, so `provision` adds bots to their named channels. Bot tokens are revoked on SIGTERM; leftovers have description "citation check" (`GET /users/<bot>/tokens`).

## Testing
- Unit tests build `KnowledgeTools`/`RedmineTools` from `mcp/fakes.py` and `security.fakes.passing_checks()`; `fastmcp.Client(StreamableHttpTransport(url, headers=...))` with `call_tool(name, args, meta={...})` sends `_meta`; `await server.list_tools()` needs no HTTP.
- Live loop after changing a tool: rebuild and `up` (see `dev-workflow`; `register` re-runs `setup mcp`, which keeps ids, toggles each server off/on and prints its tools as the plugin sees them). Then check `plugin_api.py GET /admin/mcp/tools` (no LLM cost), then DM the coworker as a test user and read `logs app`.
- Audit: `docker exec takehome-postgres-1 psql -U foo -d foo -c "select * from audit.tool_calls order by id desc limit 10"`.
