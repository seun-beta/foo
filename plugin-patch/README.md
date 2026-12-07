# Agents plugin patch (v2.9.0 → 2.9.0+foo.4)

The Mattermost Agents plugin tells remote MCP servers *who* is asking, but not *where*. A channel name the model passes can be faked, so this patch makes the plugin itself send it, and adds three more things we need. `agents-v2.9.0-foo.patch` is about 480 added lines, about 155 of them tests. Each part is meant to go upstream as its own PR.

| Part | What it does | Where |**4 MCP servers, 15 tools.** Reads run automatically; writes need Accept.

**foo-knowledge** (6 reads, from the index)
- `search_knowledge`: search all four systems
- `find_conflicts`: sources that disagree, with dates
- `get_document`: one full document, live-checked
- `who_owns`: ownership evidence
- `route_request`: which team and channel to ask
- `find_coworker`: which coworker can help here

**foo-redmine** (2 writes)
- `create_ticket`
- `update_ticket`

**foo-gitea** (3 reads, 2 writes)
- `get_file`, `list_pull_requests`, `get_pull_request`
- `open_pull_request` (draft), `comment_on_pull_request`

**foo-bookstack** (2 writes)
- `update_page` (find and replace, must match exactly once)
- `create_page`

**One line to say:** "One knowledge server for reading across everything, and one thin write server per system. Every tool runs as the asker and goes through the same guard."
|---|---|---|
| Tool-call context | Puts `com.mattermost/channel_id`, `channel_type`, `team_id` (`""` in DMs), `bot_user_id` and `requesting_user_id` in every remote tool call's `_meta`, taken from the conversation, never from model output. Our servers refuse a call without them. | `mcp/user_clients.go` |
| Trace context | Puts the W3C `traceparent` in `_meta`, so our servers' spans join the plugin's trace (one Langfuse trace per question); the title call joins it too. | `mcp/client.go`, `conversation/service.go` |
| Hand-off | A `HandOff(coworker, request)` tool, offered only to the default bot (`@assistant`). It runs the target coworker in the same thread, as the requester, only where that coworker may be used. | `conversations/hand_off.go` |
| Input/output on spans | Adds the message list, reply, tool arguments and results to the plugin's spans (the collector maps them to Langfuse). | `telemetry/io.go`, `bifrost/`, `llm/tools.go`, `streaming/` |
| Thread follow-ups | A thread reply with no @mention, right after an agent answered that same person, continues with that agent. Anyone else still @mentions it. | `conversations/thread_follow_up.go` |

## Build and install (from the project root)

```sh
plugin-patch/build.sh     # clone v2.9.0, apply, go test, build linux-amd64, repackage the official bundle
plugin-patch/install.sh   # mmctl local mode: uploads on → add → uploads off
```

Needs git, Go ≥ 1.21 (`GOTOOLCHAIN=auto` fetches the 1.26.x the plugin needs) and the running Mattermost container. Output: `.local/plugin-build/mattermost-plugin-agents-v2.9.0+foo.4-linux-amd64.tar.gz`.

## Gotchas
- Semver ignores `+foo.4`, so Mattermost treats it as equal to the prepackaged 2.9.0 and keeps ours. A Mattermost upgrade that ships a newer Agents replaces it: rebuild the patch for that version.
- `PluginSettings.EnableUploads` can't be changed over REST (403), so `install.sh` uses `mmctl --local`.
- The bundle must use the official `./mattermost-ai/` layout with no macOS xattrs (`COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata`).
- `docker compose down -v` removes the installed plugin. Run both scripts again.
