---
name: mcp-servers
description: How to write, run, register and test our fastmcp servers (foo-knowledge, foo-redmine, foo-gitea, foo-bookstack) mounted in the FastAPI app behind the Mattermost Agents plugin. Covers fastmcp patterns and dependency injection, how the requesting user and channel arrive and how to trust them, the guard every tool goes through, approval policies, and the change-and-check loop. Use when building or debugging any MCP tool.
---

# Our MCP servers

Why it's built this way: `DESIGN.md` §4. In a channel the requester decides what is shared (the plugin's Share / Keep private). What the plugin sends: `mattermost-agents`.

| Server | Mounted at | Tools |
|---|---|---|
| `foo-knowledge` | `http://app:8790/knowledge/mcp` | `search_knowledge`, `find_conflicts`, `get_document`, `who_owns`, `route_request`, `find_coworker` (`auto_run_everywhere`) |
| `foo-redmine` | `http://app:8790/redmine/mcp` | `create_ticket`, `update_ticket` (`ask`) |
| `foo-gitea` | `http://app:8790/gitea/mcp` | `get_file`, `list_pull_requests`, `get_pull_request` (read); `open_pull_request`, `comment_on_pull_request` (`ask`) |
| `foo-bookstack` | `http://app:8790/bookstack/mcp` | `update_page`, `create_page` (`ask`) |

Read tools auto-run (the `_meta` check is the guard); write tools ask. The policies live in `SERVERS` in `setup/mcp.py`; `tests/mcp/test_prompts.py` checks each server serves exactly its registered tools.

## Write tools
- Every write: `check_target(call, denylist, source, container)` (scope, naming what it may use, then denylist), then `write_once(call, keys, system, write)` from `mcp/writes.py`: claims the write key, runs `write()`, returns `Written(text, url, doc_id, detail)`; a repeat returns "Already done: …", a `SourceRefusedError` releases the key and becomes "Refused by <system>: …". Result texts in `messages.py` carry a markdown link.
- Acting as the asker: Redmine `X-Redmine-Switch-User` (412 = unknown login); Gitea `Sudo` (check the account first: `GET /users/<login>`; non-engineers have none); BookStack can't, so `BookStack.can(username, action, levels)` checks `update`/`create` with the rule the connector mirrors for `view`, and the admin token writes.
- Gitea: branch `coworker/<coworker>/<key8>`, one `POST /repos/{repo}/contents` (ChangeFiles; an update needs the file's `sha`), then `POST /pulls` titled `WIP: …` (Gitea's draft). Links from `gitea_url`, not `html_url`. Gitea reads go through `Guard.visible` as `SearchHit`s with visibility `gitea:repo:<repo>`, so scope, denylist and screening apply.
- BookStack `update_page` edits `markdown` if the page has it, else `html`, by a find → replace that must match once.

## fastmcp (4.x on `mcp` 2.x)
- `server = FastMCP("name", instructions=...)`, async tools with `@server.tool(description=...)`. Instructions and descriptions are Langfuse prompts `mcp/<server>/instructions` and `mcp/<server>/<tool>`: a new tool needs a seed in `llm_prompts/mcp.py` (`tests/mcp/test_prompts.py` checks them).
- Raise `fastmcp.exceptions.ToolError` (our `RefusedError` subclasses it) to return `isError`.
- In a tool: `ctx: Context`, `headers = CurrentHeaders()` (lower-cased), `_meta` = `ctx.request_context.meta` (`mcp/deps.py` `tool_meta`).
- `Depends` from `fastmcp.dependencies`: injected parameters stay out of the schema; nested `Depends` share one instance per call. A plain async generator is **not** a dependency with cleanup: return an async context manager. Ours (`mcp/deps.py`): `services`, `session`, `knowledge`, `guard`, plus `knowledge_tools` / `redmine_tools`.
- Mounting: `server.http_app(path="/mcp", stateless_http=True, json_response=True, allowed_hosts=[app])` (`MCP_SERVERS` in `app.py`; plain JSON so Swagger, which sends one `Accept` type, can call them), mounted at `/knowledge`, `/redmine`, `/gitea` and `/bookstack`; the app's lifespan enters each mounted lifespan, and its state reaches tools as `request.state`. Stateless mode matters: with sessions in memory, an app restart breaks each user's next call.

## Trust rules
- Require the shared-secret header `X-Foo-Mcp-Key`; `X-Mattermost-UserID` alone is unsigned. The app's port is published (demo), so these checks are the only gate.
- Require `_meta` `requesting_user_id == X-Mattermost-UserID`; take the coworker from `bot_user_id`. `team_id` may be missing only for `D`/`G` channels.
- **No channel in `_meta`, or a mismatch → refuse.** Never add a `channel` parameter for access decisions: the model fills it and can be talked into lying.
- Map user id → username through Mattermost (cached), then act as that user in the source (Gitea `Sudo`, Redmine `X-Redmine-Switch-User`).
- Discovery (`tools/list`) arrives as the admin; don't filter the tool list by user (the plugin caches it).

## The guard (`mcp/guard.py`)
- Every tool runs inside `Guard.call(...)`: trusted context → coworker → rate limits → denylisted channel → tool body → audit row (`audit.tool_calls`).
- Results pass `Guard.visible()` / `visible_claims()`: coworker scope, denylist (the index already applied the requester's rights), then the security screen (injection or sensitive data → title and text replaced by a note, citation kept).
- The screen's classifier needs `OPENAI_API_KEY`; if it fails, the tool call errors. Pre-scan the index: `uv run python -m foo_coworkers.security scan`.
- **Citation listener** (app lifespan): one websocket per coworker bot; flags a link in a reply unless it's on one of our four systems' `*_url` hosts or `security.citation_trusted_hosts` (docs.mattermost.com: the plugin's own system prompt cites it), or is given (in the agent's instructions or in a non-LLM post in the thread). Nothing is recorded per tool call. It sees only channels the bot is in, so `provision` adds bots to their named channels. Bot tokens are revoked on SIGTERM; leftovers have description "citation check" (`GET /users/<bot>/tokens`).

## Testing
- Unit tests build `KnowledgeTools`/`RedmineTools` from `mcp/fakes.py` and `security.fakes.passing_checks()`; `fastmcp.Client(StreamableHttpTransport(url, headers=...))` with `call_tool(name, args, meta={...})` sends `_meta`; `await server.list_tools()` needs no HTTP.
- Live loop after changing a tool: rebuild and `up` (see `dev-workflow`; `register` re-runs `setup mcp`, which keeps ids, toggles each server off/on and prints its tools as the plugin sees them). Then check `plugin_api.py GET /admin/mcp/tools` (no LLM cost), then DM the coworker as a test user and read `logs app`.
- Audit: `docker exec takehome-postgres-1 psql -U foo -d foo -c "select * from audit.tool_calls order by id desc limit 10"`.
