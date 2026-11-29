# Progress
_Last updated: 2026-11-29 · session 11_

## Current state
Session 11 turned four Q&A bots into **coworkers that do work, set up by teams** (D-77 to D-85, all Proposed): front-door `@assistant` + `@devops`, `@pr-helper`, `@incident-coordinator`, `@support-escalation`, `@it-helpdesk`; base-only `service-desk`, `team-assistant`; four MCP servers (knowledge + Redmine, Gitea, BookStack writes, one write contract in `mcp/writes.py`); `/coworker` capabilities + repos picker; `/coworker pause|resume`; scheduler removed. Stack re-set up (foo-db reset, full crawl, provisioned, old agents deleted). ruff/mypy clean, **213 tests pass, offline evals 24/24**. **Nothing from session 11 is committed.**

## Done
- Session 11: plan agreed with the user (product view: platform + starter templates, requirements from TASK.md not the seed); code above; prompts seeded and four updated in Langfuse; eval items remapped to new coworker names (stale_list case archived, scope case → it-helpdesk); README, DESIGN, ONE_PAGER, skills, DECISIONS, TRADEOFFS updated.
- Verified live: `@assistant` answers with markdown links; `find_coworker` routes; `@devops` read `foo/checkout` README and opened draft PR `foo/checkout#2` authored by lee after Accept; write key refused a duplicate call in the same turn.
- Fixed live: Accept failed everywhere (plugin authorises tool decisions against its default bot; `setup coworkers` now sets `defaultBotName=assistant`); `/coworker` dialog refused (labels > 24 chars; tested now); routing lines/prompt so PR requests go to `@devops` without asking for branch names.

## Next (in order)
1. Live-check what isn't yet: `update_ticket` in `#help-it`, `update_page`/`create_page`, `/coworker` submit with ticked capabilities, `pause`, `@support-escalation` refusal for a non-eng user, the re-asked routing question.
2. `uv run python -m evals.demo` and `evals run --live` (agent cases now on `@assistant`).
3. Clean up test PRs in `foo/checkout` (#1 closed, #2 open) if not wanted for the demo.
4. Review the diff and commit (user to ask).
5. Upstream PR from `plugin-patch/` (+ pre-post hook, T-60).

## Open questions for the user
- Reviewers without an OpenAI key: the plugin's LLM service and the screen classifier need one.

## Gotchas found
- The Agents plugin's config lives in Mattermost's database: a re-seed wipes it (procedure in `mattermost-agents`).
- Gitea's `html_url` follows the request's Host header: build links from `gitea_url`.
