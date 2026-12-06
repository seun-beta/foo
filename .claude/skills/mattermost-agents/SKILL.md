---
name: mattermost-agents
description: How to inspect, configure and build on the Mattermost Agents plugin (id mattermost-ai, our patched build 2.9.0+foo.4) in the Foo Corp Mattermost. Covers its REST endpoints, config shape, what remote MCP servers receive, tool approval, the slash command and dialog, telemetry, and known gaps. Use when creating or templating agents, registering MCP servers, configuring the LLM service, or debugging agent behaviour.
---

# Mattermost Agents plugin

Plugin id `mattermost-ai`, **our patched build `2.9.0+foo.4`** (`plugin-patch/`: channel and trace context to MCP servers in `_meta`, the front door's `HandOff` tool, input and output on trace spans, thread follow-ups without an @mention) on Mattermost 12.1.0 with an auto-applied **Entry** licence (behaves as Enterprise). Why we build on it: `DESIGN.md` §4. Go source: `git clone --depth 1 --branch v2.9.0 https://github.com/mattermost/mattermost-plugin-agents` (into a scratch dir); reading it answers most questions faster than the docs.

## What's configured
- LLM service `OpenAI` (type `openai`, default model `settings.coworkers.model`, Responses API), key `OPENAI_API_KEY` from `.env`.
- `allowUnsafeLinks: true` ("Render AI-generated links"; off, the webapp shows reply links as plain text; set by `setup coworkers`). The web client reads it from `GET /ai_bots` at page load: refresh after changing it.
- `mcp.enabled`, `enableChannelMentionToolCalling: true`, `telemetryOutput: "otlp"`, `openTelemetryEndpoint: "host.docker.internal:4317"` (the OTel collector in `docker-compose.langfuse.yml`).
- MCP servers `foo-knowledge`, `foo-redmine`, `foo-gitea`, `foo-bookstack` (`http://app:8790/<name>/mcp`) with the `X-Foo-Mcp-Key` header, registered by `setup mcp`.
- Every allow-listed coworker also serves our `#coworker-demo` (`provision`, for the evals and demo); `#coworker-demo-closed` only the front door. Six coworkers from `templates/*.yaml`: `assistant` (everywhere but restricted channels), `devops` (`team-eng-*`, `incidents`, `deploys`), `pr-helper` (`team-eng-*`), `incident-coordinator`, `support-escalation`, `it-helpdesk` (`help-it`); `service-desk` and `team-assistant` are `base_only` (no agent). Bot ids: `GET /agents` or foo-db `coworkers.coworkers`. `provision` never deletes an agent: remove a retired one with `DELETE /agents/<id>`.

**This config lives in Mattermost's database, not `config.json`**, so a re-seed wipes it. `setup plugin` writes the LLM service, MCP, channel-mention tool calling and telemetry (read-modify-write of `/admin/config`, the service keeps its id); `setup coworkers` sets `defaultBotName` and `allowUnsafeLinks`; `setup mcp` registers our servers. All run on every `up`. Field names: `ServiceConfig` in `llm/configuration.go`. The plugin build survives in a volume; after `down -v`, `scripts/bootstrap.sh` reinstalls it.

## API (verified)
Helper `.claude/skills/mattermost-agents/scripts/plugin_api.py`: `pcall(method, path, body, user)`; CLI `plugin_api.py GET /admin/config` prints the status on line 1, then JSON (`| sed 1d` before parsing). It sends the `X-Requested-With: XMLHttpRequest` header plugin routes need.

| Route | Notes |
|---|---|
| `GET/PUT /admin/config` | Full replace. GET returns secrets unredacted (never print it whole). New services/servers take `id: ""` (a dashed UUID is a 400); keep existing ids on every PUT. Errors are a bare 400: read `handleSaveConfig` in `api/api_config.go`. Read, modify and write straight away; never PUT a config read earlier. |
| `GET /admin/mcp/tools` | Connects to every server as the admin, lists tools and a per-server `error`. Free connectivity test. |
| `POST /admin/mcp/tools/cache/clear` | Empty body only. Users' open sessions keep the old tool list: also toggle the server's `enabled` off and on. |
| `POST /agents/models/fetch` `{"serviceID"}` | Lists models; validates the key. |
| `POST /agents`, `GET/PUT/DELETE /agents/:id` | `{username, displayName, serviceID, model, customInstructions, channelAccessLevel, userAccessLevel, enabledMCPTools:[{server_origin: <baseURL>, tool_name}], ...}`. Creates the bot itself. PUT is a full replace (username fixed). |
| `GET /conversations/:id` (as requester) | Turns with `tool_use` (`status` pending/success/rejected, `shared`) and `tool_result` blocks (what the model was given). Id from the bot post's `props.conversation_id`. |
| `POST /post/:botpost/tool_call` `{"accepted_tool_ids"}` | Accept listed, reject the rest. Requester only. |
| `POST /post/:botpost/tool_result` `{"accepted_tool_ids"}` | Channels only: share listed results, keep the rest private. |

Trigger a turn from a script: post as the user (`foo_api.py mm POST /posts ... --as lee.kowalski`) in a DM with the bot (`POST /channels/direct`) or `@agent` in a channel, then poll `GET /posts/<id>/thread`. Every LLM reply has `props.llm_requester_user_id`; the plugin persists a streamed reply once, at the end.

## Agents
- `channelAccessLevel` (0 all, 1 allow selected, 2 block selected, 3 none) applies to channel mentions and to Accept/Reject (checked against the default bot); see the DM note below.
- Agent bots have **no team**: `POST /teams/{team_id}/members` before adding one to a channel.
- `activate_ai` can't make an agent trigger itself or another agent (`handleMessages` drops every agent-bot post first). Our patch's **`HandOff`** tool does it inside the plugin: offered only to the default bot; runs the target with `handleMentions` on an in-memory copy of the requester's post, same thread; refuses in DMs/groups and where `CheckUsageRestrictions` fails for the target. Follow-ups (`conversations/thread_follow_up.go`): a channel-thread reply with no mention continues with the agent whose post is just before it, if that post answered the same person (`llm_requester_user_id`) and `CheckUsageRestrictions` passes; otherwise the upstream "you must @mention" ephemeral. We have no scheduled coworkers.
- In the code, `handleDMs` checks only the user access level, not `channelAccessLevel`, so an allow-listed agent may accept DMs. Not verified live; the webapp may still hide it.
- The plugin's built-in system prompt (in the server binary, not editable in config) tells every bot to "always refer users to the documentation at docs.mattermost.com" when asked about its capabilities, so "what can you do?" replies link it. Find prompt text with `strings server/dist/plugin-linux-amd64 | grep ...` on the built tarball.
- Admin `POST /users/{bot_id}/tokens` mints a working bot token even with user access tokens disabled (the citation listener uses this).
- Triggers: DMs and the Agents pane; channel @mentions (tools only with `enableChannelMentionToolCalling`). **No scheduled or content triggers.**

## What a remote MCP server receives
- One MCP session per (user, server). Every request carries `X-Mattermost-UserID` (unsigned) and `User-Agent: Mattermost-Bot/1.1`. Admin static `headers` **override** the user id header, so never configure that name there.
- Our patch adds `_meta` keys `com.mattermost/channel_id`, `channel_type`, `team_id` (`""` in DMs/group DMs), `bot_user_id`, `requesting_user_id`, and `traceparent` when telemetry is on. Stock 2.9.0 sends none of these.
- The model also sees the channel name in its prompt, but a user can make it lie: never trust a model-filled channel.
- Tools appear to the model as `<server_name>__<tool>`. Per-user OAuth only starts if the server answers 401 with OAuth metadata.
- Mattermost blocks outbound calls to private IPs: every MCP host must be in `ServiceSettings.AllowedUntrustedInternalConnections` (set to `app`).

## Tool approval (per tool, server-wide)
- `auto_run_everywhere`: no prompt anywhere. `auto_run_in_dm`: automatic in DMs, `ask` in channels.
- **Accept/Reject is authorised against the plugin's default bot**, not the post's bot: `/post/:id/tool_call` runs `aiBotRequired`, which takes `?botUsername=` (the webapp sends none) or `defaultBotName`, else the *first* bot. With an allow-list bot first, every Accept outside its channels fails ("Failed to submit tool decisions", log `channel not allowed: usage restriction`). `setup coworkers` sets `defaultBotName` to `settings.coworkers.default_bot` (`assistant`, usable everywhere).
- Scripting Accept/Reject: a call takes one decision, so a second one (or a person already clicking in the UI) is a 400. In a thread with follow-ups, every bot post shares one `conversation_id`: post the decision to the **newest** bot post. In a channel, after Accept, poll `POST /post/:id/tool_result` until it stops answering 400 (the result isn't ready before).
- The model may send the same write twice in one turn (two identical calls in the same second): the write key refuses the second ("being made right now").
- `ask` in a DM: Accept/Reject, then the reply. `ask` in a channel: Accept/Reject → tool runs → **Share / Keep private** before the bot replies (Keep private regenerates the reply without the tool content). A script that only accepts sees no reply.

## Slash command and dialog (`/coworker`)
- Custom command in team `foo`, registered by `setup command` (host); Mattermost makes the token, kept as `FOO_FORM__COMMAND_TOKEN`. It POSTs form-encoded (`token, user_id, team_id, channel_id, trigger_id, ...`) to `http://app:8790/coworker/command`.
- Open a dialog with the admin token: `POST /actions/dialogs/open {trigger_id, url, dialog}` (trigger ids are short-lived). Submissions arrive as JSON **without the command token**, so we sign `state`. Answer `{}` to close or `{"errors": {...}}`.
- Script it as a user: `POST /commands/execute`, read `open_dialog` from that user's websocket, then `POST /actions/dialogs/submit`. `select` supports `multiselect: true`.
- Deleting an agent (`DELETE /agents/:id`) deactivates its bot user; the username stays taken.
- In a channel, a tool result (failed or not) waits for Share / Keep private before the bot replies: a script that only accepts sees no reply.
- `GET /users/username/<name>` is 400 (not 404) for an impossible name.
- Element `display_name` is at most 24 characters, or the whole dialog is refused (`Interactive dialog is invalid` in the Mattermost log; the user sees nothing). `texts.LABEL_MAX`, tested.

## Telemetry
`otlp` sends OTLP/gRPC, insecure, no headers; Langfuse needs OTLP/HTTP with Basic auth, hence the collector. Spans use `agents.*` attributes; upstream puts **no prompt or response text** on them. A turn is one trace rooted at `agent run`; our patch runs the title call inside the turn, and the collector drops REST, `abac` and `key.selection` spans.
- **Input and output:** our patch sets `agents.io.input` / `agents.io.output` (JSON) and the collector copies them to `langfuse.observation.input/output`. `agent run`: the user's message. `llm chat completion`: the message list (OpenAI chat shape) and the reply or tool calls. Inner `resolve tool`: arguments and result. `stream to post`: the posted reply. Not on `agent run`'s output: streaming runs in a goroutine and ends after `agent run` does. Outer `resolve tool` and `mcp call tool` stay empty (they'd repeat the inner one and our tool span).
- Langfuse v4 events-only has no trace record: `langfuse.trace.*` attributes do nothing; the trace list shows the root observation's input/output.
- `agent run`, `handle tool call` and `handle tool result` share one span id (upstream derives a root's id from the user turn so an Accept resumes in the same trace). Langfuse lists them as separate rows with one id; `agent run` keeps its input.
- Inspect a trace: Langfuse MCP `listObservations` with `traceId` and `fields: ["name","type","input","output"]`; a whole turn exceeds the tool's output limit, so summarise the saved file with a script.

## Installing a modified build
- `PluginSettings.EnableUploads` can't be set over REST: `mmctl --local config set ... true`, `mmctl --local plugin add x.tar.gz --force`, set it back (`plugin-patch/install.sh` does this).
- Mattermost ships Agents prepackaged; `2.9.0+foo.4` counts as equal and is kept. A higher prepackaged version in a future image would replace it.
- Bundle paths must be `./mattermost-ai/...` with no macOS xattrs (`COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata`). The build needs `server/manifest.go` (`build/manifest`, version from `plugin.json`).

## Known gaps (why we build things)
No knowledge beyond Mattermost posts; approval is per tool, not per coworker; no channel context to MCP servers in the stock build; no scheduled or content triggers; agent export drops service, model and access rules.

Docs: https://docs.mattermost.com/agents/docs/managing_agents · /access_control · /mcp_integrations · /tool_approval · /admin_guide
