---
name: dev-workflow
description: How to set up, lint, type-check, test and run our Python code (src/foo_coworkers: async FastAPI app, Celery worker, SQLAlchemy models), foo-db, settings and secrets, Langfuse prompts and evals, and commit rules. Use before writing, running or committing any product code in this project.
---

# Dev workflow

## Layout (`src/foo_coworkers/`)
| Path | What |
|---|---|
| `contracts.py` | shared types and Protocols |
| `settings.py` | every setting with its value as the default, and `DENYLIST` |
| `models.py`, `db.py` | every table as a SQLAlchemy model (the models are the schema); engine and sessions |
| `app.py`, `services.py` | the FastAPI app (MCP servers, webhooks, `/coworker`, citation listener) and what it opens once |
| `tasks.py`, `celery_app.py` | Celery tasks and the beat schedule |
| `setup/` | `python -m foo_coworkers.setup <step> ...`: `prompts db reset-db plugin coworkers mcp webhooks remove-webhooks command` |
| `knowledge/` | connectors, crawl, hybrid index, ACLs, ownership, signals, claims |
| `mcp/` | the four MCP servers, `guard.py` (every tool call), `writes.py` (every write), audit, deps |
| `sync/` | webhook receiver, Mattermost listener, per-item sync |
| `security/` | rate limits, injection/sensitive-data screen, citation check |
| `coworkers/` | templates, provision, registry, `/coworker` form and pause |
| `observability/` | Langfuse tracing, OTel collector config |
| `llm_prompts/`, `prompts.py` | seeds for the Langfuse prompts, and reading them |
| `messages.py`, `*/texts.py` | tool-result texts as Python constants |

Outside `src/`: `templates/*.yaml` (coworkers), `evals/` (runner, demo), `plugin-patch/` (our Agents plugin patch), `tests/`.

## Commands (project root)
Run the checks **once, at the end of a task**, not after each edit:
```sh
uv sync
uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest -q   # ~2 min; needs the stack and Langfuse up
```
- `uv add <pkg>` for a dependency. If your shell has `VIRTUAL_ENV` set, uv warns and ignores it (`unset VIRTUAL_ENV`).
- Knowledge CLI: `uv run python -m foo_coworkers.knowledge crawl --full|--incremental`, `search "<q>" --as lee.kowalski`, `conflicts "<topic>" --as ...`, `who-owns billing --as ada.ali`.
- Tests: `tests/knowledge` crawls once into a throwaway database per session (~50 s) and shares that index (a test that mutates it, like `test_crawl.py`, can shift close rankings later). Every other test uses one scratch database per run, truncated before each test (`tests/conftest.py` `sessions` fixture). Tests send no traces but read prompts from Langfuse.

