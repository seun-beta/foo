# Progress
_Last updated: 2026-11-28 · session 2_

## Current state
The design is mostly done. **D-19 check done:** the Agents plugin passes on per-user identity but doesn't send the channel. **D-27 fixes that in code:** a small Agents plugin patch (`plugin-patch/`, installed as `2.9.0+foo.1`) sends channel, team, bot and requester in tool-call `_meta`. Our servers refuse calls without it. D-02 (own bot service) is superseded. **Scope agreed (D-28):** four coworker templates; Langfuse self-hosted (D-23); our own pgvector container (D-29). **No product code yet**: only `plugin-patch/` and the spike in `spikes/d19_identity/`.
- **Plugin state:** patched build `2.9.0+foo.1`; OpenAI service (`gpt-5.4-nano`); MCP server `d19-stub` (tools `whoami`, `whereami`); agent `@d19-probe` (granted `whereami`); channel tool-calling on; test channel `d19-identity-test`. Details are in the `mattermost-agents` skill.
- **Stack:** Mattermost 12.1.0 + Agents 2.9.0+foo.1 (patched), Gitea 1.27.3, Redmine 7.0.3, BookStack v26.09 (compose project `takehome`). `AllowedUntrustedInternalConnections=host.docker.internal`.
- **Git:** on `main`, files staged, **no commits yet**. `docker-compose.upgrade.yml` is still staged as deleted (`git rm --cached` it before the first commit). New and untracked: `plugin-patch/`, `spikes/`, `.claude/skills/mcp-servers/`, `.claude/skills/mattermost-agents/scripts/`.

## Done
- **D-27, plugin patch** ([plugin-patch/](../plugin-patch/README.md)): `prepareToolCallMetadata` sends remote servers `com.mattermost/{channel_id, channel_type, team_id, bot_user_id, requesting_user_id}` (67 lines added / 11 removed, with tests; `go test ./mcp/` passes). `build.sh` repackages the official bundle with our binary as `2.9.0+foo.1`; `install.sh` uses `mmctl --local`. Verified live: DM ✅, channel ✅, thread follow-up ✅, approval ✅, two conversations at once both right ✅, survives a Mattermost restart ✅, stateless stub restart ✅.
- **Removed** at the user's request ("no backward compatibility or extra failover"):
  - the DB-lookup spike, plus its `foo_mcp` schema and `foo_mcp_ro` role;
  - the Share / Keep private second layer (T-24 dropped);
  - the `echo_context` fake-channel test tool;
  - D-02 as a fallback (now superseded).
- **D-19 check** ([stub_mcp.py](../spikes/d19_identity/stub_mcp.py), plugin source v2.9.0, live tests as lee.kowalski):
  - Identity: `X-Mattermost-UserID` = the requester, one MCP session per user. It's unsigned and admin static headers override it, so we need a shared secret plus network isolation (D-17, T-25).
  - Channel: not sent by the stock plugin. The model's channel argument can be faked (nano fell for it; gpt-5.5 resisted 4/4), so it's never the guard.
  - The plugin creates agent bots without `EnableBotAccountCreation`. OpenAI works.
- Decisions D-17, D-18, D-19, D-27 and trade-offs T-01, T-25, T-26 updated. Skills: `mcp-servers` (new), `mattermost-agents` (verified API, install procedure, `scripts/plugin_api.py`), `foo-env`.
- Session 1: discovery, research, the stack upgrade (D-20), D-01 to D-26, and `TRADEOFFS.md` T-01 to T-23.

## Next (in order)
**Development starts.** Follow [docs/WORKSTREAMS.md](WORKSTREAMS.md): one lead agent plus three sub-agents in git worktrees.
1. **Step 0 (lead, sequential):** first commit; skeleton; `contracts.py`; settings; the `foo-db` pgvector service (D-29); migrations runner; the `dev-workflow` skill; commit.
2. **In parallel:**
   - **WS-1 Knowledge layer:** connectors, identity crawl, index, ownership graph.
   - **WS-2 MCP servers:** `foo-knowledge`, enforcement, reuse checks, registration.
   - **WS-3 Coworkers:** templates and provisioning, scheduler, Langfuse, evals.
3. **Lead:** merge WS-1 → WS-2 → WS-3, wire real implementations in place of fakes, run the end-to-end demo of the four coworkers (D-28), update the docs.
4. Later: event webhooks (D-08, D-09), governance and security hardening (D-25), the `DESIGN.md` write-up. Optional: the upstream PR from `plugin-patch/` (needs the user's GitHub account).
5. Still Proposed, to confirm when convenient: D-03 to D-06, D-09, D-14 to D-18, D-22, D-24, D-25.

## Open questions for the user
- Do reviewers need to run it without an OpenAI key?
- Cleanup at the end: delete the `claude-dev` BookStack token, the `@d19-probe` agent and the `d19-identity-test` channel, or reset with `down -v`?

## Gotchas found
- Plugin config `PUT`: new items need `id: ""` (a dashed UUID gives a bare 400); keep existing ids.
- Mattermost blocks internal hosts until they're in `AllowedUntrustedInternalConnections`; a `down -v` reset loses it, the plugin config and the patched plugin (re-run `plugin-patch/build.sh && plugin-patch/install.sh`).
- `PluginSettings.EnableUploads` is API-protected (403); use `mmctl --local`. Package plugins without macOS xattrs (see `plugin-patch/README.md`).
- A Mattermost upgrade that ships a newer Agents replaces our patched build: rebuild the patch for it.
- PyPI `mcp` 2.x renamed FastMCP to MCPServer; the spike pins `<2`. Run servers stateless, or a restart breaks each user's next call (`session not found`).
- The spike stub runs in the background on :8787 (`uv run spikes/d19_identity/stub_mcp.py`).
- After changing a server's tools: `POST /admin/mcp/tools/cache/clear` (empty body) **and** turn the server off and on in the config.
- After any `down -v`, re-run `.claude/skills/foo-env/scripts/bookstack_token.sh`.
- Gitea has no accounts for non-engineers. Redmine webhooks: off by default, no retries.
- Label every claim's provenance: TASK.md, the seed data (and whether it's a draft), or our own judgement.
- `notes.md` and `need_to_remember.md` belong to the user. **Don't edit them.**
