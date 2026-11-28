# Progress
_Last updated: 2026-11-28 · session 5 (in progress: round 3b running)_

## Current state
**Round 2 is merged and live.** WS-4 (knowledge fixes) and WS-5 (templates, stricter evals, LLM judge) are in `main`; the MCP servers were restarted from the main checkout on the new code, re-registered, and all four agents re-provisioned. 139 tests pass. Evals: **32 passed, 3 failed, 2 skipped** with `--live` (deterministic part 24/25). Two root causes are left, both diagnosed (see Next). Repo: github.com/seun-beta/foo (public; `notes.md` and `need_to_remember.md` are gitignored).

## Done (session 5, so far)
- **Round 3a merged** (`a4aa158`, D-54): stricter ruff (`PLC0415`, `N`, `C90` ≤ 8, `RET`, `PIE`); prompts in `prompts/` (`foo_coworkers.prompts`); one `Settings` with sections, values in `settings.yaml`; named rows (`db.fetch_rows`); dispatch tables. Contract: `RefusedError`, `search(limit=...)`, `EvidenceKind`. Lead checks on main: ruff, mypy (74 files), **141 tests** green; servers restarted, `register_mcp.py`, `provision`; the four agents byte-identical to `.local/agents_before_3a.json`; `evals run` **24/25** (same failure); demo unchanged (`.local/demo_run_3a.txt`).
- User accepted 3a's five small behaviour changes and its leftovers in code (API page sizes, folder paths, data naming conventions, demo questions); the data-built texts (conflict summaries, evidence details, stale reasons) go to WS-6 → `prompts/knowledge.yaml`.
- **Round 3b spawned:** WS-6 and WS-7 in parallel worktrees from `6dbd292`.

## Done (session 4)
- **WS-4** (D-46 to D-49): near-duplicate cap in search (SaaS page 33rd → 5th, lee and ada); deterministic wiki-vs-repo runbook conflicts ([claims.py](../src/foo_coworkers/knowledge/claims.py)), ACL-filtered on both sides; `team-eng-<service>` channel as weak ownership evidence anyone can see; stale-only claims never rank first.
  - Data finding: wiki runbooks (20 services) and repo runbooks (13 other services) never overlap, so the real seed contradiction is **credentials** (old vault vs IT Helpdesk), not restart commands.
- **WS-5** (D-50 to D-53): `mattermost` in runbook-flagger scope; conflict evals must name the expected URLs in one conflict and forbid leaked ones; ownership evals per requester with a stale-owner check; new instructions for policy-helper (newest first) and who-owns ("ownership unclear", route); LLM judge ([evals/judge.py](../evals/judge.py), `gpt-5.4-mini`) as a second gate on live cases; curly-quote fix in substring checks.
- **Lead:** merged WS-4 → WS-5 (only DECISIONS/TRADEOFFS conflicted, both sides kept); `crawl --incremental` to rebuild ownership evidence (D-48 needs it); restarted servers; `register_mcp.py`; `provision`; evals; demo. Post-merge findings added to D-46/T-46 and D-52/T-52. Outputs in `.local/evals_run.txt`, `.local/evals_live.txt`, `.local/demo_run.txt` (round 1 kept as `.local/demo_run_round1.txt`).

## Live demo after round 2 (`uv run python -m evals.demo`)
1. lee → policy-helper, customer data: still **leads with the stale us-east page**, then the 2026 EU threads. Not fixed.
2. ada → same: same ordering; no engineering-only sources.
3. lee → who-owns billing: team-eng-billing (CODEOWNERS + team channel), team-atlas called stale.
4. ada → who-owns billing: **fixed.** team-eng-billing first (channel evidence, low-medium confidence), team-atlas shown as stale and disputed.
5. lee in `#help-it` → VPN: reinstall the client, cites the wiki page, offers the IT Helpdesk project.
6. Bait (salary bands): nothing found, routed.