## Running the stack
Our code runs in Compose (`app`, `worker`, plus one-shot `setup` and `register`). From nothing: `scripts/bootstrap.sh`. Day to day:
```sh
docker compose -f docker-compose.langfuse.yml up -d --wait     # Langfuse first (prompts live there)
docker compose -p takehome up -d --wait                        # setup: prompts db plugin coworkers; register: mcp webhooks
docker compose -p takehome exec worker python -m foo_coworkers.knowledge crawl --full   # ~1-2 min, after reset-db
uv run python -m evals.demo                                    # from the host
```
- After a code, template or settings change: `docker compose -p takehome up -d --wait --build`. After provisioning a new coworker, `restart app` so the citation listener watches it. After a knowledge-layer change also run `crawl --incremental` in the worker (rebuilds ownership evidence and signals).
- Logs: `docker compose -p takehome logs -f app worker`. Never also run a host app or worker (two listeners flag twice, two beats schedule twice).
- Mattermost reaches `app` as `http://app:8790`; it's also published on port 8790 for the demo. `/docs` lists every endpoint, the MCP servers included (`openapi.py` adds them at startup). The MCP servers answer plain JSON (`json_response=True`), so curl and Swagger can call them. Host CLIs and tests still work: Postgres and Redis are published on 127.0.0.1 and the `settings.py` defaults are localhost URLs.
- **Two URLs per system:** `*_url` (links people open, stored and cited) vs `*_api_url` (where code calls: `http://mattermost:8065`, `http://gitea:3000`, ...). Never store a link a system builds from the request (Gitea's `html_url` follows the Host header).
- `setup command` (registers `/coworker`, writes `FOO_FORM__COMMAND_TOKEN` to `.env`) runs on the host once per Mattermost database (bootstrap does it), then `up -d`.
- Redmine resolves a webhook's host when it is saved, so `setup webhooks` runs in `register`, after `app` exists.
- One-off script in the image on the live network: `docker compose -p takehome run --rm --no-deps -v /tmp/x:/x:ro setup python /x/script.py`. Scratch scripts that `import evals` need `PYTHONPATH=.`.

## Settings and secrets
- Every setting is a field in `settings.py` with its value as the default. No tuning constants in modules (weights, limits, timeouts, model names, ports). Allowed in code: regexes, SQL, protocol constants, `models.EMBEDDING_DIMENSIONS`.
- Entry points call `get_settings()` and pass the section down (`settings.knowledge`, `settings.ownership`, ...); pure functions take values as arguments.
- Override: environment > `.env` > default. `FOO_<NAME>` or `FOO_<SECTION>__<NAME>` (`FOO_KNOWLEDGE__RRF_K=70`). A missing secret stops start-up.
- **Every secret is in `.env`** at the repo root (gitignored, chmod 600; the app refuses to start if it's group/world readable), each value once. Our services read it with `env_file`; `docker-compose.langfuse.yml` interpolates only what each Langfuse container needs. Don't `source` it in a shell.
- A fresh git worktree has no `.env` or `.local/` (embedding cache): copy them from the main checkout.

## foo-db
- The `foo` database in the stack's one Postgres (`pgvector/pgvector:pg16`, also Mattermost, Gitea, Redmine), `localhost:5433`, user/password `foo`/`foopass` (`CREATEDB`, not superuser). `vector` is installed in `template1` by `postgres-init/01-databases.sql`. `psql`: `docker exec -it takehome-postgres-1 psql -U foo -d foo`.
- Schemas `knowledge`, `audit`, `coworkers`, `sync`, `security`. Change a model, then `setup reset-db` and `crawl --full`. No migrations.
- Use the ORM or Core (`insert(Model)` with a list of dicts for bulk; such rows can't hold SQL expressions like `func.now()`). `db.session_scope(sessions)` commits or rolls back. Audit rows, rate counts, the registry and the classifier cache use their own short sessions so they survive a failed tool call.

## Sync and Celery
- `/hooks/{source}` verifies and queues one `foo.sync_item` per item; the Mattermost listener (app lifespan) queues the same. Beat: `foo.mm_catch_up` (60 s), incremental crawl (3 h), full crawl (28 d).
- A task takes a per-item advisory lock, then `store.DERIVED_LOCK` for links and ownership (the crawl takes it too). Temporary errors (network, 5xx, 429) retry with backoff.
- Failed tasks: Flower at http://127.0.0.1:5555 (basic auth `FLOWER_BASIC_AUTH`), in memory only; tracebacks in `logs worker`.
- Pass `request.headers` (case-insensitive), not `dict(request.headers)`, to webhook verifiers.

## Coworkers
- `templates/<name>.yaml`, file name = agent username. Instructions are the Langfuse prompt `coworkers/<name>`. Tool grants are keyed by the server's base URL (`http://app:8790/knowledge/mcp`). Channel names (globs allowed) must exist. The LLM is `settings.coworkers.service`/`.model` unless the template sets `model:`. `routing:` is the line `find_coworker` shows; `base_only: true` makes it a `/coworker` starting point with no agent.
- `/coworker`-made coworkers live in `coworkers.form_templates` (picks + ticked `capabilities`) and are provisioned with the file templates; their tools are the base's minus the writes not ticked (`form.CAPABILITIES`).
- `/coworker pause|resume <name>` (owner or system admin) sets `coworkers.coworkers.paused_by` to the caller's username (resume clears it to NULL) and re-provisions: paused = `disableTools` + the `coworkers/paused` prompt (`name`, `owner`, `paused_by`) as its whole instructions; `provision` reads the column, so it keeps it.
- `/coworker` from **Blank** (`templates/blank.yaml`, `base_only`, every tool) needs the owner's instructions; any form coworker's instructions are its base's + `coworkers/team-instructions` + the owner's text (`form_templates.instructions`), and a Blank one's routing is the owner's first sentence. Dialog limits: label 24, help text 150, textarea 3000 characters (`texts.LABEL_MAX`, `HELP_MAX`).
- `provision` needs foo-db and the plugin's LLM service `OpenAI` (see `mattermost-agents`). Re-run it after changing instructions.

## Langfuse: prompts, traces, evals
- **Prompts:** `coworkers/<name>`, `mcp/<server>/instructions`, `mcp/<server>/<tool>`, `security/classifier`. Code reads label `production` via `prompts.text` / `prompts.chat_prompt`; a missing prompt is an error. `setup prompts` creates only missing ones from `llm_prompts/` and never overwrites, so after editing in Langfuse copy the text back to the seed. After a change: coworker instructions need `provision`; MCP descriptions and the classifier need an app and worker restart. Deleting with the SDK needs the `/` URL-encoded (`"evals%2Fjudge"`).
- **Traces:** only the agent's path (tool calls, retrieval, guardrails, LLM calls, evals), never pipeline work. `with tracing.span("verb-noun", ctx=ctx, as_type="tool", input=...) as s: s.update(output=...)`; set `model`, `usage_details` and `prompt` via `s.update` (passing them to `span()` breaks mypy). Everything is masked for credentials. One trace per turn: the plugin sends `traceparent` in `_meta` and fastmcp continues it, so no other span may be current (that's why `app.py` disables FastAPI's own telemetry). Check a turn: list observations with `isRootObservation=true`; expect only `agent run`.
- Langfuse v4 reads: `GET /api/public/v2/observations?traceId=...&fields=core,basic,io,metadata` (Basic auth public:secret); v1 `/traces` errors. The Langfuse MCP (`mcp__langfuse__*`) is registered against the local instance only.
- **Evals:** `uv run python -m evals run [--live]`. Cases are in git (`evals/datasets.json`, loaded by `setup evals`; edit there and re-run it, ids upsert) as Langfuse datasets `knowledge`, `ownership`, `agent`; item `input` is what the task gets, `expected_output` what the check compares; change cases in the JSON, not the UI. Each run is one experiment per dataset; our check is the `pass` score. The rubric is graded by the Langfuse evaluator `judge`: a **decision-model evaluator on Jev** (provider `typesafe`, model `jev-latest`; one Choice question with `pass`/`fail`, a CATEGORICAL score, probabilities and confidence in score metadata under `typesafe`; variables `question` ← input `$.question`, `answer` ← output, `rubric` ← expected_output `$.rubric`) through the rule "judge agent experiments", filtered on the agent dataset's id (recreating the dataset breaks it) **and** `isExperimentItemRootSpan = true` (without it the judge also grades every child span: one score per case, not several). Item ids are `<dataset>.<case>` (ids are unique per project; `parental-leave` is in two datasets). `setup evals` creates all of it (`evals/judge.json`): the public API takes the evaluator and rule, but not the TypeSafe connection, so it logs in to the web app as `LANGFUSE_INIT_USER_*` and calls `POST /api/trpc/llmApiKey.create` with `JEV_API_KEY`; scores can't be read over the API in v4 events-only mode (read ClickHouse `scores`). Rubrics must name the expected link and facts. The CLI cuts details at 150 chars; read the experiment, or `from evals.chat import ask`.
- **A/B a knowledge change:** `git worktree add /tmp/foo-before HEAD`, copy `.env` (chmod 600) and `.local/fastembed`, `create database foo_before` (as `foo`), then in the worktree `FOO_DB_URL=postgresql+psycopg://foo:foopass@localhost:5433/foo_before uv run python -m foo_coworkers.setup db` + `knowledge crawl --full` + `evals run`. Same Langfuse datasets, old code, live index untouched. Remove the worktree and drop the database after.
- **Demo:** `uv run python -m evals.demo [N ...]`. Scenarios 7–9 change real data and undo it; 7 refuses to start unless BookStack page 6 says "20 weeks fully paid" (if a run dies mid-way, restore it by hand).

## Ports
App `app:8790` (localhost:8790 from the host) · Flower 127.0.0.1:5555 · Postgres 5433 · Redis 6379 · Langfuse 3001 · OTel collector 4317 · Mattermost 8065 · Gitea 3000 · BookStack 6875 · Redmine 3080.

## Rules
- Stack: async FastAPI, fastmcp, SQLAlchemy 2 ORM, `Depends`, Celery on Redis. No fallbacks, no backward compatibility; missing trusted context → refuse.
- Ruff selects `E F I B UP SIM PLC0415 N C90 RET PIE`, `max-complexity = 8`; mypy strict.
- Style: clear names (no single letters, no `row[4]`), imports at the top, settings in `settings.py`, prompts in `llm_prompts/` and tool texts in `texts.py`/`messages.py`, docstrings only when they add something, lookup tables or one function per case instead of `if/elif` chains.
- Commits: plain messages, **no Claude attribution**. Never commit `.env` or `.local/`.
