---
name: mattermost-agents
description: How to inspect, configure and build on the Mattermost Agents plugin (id mattermost-ai, v2.9.0) installed in the Foo Corp Mattermost. Covers its REST endpoints, config shape, embedded MCP server, remote MCP servers, tool approval, licensing and known gaps. Use when working on D-19 (building coworkers on the plugin), registering our MCP servers with it, creating or templating agents, configuring an LLM service, or debugging agent behaviour.
---

# Mattermost Agents plugin

Plugin id `mattermost-ai`, **v2.9.0, running our patched build `2.9.0+foo.1`** (sends the channel to MCP servers in `_meta`, D-27, `plugin-patch/`) on Mattermost **12.1.0** with an auto-applied **Entry** licence ("behaves as Enterprise": unlimited agents, remote MCP servers, tool approval policies, semantic search). Why we're building on it: `docs/DECISIONS.md` D-19 and D-21. Plugin source (Go) is public: `git clone --depth 1 --branch v2.9.0 https://github.com/mattermost/mattermost-plugin-agents` (clone into the scratchpad); reading it answered most questions faster than the docs.

## Current state (end of session 2, 2026-11-28)
- LLM service `OpenAI` (type `openai`, id `ehzxathfgtysijwddywmqbj5uo`, default model `gpt-5.4-nano`, Responses API on). Key came from the gitignored `.env` (`OPENAI_API_KEY`; every secret lives there, D-70). Use cheap models for tests.
- **Plugin build `2.9.0+foo.1`** (patched, D-27). Rebuild/reinstall: `plugin-patch/build.sh && plugin-patch/install.sh`.
- The D-19/D-27 spike's leftovers (MCP entry `d19-stub`, agents `@d19-probe` and `@ws2-probe`, channel `d19-identity-test`) were removed in the round 4 hand-in cleanup (2026-11-29). `uv run python scripts/check_leftovers.py` lists anything left over (exit 1 if so).
- `enableChannelMentionToolCalling: true` (needed for channel tool tests).
- **WS-2 (2026-11-28):** MCP servers `foo-knowledge` (id `yrkrxgt5a7fn7fdtfffoi96uoo`, `http://host.docker.internal:8790/knowledge/mcp` (was `:8790/mcp` before D-64; `foo-redmine` is now `:8790/redmine/mcp`)) and `foo-redmine` (id `pt7uckboobfxmmgmjrpnd1t5he`, `:8791/mcp`), both with the `X-Foo-Mcp-Key` shared-secret header; registered by `scripts/register_mcp.py`. (The test agent `@ws2-probe` was removed in the round 4 cleanup.)
- Mattermost `ServiceSettings.AllowedUntrustedInternalConnections = "app"` (was `host.docker.internal` until round 4, empty before D-19). Our MCP servers are now `http://app:8790/knowledge/mcp` and `/redmine/mcp` (D-68). `EnableOAuthServiceProvider = true` (Mattermost can be the OAuth IdP for our MCP servers). `EnableBotAccountCreation` and `EnableUserAccessTokens` are false, and the plugin needs neither.

## API (verified)
Helper: `scripts/plugin_api.py` (`pcall(method, path, body, user)`; CLI `plugin_api.py GET /admin/config`). Plugin routes need `X-Requested-With: XMLHttpRequest` plus the bearer token (the helper does both). The CLI prints the HTTP status on its first line, then the JSON: `plugin_api.py GET /agents | sed 1d > agents.json` before parsing. To check a change to agents left them as they were, save `GET /agents` before and after and compare every field except `updateAt`.

