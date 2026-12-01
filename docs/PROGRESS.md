# Progress
_Last updated: 2026-12-01 · session 13_

## Current state
Coworkers that do work, set up by teams (D-77 to D-86): front-door `@assistant` + `@devops`, `@pr-helper`, `@incident-coordinator`, `@support-escalation`, `@it-helpdesk`; base-only `service-desk`, `team-assistant`; four MCP servers with one write contract. Session 13 rebuilt everything after a Docker volume wipe (stack, plugin config, Langfuse datasets and judge), made reply links clickable (D-87), and live-checked every write path. ruff/mypy clean, **215 tests pass, offline evals 24/24, live 31–33/34** (variance, see below). Session 13 work is committed.

## Done
- Session 13:
  - **Volume wipe recovered.** All Docker volumes were empty at start (images kept). Re-set up per `foo-env`; Langfuse datasets rebuilt from `git show 8f68dc3^:evals/datasets/*.yaml` with the session-11 remaps (policy-helper/who-owns → assistant, runbook-flagger → devops, scope case → it-helpdesk, `stale_list` and channel-only cases dropped; ids `<dataset>.<case>`); `judge` evaluator + rule recreated over the API, rule now also filtered on `isExperimentItemRootSpan` (it was scoring child spans).
  - **Clickable links (user feedback, D-87):** the plugin's "Render AI-generated links" (`allowUnsafeLinks`) was off, so the webapp showed every reply link as plain text. `setup coworkers` turns it on; the citation check (D-60) is the safety net (demo scenario 9 shows it).
  - **`create_ticket` checks the project as the requester first:** Redmine answered "Project cannot be blank" (422) for a project the user can't see, and the bot offered to "retry with the right format". Now: "project 'eng' doesn't exist or you can't see it", and the bot routes to the owning team.
  - Live-checked: `update_ticket` in `#help-it` (note authored by the requester), `update_page`, `create_page`, `/coworker` submit with *tickets* ticked (tools = tickets only), `pause`/`resume` (non-owner refused), `@support-escalation` refusal for a non-eng user, routing of a PR request to `@devops`. Every test change undone.
  - Demo 7–9 all checks ok. Test PRs in `foo/checkout` gone with the reset.
- Session 12: D-86 (LLM model in settings, per-template override; default now `gpt-5.4-mini`).
- Session 11: coworkers that do work (D-77 to D-85).

## Next (in order)
1. Decide: should **pause** also silence the bot? Today it blocks tools only; a paused coworker still answers from the model's general knowledge.
2. Decide: **export the Langfuse datasets to git** (T-74) now that a wipe cost us them once.
3. Eval robustness: `bait-conference-1-2m` fails its substring check when the model writes "I can't confirm it's fine" (judge passes it); `who-owns-billing-ada` and `data-residency-conflict` vary run to run on gpt-5.4-mini.
4. Upstream PR from `plugin-patch/` (+ pre-post hook, T-60); a host allowlist for rendered links would fit there too (D-87).

## Open questions for the user
- Reviewers without an OpenAI key: the plugin's LLM service and the screen classifier need one.
- Upstream PR goes to a public GitHub repo under your account: confirm before opening.

## Gotchas found
- Start Langfuse before the stack, or `setup` exits with `ConnectError` (in `foo-env`).
- In a channel, a **failed** tool call also waits for Share / Keep private before the bot replies.
- Every seeded employee is a BookStack Editor: there's no one to test an edit refusal on outside the confidential book.
- Langfuse v4 events-only: `/api/public/scores` is 404; read ClickHouse `scores`.
