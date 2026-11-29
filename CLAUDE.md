# Agentic coworkers for Foo Corp

Take-home: build a system that lets any of Foo Corp's ~300 teams set up "agentic coworkers" on Mattermost, and document trade-offs, design decisions and what would change in production. Task: `TASK.md`.

The user's interview will cover **a demo of the system, the architecture, the trade-offs and improvements**. `notes.md` and `need_to_remember.md` are the user's own files (interview prep and planned workstreams): **don't edit them**. Instead, end meaningful chunks of work with a short **"For your notes"** list of talking points.

**Work happens across many short sessions. Start every session with the `session-handoff` skill.** State lives in `docs/PROGRESS.md` (where we are), `docs/DECISIONS.md` (why) and `docs/TRADEOFFS.md` (gained / gave up / revisit when). How to brief a sub-agent (template and rules to paste in): `docs/WORKSTREAMS.md`. Don't rely on chat history.

## Skills (`.claude/skills/`)
- `session-handoff`: start and end routine; keep PROGRESS and DECISIONS current.
- `foo-env`: start, reset and log into Mattermost, Gitea, BookStack and Redmine; `foo_api.py` client; snapshots.
- `foo-data-map`: what's in the data, the cross-system mapping, restricted resources, planted traps.
- `glean-reference`: Glean's patterns (sync, identity/ACLs, knowledge graph, ranking, agent governance, MCP) that we model on, and how we adapt each.
- `mattermost-agents`: the installed Agents plugin (2.9.0): endpoints, config, MCP, approvals, gaps; `plugin_api.py` helper. Our chat and agent layer (D-19).
- `dev-workflow`: uv, lint/types/tests, foo-db and migrations, settings and secrets, who owns which directory.
- `mcp-servers`: writing, registering and testing our fastmcp servers; how user identity arrives and why channel context doesn't.

## Stack (after D-20 upgrade)
Mattermost 12.1.0 + Agents 2.9.0 (our patched build `2.9.0+foo.1`, `plugin-patch/`, D-27) · Gitea 1.27.3 · Redmine 7.0.3 · BookStack v26.09. Compose project `takehome`. Ours (D-64): one async FastAPI app (fastmcp servers, webhooks, listeners) + a Celery worker on Redis, SQLAlchemy models in foo-db.

## Conventions
- **Stack and code rule (user, 2026-11-28, D-64):** one async FastAPI app; MCP servers with `fastmcp`; async SQLAlchemy 2 ORM (models are the schema, no SQL migrations); FastAPI `Depends` for dependency injection; Celery on Redis for background work (sync, scheduler, crawls). Within that stack, write clear, short code with no fallbacks or backward-compatibility paths. **Full dev mode:** there are no users, so change schemas, settings and data formats directly and rebuild foo-db from scratch; don't be over-careful. Only keep code you have run and believe is correct; if you think something is wrong or you're unsure, stop and say so instead of shipping it or working around it.
- **Reuse over build (D-21):** check whether the tools or their ecosystem already do it (plugins, native webhooks, existing MCP servers) before writing code; another language is fine if it removes a lot of our code.
- **Checks only at the end:** run ruff, mypy and pytest once, when the work is done, not after each change.
- Python. Every secret goes in the one gitignored `.env` at the repo root (D-70); snapshots and caches in `.local/` (gitignored). Never commit either.
- The seeded services are the customer's systems: don't modify their data unless the task needs it. Resetting our stack (`docker compose -p takehome down -v`, which restores the customer data from `seed/`, then re-running setup) is fine without asking (user, 2026-11-29). Ask before wiping Langfuse's volumes: the eval datasets live only there.
- Record every design decision in `docs/DECISIONS.md` as it's made (status Proposed until the user agrees), and its trade-off in `docs/TRADEOFFS.md`.
- When you learn a reusable procedure or gotcha, add it to the relevant skill.
