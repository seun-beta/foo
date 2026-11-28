# Progress
_Last updated: 2026-11-28 · session 6_

## Current state
**Round 3b is merged and live** (`138fa33` WS-6, `46bbb9a` WS-7). The knowledge layer now syncs from events in seconds (webhooks + Mattermost websocket into a Postgres queue), and a security layer sits in `Guard`: rate limits, a post-hoc citation check, injection and sensitive-data screening. On main: ruff, format, mypy (100 files) clean; **197 tests**, full run 196 passed + 1 intermittent (see Gotchas); `evals run` **25/25** (was 24/25); `evals.demo` runs all six scenarios. Running from the main checkout: both MCP servers, `sync serve|worker|listen`, `security listen`; webhooks registered in Gitea, BookStack, Redmine.

## Done (session 6)
- **Prune:** removed the 10 merged agent worktrees and branches (~6 GB), superseded `.local/` runs and spike output, and `spikes/d19_identity/`. `docs/WORKSTREAMS.md` is now a short brief template plus rules (old briefs in git history). New standing rules: full dev mode (no backward compatibility, rebuild foo-db freely) and checks only at the end of a task.
- **Round 3b** in two parallel worktree agents (WS-6 ~49 min / ~303k tokens; WS-7 ~30 min / ~270k tokens; WS-7 was cut once by the 5-hour API limit and resumed). The user asked mid-run for less extra code and one lint/test pass at the end.
- **WS-6** (D-55 to D-58): near-duplicates ignore numbers (cherry-picked `cd14e44`); conflict summaries lead with the newest chat, labelled as chat; data-built texts in `prompts/knowledge.yaml` (stored evidence unchanged); `route_request` → `route_to: null`, "ownership unclear", `ask_in: eng-all` when every visible claim is stale; event-driven sync (`src/foo_coworkers/sync/`, `scripts/register_webhooks.py`, schema `sync`). Agent's latencies: BookStack page 5.6s, Redmine issue 3.2s, MM post 1.8s (joined channel) / 14s (catch-up). Lead's check after merge: MM post indexed in 7s, gone 6s after delete, events `done`.
- **WS-7** (D-59 to D-62, D-25 table rewritten): `security/` + `Guard` hooks; 20/min, 500/day per user, 60/5000 per coworker; citation listener per bot; code patterns → keyword pre-filter → `gpt-5.4-nano` classifier, cached; flagged items withheld (citation kept). Scan of 1,697 docs: 0 pattern hits, 161 pre-filter hits, 0 classifier flags after one prompt fix; ~402 nano calls, a few cents. It `chmod 600`'d `.env` and `.local/langfuse.env`; servers now refuse to start if secret files are group/world readable.
- **User accepted** (before merge): all WS-6 and WS-7 behaviour changes and style leftovers (protocol constants, regex tables, SQL, logs, `noqa: N802` on `do_POST`); the admin web logins for webhook registration (note for prod, T-57); **classifier outage not designed for** → production item (T-61, `need_to_remember.md` at the user's request).
- **Merge:** conflicts only where both added (settings sections, docs rows, `websockets` pin, `uv.lock` re-locked); one semantic conflict fixed (WS-7 tests didn't pass WS-6's new `ask_when_unclear`). `crawl --full` run (new thread `updated_at` rule). Evals in `.local/evals_run_3b.txt`, demo in `.local/demo_run_3b.txt`.

## Next (in order)
1. **`DESIGN.md` write-up** (architecture, trade-offs from `TRADEOFFS.md`, production list, demo script). Decide the demo order with the user; sync and security now have demo moments (edit a page → answer changes in seconds; injection post withheld; made-up link flagged).
2. Upstream PR from `plugin-patch/` (+ a pre-post hook, T-60).
3. Still Proposed, to confirm with the user: D-03 to D-06, D-09, D-14 to D-18, D-22, D-24, D-25, D-30 to D-62.

## Open questions for the user
- "Remove the evals for now": keep the suite and only pause changes (current reading), or take `evals/` out (the demo in `evals/demo.py` would move first)?
- Residency demo: nano still opens with the stale answer, though the EU evidence and its date now sit right beside it (the tool output leads with it). Good enough, or change instructions?
- Reviewers without an OpenAI key: the judge and now WS-7's classifier need one (pre-filter hits error without it).
- Cleanup before hand-in: demo threads in `#help-it`, DMs as lee/ada, `@ws7-probe` DMs, WS-7's two test posts in `ws3-scheduler-test`, test agents `@d19-probe`/`@ws2-probe`, channels `d19-identity-test`/`ws3-scheduler-test`, the leftover `d19-stub` plugin MCP entry (nothing listens on 8787), registered webhooks (`register_webhooks.py --remove`), Redmine `webhooks_enabled`. Delete, or `down -v`?
- The judge isn't calibrated against human labels. Label ~20 replies by hand before quoting judge numbers?

## Gotchas found
- `test_traps.py::test_search_flags_the_stale_runbook_and_its_chat_disputes` is intermittent (failed once in a full run for WS-6 and once for the lead; passes alone). Thin ranking margin; not root-caused (`dev-workflow` skill).
- Parallel agents can hit the 5-hour API limit; resume with SendMessage, the worktree keeps their work.
- Two streams adding the same dependency conflict in `pyproject.toml`/`uv.lock`: one pin, `uv lock`. Run mypy after merging for semantic conflicts.
- Running services (MCP servers, sync ×3, security listener) don't survive a reboot; commands in `dev-workflow`. Stop `security listen` with SIGTERM so it revokes its bot tokens.
