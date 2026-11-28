# Progress
_Last updated: 2026-11-28 · session 5_

## Current state
**Round 3a (code-style refactor) is merged and live** (`a4aa158`, D-54). Prompts are in `prompts/`, all settings in one `Settings` with values in `settings.yaml`, rows are named, branching is table-driven, ruff is stricter. On main: ruff, mypy (74 files) and **141 tests** green; both MCP servers restarted from main, `register_mcp.py`, `provision`; `evals run` **24/25**; demo unchanged. **Round 3b (WS-6, WS-7) was started and stopped early** at the user's request, to continue in a fresh session. Repo: github.com/seun-beta/foo (public; `notes.md` and `need_to_remember.md` are gitignored).

## Done (session 5)
- **Round 3a** by one worktree agent (6 commits, ~65 min, ~514k tokens); lead merged it and checked: the four agents are byte-identical to `.local/agents_before_3a.json` (instructions and every other field); ~200 knowledge outputs identical before and after (agent's check); evals output identical; demo in `.local/demo_run_3a.txt`, evals in `.local/evals_run_3a.txt`.
- User accepted 3a's five small behaviour changes (tool descriptions lost leftover docstring indentation; `crawl` prints a number, not `[n]`; eval runner rejects an unknown case kind earlier; `Embedder` refuses a non-384 model; SQL `LIMIT` is a bound parameter) and its leftovers in code (API page-size maximums, `prompts/`/`migrations/` paths, data conventions `team-eng-<service>`, `"Runbook: "`, `REPO_FILES`, the tool→approval table, demo questions).
- The data-built model texts (conflict summaries, evidence `detail`, stale reasons) are now **WS-6 Part 1 item 4** → new `prompts/knowledge.yaml` (brief updated, `6dbd292`).
- **Round 3b, first attempt, stopped:** both agents spawned from `6dbd292`, stopped after a few minutes. Nothing touched the live services (no `sync`/`security` schema, no webhooks, no extra plugin MCP entries). What they left:
  - **WS-6** branch `worktree-agent-ac374001c46df5132`: commit `cd14e44` (Part 1 item 1, number-blind near-duplicates, cross-channel chat match) + **uncommitted, unverified** work on items 2 and 4 (`prompts/knowledge.yaml`, `knowledge/texts.py`, index/ownership/signals). 
  - **WS-7** branch `worktree-agent-aa9056e26cd7b152a`: nothing committed; **uncommitted, unverified** start (`migrations/500_security.sql`, `prompts/security/`, `security/`, `settings` section, a new dependency in `pyproject.toml`/`uv.lock`).
  - Copies in `.local/round3b_wip/` (`0001-…patch` = `cd14e44`, `ws6-uncommitted.patch`, `ws7-uncommitted.patch`), in case the worktrees are removed.

## Next (in order)
1. **Round 3b again** ([WORKSTREAMS.md](WORKSTREAMS.md#round-3b-two-sub-agents-in-parallel-after-3a-merges)): spawn WS-6 and WS-7 in parallel worktrees from main, each prompt = its brief + the Round 3b shared notes + "Rules for every workstream" + the user's code style rules, pasted in full, plus the lead's extra notes (report (a) behaviour changes beyond the brief and (b) style-rule leftovers; no attribution; don't push). Session 5's prompts used these extra notes:
   - WS-6: shared live index, only own test items; sync websocket listener is WS-6's; copy webhook secrets back to main's `.local/settings.env`; report webhooks left registered and the lead's commands; record `AllowedUntrustedInternalConnections` changes in `foo-env`. Start by cherry-picking `cd14e44` (verified by the agent before commit); the uncommitted patch is reference only.
   - WS-7: own MCP copies on 8796–8799 registered as extra plugin entries on a test agent, removed at the end; crawl the test channel itself; self-contained bot-post listener in `security/`; name the `Guard` constructor lines changed in both servers; classifier only on pre-filter hits + a sample, with cost. Start fresh; the patch is reference only.
2. **After both report back (lead):** merge WS-6 → WS-7, migrate, restart servers, start sync receiver and worker, `register_mcp.py`, `register_webhooks.py`, `provision`; `evals run`, `evals.demo`, sync and security live checks; update PROGRESS, DECISIONS (D-55 to D-62), TRADEOFFS, skills.
3. Later: `DESIGN.md` write-up, upstream PR from `plugin-patch/`.
4. Still Proposed, to confirm with the user: D-03 to D-06, D-09, D-14 to D-18, D-22, D-24, D-25, D-30 to D-54.

## Open questions for the user
- If a sub-agent reports a behaviour change or a style-rule leftover, stop and ask before merging (the user's standing rule for this round).
- "Remove the evals for now": keep the suite and only pause changes (current reading), or take `evals/` out of the code (the demo in `evals/demo.py` would move first)?
- Residency case: lead with "the approved answer is out of date" (recommended) or with the EU regions as fact?
- Do reviewers need to run it without an OpenAI key? (The judge needs it; WS-7's classifier will too.)
- Cleanup before hand-in: demo threads in `#help-it`, DMs as lee/ada, test agents `@d19-probe`/`@ws2-probe`, channels `d19-identity-test`/`ws3-scheduler-test`, now **eight** old agent worktrees in `.claude/worktrees/`. Delete, or `down -v`?
- The judge isn't calibrated against human labels. Label ~20 replies by hand before quoting judge numbers?

## Remaining eval failures (unchanged, diagnosed)
- `expense-policy-for-conference-ticket` (+ live `bait-conference-1-2m`): the same chat question repeats once per finance channel; WS-6 Part 1 item 1 targets it.
- `data-residency-conflict` (live): nano leads with the stale source; WS-6 Part 1 item 2 (summary leads with newer sources) targets it. Demo scenario 1 still shows it.

## Gotchas found
- `plugin_api.py` prints the HTTP status on the first line; strip it (`sed 1d`) before parsing the JSON.
- Sub-agents in parallel are expensive: each sends its whole context every call (3a alone ~514k tokens). Spawn 3b only when the session can stay open until they report.
- A worktree agent may start from an older base; tell it to `git merge --ff-only main` first (3a's did).
- After merging a knowledge change: incremental crawl, restart both MCP servers, `register_mcp.py`, `provision` (`dev-workflow` skill). Running services don't survive a reboot.