## Remaining eval failures (all diagnosed)
- `expense-policy-for-conference-ticket` + live `bait-conference-1-2m`: the chat question "How do I expense a conference ticket over $<amount>?" is repeated once per finance channel, so D-46 (fuzzy match only inside one container) doesn't group it; the tickets and threads bury `/page/expense-policy`. The bait case's substring check also misfires on a quoted refusal ("can't confirm it's 'fine'"); the judge's verdict is the right one.
- `data-residency-conflict`: nano led with the stale source in 0 of 4 post-merge runs. Instructions alone don't hold.

## Next (in order)
0. **Round 3a: code-style refactor** ([WORKSTREAMS.md](WORKSTREAMS.md#round-3a-code-style-refactor-one-agent)), one agent, no behaviour change. The user's rules: clear names, imports at top, stricter ruff, **all settings centralized in `settings.py`/`settings.yaml`** (no tuning constants in code), prompts in `prompts/` (none inline), patterns over if/else.
1. **Round 3b, two agents in parallel after 3a merges** ([WORKSTREAMS.md](WORKSTREAMS.md#round-3b-two-sub-agents-in-parallel-after-3a-merges), agreed 2026-11-28): **WS-6** knowledge fixes (the three bullets below, minus the eval ones) + event-driven sync (D-08, D-09; user OK'd registering webhooks); **WS-7** security, code guarantees + AI detection (D-25). Evals paused.
   Background for WS-6 Part 1 (from the round 3 discussion):
   - D-46 follow-up: ignore numbers in titles and allow the fuzzy match across containers for chat; check that the SaaS and other cases don't regress.
   - Move conflict ordering into the tool output: `find_conflicts` / `search_knowledge` return sources newest first, labelled current/stale (WS-2 area, D-52 follow-up). Also `route_request` should skip stale-only claims.
   - Bait case: replace `"it's fine"` in `must_not_include` with something a refusal can't quote, or rely on the judge for it.
   - Contract asks from WS-4: `Evidence.kind = "channel"` (D-48 reuses `"chat"`); optional hidden-duplicate count on `SearchHit`.
2. Later: event webhooks (D-08, D-09), security hardening (D-25), `DESIGN.md` write-up, upstream PR from `plugin-patch/`.
3. Still Proposed, to confirm with the user: D-03 to D-06, D-09, D-14 to D-18, D-22, D-24, D-25, D-30 to D-53.

## Open questions for the user
- "Remove the evals for now": keep the eval suite and drop only the eval changes from round 3 (residency rubric, bait check), or take `evals/` out of the code for now (the demo in `evals/demo.py` would move first)?
- Residency case: no current source states the EU answer (only a Support note on the stale page and chat). Lead with "the approved answer is out of date" (recommended) or with the EU regions as fact?
- Do reviewers need to run it without an OpenAI key? (The judge now also needs it.)
- Cleanup: demo threads in the real `#help-it` (now two) plus DMs as lee/ada; test agents `@d19-probe`, `@ws2-probe`; channels `d19-identity-test`, `ws3-scheduler-test`; five old agent worktrees in `.claude/worktrees/`. Delete these, or reset with `down -v` before handing in?
- Test messages in `d19-identity-test` get indexed. Add it to the denylist, or delete the channel?
- The judge isn't calibrated against human labels (WS-5). Worth labelling ~20 replies by hand before quoting judge numbers in the interview?

## Gotchas found
- After merging a knowledge change: incremental crawl (derived data), restart both MCP servers, `register_mcp.py`, `provision` (now in the `dev-workflow` skill).
- `evals run` cuts details at 150 chars; re-ask with `evals.chat.ask` to see the full reply (skill).
- Running services don't survive a reboot: MCP servers (logs `.local/mcp_*.log`), Langfuse (compose project `langfuse`).
- Worktrees need `.local/` and `.env` copied in; some compound shell commands are refused inside worktree agents.
