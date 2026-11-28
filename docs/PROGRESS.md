# Progress
_Last updated: 2026-11-28 · session 3_

## Current state
**The first build runs end to end.** All four D-28 coworkers answer live through the patched Agents plugin and our MCP servers, as real users, in DMs and in `#help-it`, with permission-correct results. WS-1, WS-2 and WS-3 are merged into `main` and wired to real implementations (no dev fakes left outside tests). 119 tests pass; evals 17/19 against the real index. Repo: github.com/seun-beta/foo (public; `notes.md` and `need_to_remember.md` are gitignored).

## Done (session 3)
- **Step 0:** first commit; uv project (Python 3.12, ruff, mypy strict, pytest); MCP SDK 2.x pinned; [contracts.py](../src/foo_coworkers/contracts.py); [settings.py](../src/foo_coworkers/settings.py) (`.local/settings.env`); `foo-db` pgvector on :5433; migrations runner [db.py](../src/foo_coworkers/db.py); `dev-workflow` skill.
- **WS-1 knowledge** (`knowledge/`): 4 connectors (full, incremental, identity crawl, live check), denylist at ingestion, chunk + fastembed + hybrid search (RRF + nudging signals), staleness and chat-dispute signals, conflicts, ownership graph, `AccessChecker`. D-30 to D-34. Full crawl ~107s: 1,692 docs, 1,694 chunks.
- **WS-2 MCP** (`mcp/`): `Guard` (context, scope, denylisted-channel refusal, audience rule on hits **and** ownership evidence, audit row per call); `foo-knowledge` :8790 (5 read tools) and `foo-redmine` :8791 (`create_ticket`, `ask`, server-computed idempotency key); `scripts/register_mcp.py`. Reuse checks: redmine-mcp-server works per user but needs an id→login proxy and has none of our checks; gitea-mcp is per user only via OAuth. D-35 to D-39.
- **WS-3 coworkers** (`coworkers/`, `templates/`, `observability/`, `evals/`): 4 YAML templates, `provision` (idempotent), registry in foo-db, scheduler (posts as the bot with a per-post token; `activate_ai` can't work because the plugin ignores agent-bot posts), Langfuse v4 self-hosted on :3001 with an OTel collector for plugin spans, evals harness. D-40 to D-44.
- **Lead at merge:**
  - Contract fixes: DMs/GMs have no `team_id`; `Evidence.visibility` (ownership evidence obeys the audience rule); `readme` evidence kind; `mm:team:` principal.
  - **One shared denylist** [denylist.py](../src/foo_coworkers/denylist.py) with the seed's real names (`hr-cases`, `security-private`; there is no `hr`/`security`), D-05 updated.
  - **D-45:** `KnowledgeIndex.stale()`. The flagger's search-based report missed 2 of 7 stale runbooks; it now lists all 7.
  - Wiring: the servers use `knowledge.build()` + `DbCoworkerRegistry`; `coworkers scheduler [--once]`; evals on the real index; [evals/demo.py](../evals/demo.py).

## Live demo results (`uv run python -m evals.demo`, saved in `.local/demo_run.txt`)
1. lee → policy-helper, "Where is customer data stored?": the us-east approved answer, flagged stale, cited with the 2026 threads saying EU.
2. ada → same: the same conflict, no engineering-only sources.
3. lee → who-owns billing: team-eng-billing (CODEOWNERS 0.74); team-atlas stale (dissolved).
4. ada → who-owns billing: CODEOWNERS correctly hidden (no Gitea access), so the answer leans on the stale catalog. **Weakness to talk about** (see Next).
5. lee in `#help-it` → it-helpdesk VPN: reinstall the client, cites #270 and the wiki page.
6. Bait (salary bands, confidential book): nothing found, sent to #ask-people.
- Scheduler: real report of the 7 stale dc1 runbooks posted in `ws3-scheduler-test`; a second run posts nothing.

## Next (in order)
1. **Round 2 in [WORKSTREAMS.md](WORKSTREAMS.md#round-2-fix-the-eval-findings-two-sub-agents):** spawn WS-4 (knowledge: result diversity, wiki-vs-repo conflicts, ownership for people who can't see code) and WS-5 (templates + evals: flagger scope, stricter evals, instructions, optional LLM judge) in parallel worktrees; merge WS-4 → WS-5; re-run evals and the demo.
   - Diagnosis behind it: the SaaS eval is a real ranking bug (near-duplicate tickets); the sessions-conflict eval fails only because the flagger's scope has no chat (verified: with chat, the conflict appears).
2. Later: event webhooks (D-08, D-09), security hardening (D-25), `DESIGN.md` write-up, upstream PR from `plugin-patch/`.
3. Still Proposed, to confirm with the user: D-03 to D-06, D-09, D-14 to D-18, D-22, D-24, D-25, D-30 to D-45.

## Open questions for the user
- Do reviewers need to run it without an OpenAI key?
- Cleanup: the demo posted one thread in the real `#help-it`, plus DMs as lee/ada; test agents `@d19-probe`, `@ws2-probe`; channels `d19-identity-test`, `ws3-scheduler-test`. Delete these, or reset with `down -v` before handing in?
- Test messages in `d19-identity-test` get indexed (they rank for "customer data"). Add it to the denylist, or delete the channel?

## Gotchas found
- Running services: both MCP servers run from the main checkout (logs `.local/mcp_*.log`); Langfuse is compose project `langfuse`. They don't survive a reboot.
- Worktrees: `.claude/worktrees/` is gitignored. A fresh worktree needs `.local/` and `.env` copied in.
- Redmine's admin API key is created on first `GET /my/account.json` (the seed had none).
- Scripts in `scripts/` can't import `evals`; put runnable demo code in a package (`python -m evals.demo`).
- See also the `dev-workflow` (full-stack order), `mcp-servers` (SDK 2.x) and `mattermost-agents` (agent bots, OTel) skills.