| Route | Notes |
|---|---|
| `GET/PUT /admin/config` | Full replace. GET returns secrets unredacted (API keys, MCP `headers`), so a read-modify-write keeps them; never print it whole. Keys: `services, bots, mcp, enableChannelMentionToolCalling, openTelemetryEndpoint, telemetryOutput, ...`. **IDs:** leave `id: ""` on new services/servers and the plugin mints one; a dashed UUID is rejected (400, "legacy UUID"). Keep existing ids on every PUT (they key OAuth grants and ABAC). Errors come back as a bare 400 with no body; read `api/api_config.go` `handleSaveConfig` for the cause. |
| `GET /admin/mcp/tools` | Connects to every server **as the calling admin** and lists tools plus a per-server `error` string. Good connectivity test that costs no LLM tokens. Response: `{"servers": [{"name", "url", "tools": [...], "error", "enabled", "id", ...}]}`. |
| `POST /admin/mcp/tools/cache/clear` | **Empty body** (any JSON body → 400). Clears the shared tool cache, but users' open MCP sessions keep their old tool list: also turn the server off and on again (`enabled` false → true in the config). `GET /mcp/tools` as a user shows what that user sees. |
| `POST /agents/models/fetch` `{"serviceID"}` | Lists the provider's models; also validates the API key. |
| `POST /agents` | `{username, displayName, serviceID, model, customInstructions, channelAccessLevel, userAccessLevel, enabledMCPTools:[{server_origin: <server baseURL>, tool_name}], autoEnableNewMCPTools, mcpDynamicToolLoading, maxToolTurns, ...}` (`api/api_agents.go` `AgentRequestFields`). Creates the bot user itself, **even with `EnableBotAccountCreation=false`**. `GET/PUT/DELETE /agents/:id`. |
| `GET /conversations/:id` (as the requester) | The turns, including `tool_use` blocks with `id`, `status` (pending/success/rejected), `shared`, and `tool_result` blocks whose `content` is the tool's returned text (our JSON), so a script can check what the model was given (`evals/demo_live.py`). The bot post's `props.conversation_id` gives the id. |
| `POST /post/:botpost/tool_call` `{"accepted_tool_ids":[...]}` | Accept (listed) / reject (omitted) pending calls. Only the requester. |
| `POST /post/:botpost/tool_result` `{"accepted_tool_ids":[...]}` | Channel-only second step: listed results are **shared** with the channel, the rest **kept private**. |

Trigger a turn from a script: post as the user (`foo_api.py mm POST /posts ... --as lee.kowalski`) in a DM with the bot (`POST /channels/direct [user_id, bot_id]`) or `@agent-username` in a channel, then poll `GET /posts/<id>/thread` for the bot's post.

