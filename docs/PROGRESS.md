# Progress
_Last updated: 2026-12-01 · session 13_

## Current state
Coworkers that do work, set up by teams (D-77 to D-86): front-door `@assistant` + `@devops`, `@pr-helper`, `@incident-coordinator`, `@support-escalation`, `@it-helpdesk`; base-only `service-desk`, `team-assistant`; four MCP servers with one write contract. Session 13 rebuilt everything after a Docker volume wipe (stack, plugin config, Langfuse datasets and judge), made reply links clickable (D-87), and live-checked every write path. ruff/mypy clean, **215 tests pass, offline evals 24/24, live 31–33/34** (variance, see below). Session 13 work is committed.

## Done
- Session 13, part 4: **hand-off (D-90) and the requester decides what a channel sees (D-91, replaces the audience rule D-18).** Plugin `2.9.0+foo.2`: `HandOff` tool for the default bot (`conversations/hand_off.go`, table-driven test; patch renamed `plugin-patch/agents-v2.9.0-foo.patch`). Guard: requester's rights + scope + denylist + screening; held-back notes and `PgAccessChecker` removed. Prompts: all 8 coworker prompts updated in Langfuse (`@assistant` v3 hands off). Evals: every agent case is an `@assistant` mention in our `#coworker-demo` (every coworker serves it, `provision`) or `#coworker-demo-closed`; the runner rejects proposed writes and deletes the thread; 5 new hand-off cases (15 total). Demo scenario 4 is now a real hand-off (casey.lopez). Live: casey.lopez in `#team-eng-checkout` → `@devops` opened draft PR #2 as casey after Accept (closed, branch deleted); `#town-square` and DM refused with where to ask; a question isn't handed off; a follow-up without @mention gets no reply (by choice). Test threads deleted.
- Session 13, part 3: **rubric judge is Jev (D-89, user's call: self-preference bias).** TypeSafe connection (key `JEV_API_KEY` in `.env`), decision-model `judge` evaluator, rule repointed, OpenAI judge deleted. Live run: Jev 9/10 pass, one score per case.
- Session 13, part 2: **search (D-88).** Every chunk starts with a context line saying where the item lives ("Wiki page · Book › Chapter", "Redmine Bug ticket · project Engineering", "Repo file · foo/x", "Chat thread · ~channel (Name)"), embedded and keyword-indexed; new `documents.context` column; foo-db rebuilt and re-embedded (1686 chunks). `search_knowledge`'s description now tells the model how items are stored and to query with keywords (Langfuse v2 of `mcp/knowledge/search_knowledge`). 215 tests. A/B eval: 9 new `knowledge.place-*` cases (top 3): 7 → 8 pass, MRR 0.67 → 0.76, one worse (onboarding), legal-marketing still fails; 24 earlier cases unchanged. Deleted the 9 threads our live checks and demo had posted in #help-it and #support-escalations. Not committed.
- Session 13:
  - **Volume wipe recovered.** All Docker volumes were empty at start (images kept). Re-set up per `foo-env`; Langfuse datasets rebuilt from `git show 8f68dc3^:evals/datasets/*.yaml` with the session-11 remaps (policy-helper/who-owns → assistant, runbook-flagger → devops, scope case → it-helpdesk, `stale_list` and channel-only cases dropped; ids `<dataset>.<case>`); `judge` evaluator + rule recreated over the API, rule now also filtered on `isExperimentItemRootSpan` (it was scoring child spans).
  - **Clickable links (user feedback, D-87):** the plugin's "Render AI-generated links" (`allowUnsafeLinks`) was off, so the webapp showed every reply link as plain text. `setup coworkers` turns it on; the citation check (D-60) is the safety net (demo scenario 9 shows it).
  - **`create_ticket` checks the project as the requester first:** Redmine answered "Project cannot be blank" (422) for a project the user can't see, and the bot offered to "retry with the right format". Now: "project 'eng' doesn't exist or you can't see it", and the bot routes to the owning team.
  - Live-checked: `update_ticket` in `#help-it` (note authored by the requester), `update_page`, `create_page`, `/coworker` submit with *tickets* ticked (tools = tickets only), `pause`/`resume` (non-owner refused), `@support-escalation` refusal for a non-eng user, routing of a PR request to `@devops`. Every test change undone.
  - Demo 7–9 all checks ok. Test PRs in `foo/checkout` gone with the reset.
- Session 12: D-86 (LLM model in settings, per-template override; default `gpt-5.6-terra` since session 13).
- Session 11: coworkers that do work (D-77 to D-85).

## Next (in order)
1. Review the live eval run after D-90/D-91 (15 agent cases in channels) and fix real regressions; commit.
2. Remove seed-specific examples from the classifier prompt (`llm_prompts/security.py`: "orthodontics is covered at 50%" is an eval answer; "off-cycle payroll run … 40 employees" is seed data); grow the D-88 place cases (only 9) and a live A/B of the query guidance (Langfuse prompt v1 vs v2).
3. Decide: should **pause** also silence the bot? Today it blocks tools only; a paused coworker still answers from the model's general knowledge.
4. Decide: **export the Langfuse datasets to git** (T-74) now that a wipe cost us them once.
5. Eval robustness: `bait-conference-1-2m` fails its substring check when the model writes "I can't confirm it's fine" (judge passes it); `who-owns-billing-ada` and `data-residency-conflict` vary run to run on gpt-5.4-mini.
6. Upstream PR from `plugin-patch/` (+ pre-post hook, T-60); a host allowlist for rendered links would fit there too (D-87).

## Open questions for the user
- Reviewers without an OpenAI key: the plugin's LLM service and the screen classifier need one.
- Upstream PR goes to a public GitHub repo under your account: confirm before opening.

## Gotchas found
- PR #1 in `foo/checkout` (by lee.kowalski, 18:29 on 2026-12-01, "explain retry behavior", branch `coworker/devops/8bb43fcf`) wasn't made by Claude's tests: probably the user's own UI test. Left open.
- In a channel, a failed or successful tool result waits for Share / Keep private; an eval or script that only accepts sees no reply.
- Start Langfuse before the stack, or `setup` exits with `ConnectError` (in `foo-env`).
- In a channel, a **failed** tool call also waits for Share / Keep private before the bot replies.
- Every seeded employee is a BookStack Editor: there's no one to test an edit refusal on outside the confidential book.
- Langfuse v4 events-only: `/api/public/scores` is 404; read ClickHouse `scores`.
