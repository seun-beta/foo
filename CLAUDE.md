# Agentic coworkers for Foo Corp

Take-home: a system that lets any of Foo Corp's ~300 teams set up "agentic coworkers" on Mattermost, with the trade-offs, design decisions and production changes documented. Task: `TASK.md`. How to run: `README.md`. Why it's built this way: `DESIGN.md` (decisions §4, trade-offs §6, production §7); `ONE_PAGER.md` is the short version; `DEMO.md` is the interview demo. Older decision history (D-NN/T-NN) is in git: `git show 9b2ddbe:docs/DECISIONS.md`.

The user's interview covers **a demo, the architecture, the trade-offs and improvements**. `notes.md` and `need_to_remember.md` are the user's own files: **don't edit them**. End meaningful work with a short **"For your notes"** list of talking points.

## Skills (`.claude/skills/`)
- `foo-env`: start, reset and query Mattermost, Gitea, BookStack and Redmine; `foo_api.py`; snapshots.
- `foo-data-map`: what's in the seeded data, how it connects, restricted resources, planted traps.
- `dev-workflow`: layout, checks, foo-db, settings and secrets, Langfuse prompts and evals.
- `mattermost-agents`: the Agents plugin (our patched `2.9.0+foo.4`): endpoints, config, approvals, gaps; `plugin_api.py`.
- `mcp-servers`: writing and testing our fastmcp servers; how user and channel identity arrive.
- `glean-reference`: Glean's patterns we model on, and how we adapt each.

## Stack
Mattermost 12.1.0 + Agents 2.9.0 (patched, `plugin-patch/`) · Gitea 1.27.3 · Redmine 7.0.3 · BookStack v26.09. Compose project `takehome`; Langfuse in `docker-compose.langfuse.yml`. Ours: one async FastAPI app (fastmcp servers, webhooks, listeners, `/coworker`) + a Celery worker on Redis, SQLAlchemy models in foo-db. Fresh start: `scripts/bootstrap.sh`.

## Conventions
- **Stack and code rule (user):** one async FastAPI app; MCP servers with `fastmcp`; async SQLAlchemy 2 ORM (models are the schema, no migrations); FastAPI `Depends`; Celery on Redis for background work. Clear, short code with no fallbacks or backward-compatibility paths. **Full dev mode:** change schemas, settings and data formats directly and rebuild foo-db. Only keep code you have run and believe is correct; if unsure, stop and say so.
- **Reuse over build:** check whether the tools or their ecosystem already do it before writing code.
- **Checks only at the end:** ruff, mypy and pytest once, when the work is done.
- Every secret goes in the one gitignored `.env` (names in `.env.example`); caches and builds in `.local/` (gitignored). Never commit either.
- The seeded services are the customer's systems: don't modify their data unless the task needs it. `docker compose -p takehome down -v` + `scripts/bootstrap.sh` is fine without asking. Langfuse can be wiped too: bootstrap re-seeds prompts, eval datasets and the judge from git (copy edits made in Langfuse back first).
- Record a design decision and its trade-off in `DESIGN.md` (§4 and §6) when it's made; agree it with the user first.
- When you learn a reusable procedure or gotcha, add it to the relevant skill.