## What a remote MCP server receives (verified, D-19)
- **One MCP session per (user, server).** Every request carries `X-Mattermost-UserID: <requester id>` and `User-Agent: Mattermost-Bot/1.1`. Discovery from `admin/mcp/tools` uses the admin's id.
- Header layering (`mcp/client.go` `remoteConnectionHeaders`): `X-Mattermost-UserID` < admin `headers` < `serviceAccountHeaders`. **Admin static headers override the user id header.** It's unsigned, so pair it with a shared-secret static header and keep the server off the public network.
- **Stock 2.9.0: no channel, post, team or bot context.** `_meta` is only added for the embedded server (`bot_user_id`), see `prepareToolCallMetadata` in `mcp/user_clients.go`.
- **Our patched build** adds `_meta` keys `com.mattermost/channel_id`, `channel_type`, `team_id`, `bot_user_id`, `requesting_user_id` to every remote tool call, plus `traceparent` of its "mcp call tool" span when telemetry is on (D-73; the stock plugin sends no trace context at all, neither in `_meta` nor as an HTTP header) (verified: DM, channel, thread follow-up, approval flow, concurrent conversations, after restart). In Python FastMCP 1.x: `ctx.request_context.meta.model_dump()`.
- Either way, the model sees the channel name in its system prompt (not in DMs) and will pass it if a tool asks, but a user prompt can make it lie (`gpt-5.4-nano` passed `exec-private` from another channel; `gpt-5.5` resisted 4/4 attempts, so it's model-dependent and never a guarantee).
- Per-user OAuth only starts if the server answers 401 with OAuth metadata; otherwise just the header.
- Tools are exposed to the model as `<server-name>__<tool>` (e.g. `foo_knowledge__search`).

## Installing a modified plugin (verified)
- `PluginSettings.EnableUploads` **can't be changed through the REST API** (`PUT /config/patch` → 403). Use local mode: `docker exec takehome-mattermost-1 mmctl --local config set PluginSettings.EnableUploads true`, then `mmctl --local plugin add /tmp/x.tar.gz --force`, then set it back to false (`plugin-patch/install.sh`).
- Mattermost 12.1 ships Agents **prepackaged** (`/mattermost/prepackaged_plugins/mattermost-plugin-agents-v2.9.0-linux-amd64.tar.gz` + `.sig`; `AutomaticPrepackagedPlugins=true`). A build versioned `2.9.0+foo.1` counts as equal and is kept across restarts (verified). A higher prepackaged version in a future image will replace it.
- The bundle has to look like the official one: `./mattermost-ai/...` paths and no macOS xattrs (`COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata`), or you get "Unable to find manifest for extracted plugin".
- The build needs `server/manifest.go`: `cd build/manifest && go build -o ../bin/manifest . && cd ../.. && ./build/bin/manifest apply`. It takes the version from `plugin.json`, or from git tags (`0.0.0+` in a shallow clone), so copy the release `plugin.json` in first.
- Config, agents and conversations live in the DB and survive a plugin swap.

## Tool approval in practice (verified)
- `auto_run_everywhere`: runs and shares results with no prompt, DM or channel.
- `auto_run_in_dm`: automatic in DMs; in channels behaves like `ask`.
- `ask` in a DM: Accept/Reject, then results are used.
- `ask` in a channel: Accept/Reject → tool runs → results stay `shared:false` and the channel post stays empty → **Share / Keep private**. With Keep private, the channel reply is regenerated **without** the tool content (verified: the channel only saw a generic line).

## From the docs (2.x; check against behaviour)
- **Agents:** any user can create one by default (`manage_own_agent` on the System User role). Per agent: name, username, avatar, LLM service and model, custom instructions (up to 100k characters), max tool turns, vision, tools on/off. **Access:** channels (allow all / allow selected / block selected / block all) and users (allow or block users and teams). Agent admins. **MCPs:** auto-enable all tools, or pick specific ones. Export/import as JSON, which **omits service, model, access rules and credentials**.
- **Triggers:** DMs and the Agents pane (tools on); channel @mentions (**no tools** unless `enableChannelMentionToolCalling`); a bot or plugin post with the `activate_ai` property starts a turn; webhook posts never trigger agents. **No cron or scheduled runs.**
- **Tool approval:** set per tool **across the whole server**: *Ask every time* / *Auto run (DM)* / *Auto run (Everywhere)*. Accept/Reject buttons. Only the person who started a call can approve. In channels, "Auto run (DM)" tools still ask.
- **Remote MCP servers:** added in System Console → Plugins → Agents → MCP, or via the config API. Streamable HTTP with SSE fallback; **no stdio**. Mattermost's outbound guard blocks private/reserved IPs, so every internal MCP host must be in `ServiceSettings.AllowedUntrustedInternalConnections` (error: "address forbidden, you may need to set AllowedUntrustedInternalConnections"). Auth: `X-Mattermost-UserID` header always; per-user OAuth **only if the server demands it**; static headers sent for everyone, or service-account headers (admin-only toggle per agent). Each tool can be enabled or disabled and given an approval policy.
- **Embedded MCP server for outside clients:** `/plugins/mattermost-ai/mcp-server/mcp`, off by default. OAuth with dynamic client registration, or a personal access token as a bearer token.
- **Semantic search:** posts only, from channels the user belongs to. Needs pgvector and an OpenAI-compatible embedding provider. Experimental.
- **LLM Bridge:** for other Go plugins only (requires the `Mattermost-Plugin-ID` header). Not usable from Python.

## Coworker agents, scheduled posts and tracing (WS-3, verified 2026-11-28)
- Our four coworkers come from `templates/*.yaml` via `python -m foo_coworkers.coworkers provision` (D-42); each agent's `customInstructions` is `prompts/coworkers/<name>.md` (the template's `instructions_file`, stripped of surrounding whitespace, D-54). Bots: `policy-helper` `ss544q4d3pb4bqjqyxbo5jcfgw`, `who-owns` `ze7ytyff73ga7cx44f3wot483c`, `it-helpdesk` `oour9bu4ofn8uqz8t8dzet8yky` (channel `help-it` only), `runbook-flagger` `fxhorh3hztyguj7ncaezi56ibo` (channel `ws3-scheduler-test` only). Registry: foo-db `coworkers.coworkers`.
- `channelAccessLevel` (0 all, 1 allow selected, 2 block selected, 3 none) is checked for **DMs too**: an "allow selected" agent can't be DMed unless the DM channel id is listed.
- `PUT /agents/:id` is a full replace of the agent document (username can't change). The create/update response includes `botUserID`.
- **`activate_ai` can't make an agent trigger itself or another agent:** `handleMessages` drops every post by any agent bot (`IsAnyBot`) before it looks at `activate_ai`. Only a non-agent bot (or a `from_bot` integration post) can trigger, and that bot becomes the requester. Verified live: a `runbook-flagger` post with `activate_ai` mentioning `@d19-probe` got no reply. Our scheduler posts itself (D-40).
- **Bot tokens work with `EnableUserAccessTokens=false`:** admin `POST /users/{bot_id}/tokens` (and `mmctl --local token generate`) mint a working token for an agent bot. We mint one per scheduled post and revoke it (D-43).
- **Agent bots have no team.** Before adding one to a channel: `POST /teams/{team_id}/members {"team_id","user_id"}` (otherwise 404 `app.team.get_member.missing.app_error`).
- **OpenTelemetry:** `telemetryOutput` `off|logs|otlp`; `otlp` sends OTLP/**gRPC**, insecure, no headers, to `openTelemetryEndpoint` (host:port). Langfuse needs OTLP/HTTP with Basic auth, so it goes through the collector in `docker-compose.langfuse.yml`: set `telemetryOutput: "otlp"`, `openTelemetryEndpoint: "host.docker.internal:4317"` (set 2026-11-28). Spans use `agents.*` attributes (model, tokens, tool, MCP server, user, channel, post), **no prompt or response text**. A turn is one trace rooted at `agent run` (its trace id derives from the turn id); stock, the title call (`GenerateTitle`, run with `context.Background()`) and the webapp's REST calls are separate traces, and `message has been posted` with its `abac` checks another. Our patch runs the title in the turn's context; the collector drops REST, `abac` and `key.selection` spans (D-73).

## Slash command and interactive dialog (D-71, verified 2026-11-29)
- `/coworker`: custom command in team `foo` (`scripts/register_command.py`; `GET /commands?team_id=&custom_only=true`, `POST`/`PUT /commands/{id}`). Mattermost makes the token at creation; the script keeps it in `.env` (`FOO_FORM__COMMAND_TOKEN`). The command `POST`s form-encoded (`token, user_id, team_id, channel_id, trigger_id, ...`) to `http://app:8790/coworker/command` (needs `app` in `AllowedUntrustedInternalConnections`). `EnableCommands` was already on.
- Open a dialog with the admin token: `POST /actions/dialogs/open {trigger_id, url, dialog}` (the trigger id is short-lived). The webapp gets it as websocket event `open_dialog` (`data.dialog` is a JSON string with `url` and `dialog`).
- Submissions arrive as JSON `{type: "dialog_submission", callback_id, state, user_id, channel_id, team_id, submission, cancelled}`, **without the command token**: sign `state` yourself. Answer `{}` to close, `{"errors": {field: message}}` for field errors; a 500 shows "Action integration error" (the API caller gets a 502).
- `select` elements take `multiselect: true` in 12.1 (the server keeps the field; the webapp code turns it into a multi-select and sends a list). Not looked at in a browser.
- Script the whole flow as a user: `POST /commands/execute {channel_id, command: "/coworker"}`, read `open_dialog` from that user's websocket, then `POST /actions/dialogs/submit {url, callback_id, state, user_id, channel_id, team_id, submission}` (what the webapp sends). `/tmp`-style scripts for this live outside the repo; see D-71 for what was checked.
- `GET /users/username/<name>` is **400** (not 404) for a name Mattermost would never allow (`X`).

## Known gaps (why we still build things)
No knowledge beyond Mattermost posts; approval isn't per coworker; **no channel context to remote MCP servers in the stock build** (our patch adds it, D-27); channel tool-calling is off by default; no scheduled or content triggers; templates lose access and model on export.

## Docs
https://docs.mattermost.com/agents/docs/managing_agents · /access_control · /mcp_integrations · /mcp_tools · /mcp_server · /admin_guide · /llm_bridge · /user_guide · /tool_approval · /channel_settings · /embedding_search
