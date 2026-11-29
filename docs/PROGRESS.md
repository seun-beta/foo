# Progress
_Last updated: 2026-11-28 · session 7_

## Current state
**Merged to `main` (`57e5146`) and pushed:** the whole codebase moved to the user's framework stack (D-64): one async **FastAPI** app (`app.py`) mounts both MCP servers built with **fastmcp** (`/knowledge/mcp`, `/redmine/mcp`), serves the webhooks (`/hooks/{source}`) and runs the Mattermost sync listener and the citation listener in its lifespan; a **Celery** worker with beat on **Redis** runs per-item sync tasks, the Mattermost catch-up, scheduled reports and crawls; **SQLAlchemy 2** models (`models.py`) are the schema (SQL migrations deleted, `sync.events` dropped); dependencies through FastAPI/fastmcp **`Depends`**. Verified live: crawl counts identical, `evals run` 25/25, six demo scenarios through the plugin, Mattermost post indexed/removed in ~1s, signed webhook → Celery sync. **197 tests pass; mypy (104 files) and ruff clean.** Running now: the app (`.local/app.log`) and the Celery worker (`.local/celery.log`).

## Done (session 8, 2026-11-29, not committed yet)
- **D-75 LLM prompts in Langfuse** (13: `coworkers/*`, `mcp/<server>/*`, `security/classifier`), read by label `production` (`prompts.text` / `chat_prompt`, no fallback). Seeds are Python in `src/foo_coworkers/llm_prompts/` (the user's call: f-strings/Jinja possible); `scripts/seed_prompts.py` (also in Compose `setup`) creates only missing ones. Classifier generations link to their prompt version. Templates use `instructions_prompt:`.
- **D-74 evals as Langfuse experiments** (started by the user, finished here): cases only in Langfuse datasets (17/8/10 + 2 archived channel cases), our checks as the `pass` item evaluator, the rubric graded by the Langfuse LLM-as-judge `judge` through an evaluation rule. `evals/judge.py`, `evals/datasets/`, the judge settings and the `evals/judge` prompt removed. Verified: `evals run` 25/25; `--live` 34/35 (data-residency, known), 10 `judge` scores arrived.
- Checks: full pytest, ruff, mypy clean.

## Done (session 7)
- **Write-up:** `DESIGN.md` (architecture, sequence diagram, key decisions, security model, trade-offs, limits, production list, proposed 10-step demo) and a new `README.md` (what it is, diagram, how to run, how a team adds a coworker from a template). Both updated for the new stack.
- **Decisions:** D-63 (one FastAPI app, Accepted, amended by D-64), D-64 (async + ORM + `Depends` + fastmcp + Celery on Redis, replacing `sync.events`; Accepted, the user's call). T-63, T-64. The "plainest code, no frameworks" rule is replaced in CLAUDE.md, D-26 and memory.
- **Rewrite** (one go, as asked): `models.py`, `db.py` (`create`/`reset`), `services.py`, `app.py`, `celery_app.py`, `tasks.py`, `mcp/deps.py`; knowledge, MCP, security, sync, coworkers and evals all async; scripts point at the app (`register_webhooks.py` finds old hooks by path, so it replaced the :8800 ones). Redis added to `docker-compose.yml`. foo-db rebuilt from the models and re-crawled; coworkers re-provisioned; MCP servers and webhooks re-registered.
- **Bug found and fixed:** Starlette lower-cases header names in `dict(request.headers)`, so webhook signatures failed; now passes `request.headers` (test in `tests/sync/test_receiver.py`).
- Skills updated: `dev-workflow`, `mcp-servers`, `mattermost-agents`, `foo-env`.

## Next (in order)
1. **Round 4**, one agent, brief in `docs/ROUND4_BRIEF.md`: demo steps 6–7, citation check for channel replies, containerise the app and worker, Flower, the `/coworker` slash command, cleanup for hand-in (no `down -v`).
2. Upstream PR from `plugin-patch/` (+ a pre-post hook, T-60).
3. Still Proposed, to confirm with the user: D-03 to D-06, D-09, D-14 to D-18, D-22, D-24, D-25, D-30 to D-62.

## Open questions for the user
- "Remove the evals for now": keep the suite and only pause changes (current reading), or take `evals/` out?
- Reviewers without an OpenAI key: the judge and the screen classifier need one.
- Label ~20 replies by hand before quoting judge numbers?

## Gotchas found
- **The citation check misses channel replies by a bot that isn't a channel member** (`@it-helpdesk` in `#help-it`: its websocket never sees its own post). Pre-existing (D-60), seen in this session's demo: 5 of 6 replies checked.
- fastmcp `Depends` needs an async context manager for cleanup; a plain async generator is passed through as the generator object.
- A list-of-dicts `insert` can't hold `func.now()` (psycopg "cannot adapt"); pass Python datetimes.
- On macOS Celery runs a spawn pool; each child loads the embedding model on its first task. Run one uvicorn worker (the listeners would start twice).
- `test_traps.py::test_search_flags_the_stale_runbook_and_its_chat_disputes` was intermittent before; passed in this session's full run.
