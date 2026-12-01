# Agents plugin patch: tool-call context, the front door's hand-off, input and output on traces

**Why:** the Mattermost Agents plugin (v2.9.0) tells remote MCP servers *who* is asking (`X-Mattermost-UserID`) but not *where*. Without the channel, our servers can't enforce the rule that a channel reply must not reveal more than everyone in that channel can see (`docs/DECISIONS.md` D-18, D-27).

**What:** `prepareToolCallMetadata` (`mcp/user_clients.go`) now also sends, for remote servers, in the tool call's `_meta`:

| Key | Value |
|---|---|
| `com.mattermost/channel_id` | channel the conversation is in |
| `com.mattermost/channel_type` | `D` direct, `G` group, `P` private, `O` public |
| `com.mattermost/team_id` | team (`""` for DMs and groups) |
| `com.mattermost/bot_user_id` | the agent's bot user, i.e. which coworker is calling |
| `com.mattermost/requesting_user_id` | requester (must equal `X-Mattermost-UserID`) |

The plugin sets these from the conversation it is running, never from model output; all five are always sent. The embedded Mattermost server's `bot_user_id` is upstream's code, untouched.

**Trace context (D-73):** `CallToolWithMetadata` (`mcp/client.go`) also puts the W3C `traceparent` (and `tracestate`) of its "mcp call tool" span in `_meta`, the place the MCP spec and fastmcp read it from. Our servers' spans then join the plugin's trace, so Langfuse shows one trace per turn: the LLM call, the tool call and everything our guard did. `GenerateTitle` (`conversation/service.go`) also takes the turn's context instead of `context.Background()`, so the title call is a span in the same trace.

**Hand-off (D-90):** a built-in `HandOff(coworker, request)` tool (`conversations/hand_off.go`), offered only to the default bot (`defaultBotName`, our front door `@assistant`). It refuses an unknown coworker, itself, a DM or group message, a requester the target's user list doesn't allow and a channel the target doesn't serve (`CheckUsageRestrictionsForUser` / `ForChannel`); otherwise it runs the target's turn in the same thread with `handleMentions` on an in-memory copy of the requester's own post (as "loop in" does), in the background, with its own trace. `AutoExecute` like `CreateFile`: no Accept, the target's writes still ask. `bots.MMBots.DefaultBotName()` exposes the configured default. Tests: `TestHandOffRefusal` (table-driven).

**Input and output on spans (D-92):** upstream puts no content on its spans. `telemetry.SetIO` (`telemetry/io.go`) records JSON in `agents.io.input` / `agents.io.output`, and the collector copies them to Langfuse's keys:

| Span | input | output |
|---|---|---|
| `agent run` (`conversations/handle_messages.go`) | the user's message | — (the reply streams after this span ends) |
| `llm chat completion` (`bifrost/bifrost.go`, `bifrost/trace_io.go`) | the message list, OpenAI chat shape | the reply text and tool calls, collected from the stream as it passes through |
| `resolve tool` (`llm/tools.go`) | the arguments | the result, or the error |
| `stream to post` (`streaming/streaming.go`) | — | the reply as posted |

Tests: `TestChatMessages`, `TestReplyRecorder`, and `TestToolResolveSpan` now checks input and output.

**Thread follow-ups (D-94):** in a channel thread, a reply that mentions no agent continues with the agent whose post is just before it, when that post answered the same person (its `llm_requester_user_id`) and the person passes the agent's user and channel lists (`continueThread`, `conversations/thread_follow_up.go`, called from `handleMessages` before auto-reply and the "@mention them" reminder). It runs `handleMentions` on a copy of the post with the mention added, like loop-in. Anyone else still needs the @mention. Test: `TestFollowUpAgentID`.

Patch (`agents-v2.9.0-foo.patch`): about 480 lines added, about 155 of them tests. It's meant to go upstream as PRs (the context keys; the trace context and the title context; content on spans, opt-in; the hand-off).

**Build and install** (from the project root):

```sh
plugin-patch/build.sh     # clone v2.9.0, apply patch, test, build linux-amd64, repackage the official bundle (2.9.0+foo.4)
plugin-patch/install.sh   # mmctl local mode: uploads on → add → uploads off
```

**Gotchas:**
- Version `2.9.0+foo.4`: semver ignores `+build` when comparing, so Mattermost treats it as equal to the prepackaged 2.9.0 and keeps ours across restarts (verified). **A Mattermost upgrade that ships a newer Agents will replace it**, so rebuild the patch for the new version.
- `PluginSettings.EnableUploads` can't be changed through the REST API (403); `install.sh` uses `mmctl --local`.
- Package with `COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata` and the official `./mattermost-ai/` layout, or Mattermost says "Unable to find manifest for extracted plugin".
- Go: `GOTOOLCHAIN=auto` (Go ≥ 1.21) downloads the 1.26.x the plugin needs.
- A `docker compose down -v` wipes the installed plugin along with everything else. Re-run both scripts.
