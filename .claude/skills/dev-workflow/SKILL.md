---
name: dev-workflow
description: How to set up, lint, type-check, test and run our Python code (src/foo_coworkers: async FastAPI app, Celery worker, SQLAlchemy models) and our database foo-db: uv commands, the schema, settings and secrets, ports, repo layout, ownership of directories across workstreams, and commit rules. Use before writing, running or committing any product code in this project.
---

# Dev workflow

## Layout
| Path | What | Owner |
|---|---|---|
| `src/foo_coworkers/contracts.py` | shared types and Protocols | **lead only** |
| `src/foo_coworkers/settings.py`, `settings.yaml` | every setting: types and sections in `settings.py`, values in `settings.yaml` (D-54) | lead + each WS's own section |
| `src/foo_coworkers/models.py`, `db.py` | every table as a SQLAlchemy model (the models are the schema, D-64); engine, `sessions()`, `session_scope()`, `create`/`reset` | lead |
| `src/foo_coworkers/app.py`, `tasks.py`, `celery_app.py`, `services.py`, `mcp/deps.py` | the FastAPI app, the Celery tasks and beat schedule, what each process opens once, the tool dependencies | lead |
| `src/foo_coworkers/prompts.py`, `prompts/` | the loader for the LLM prompts in Langfuse (D-75; seeds in `src/foo_coworkers/llm_prompts/`) and the tool-result texts in `prompts/` (D-54): `messages.yaml`, `knowledge.yaml`, `security/messages.yaml`, `coworkers/form.yaml` | the owner of the code that uses it |
| `src/foo_coworkers/knowledge/`, `tests/knowledge/` | knowledge layer | WS-1 |
| `src/foo_coworkers/mcp/`, `tests/mcp/`, `scripts/register_mcp.py` | MCP servers | WS-2 |
| `src/foo_coworkers/sync/`, `tests/sync/`, `scripts/register_webhooks.py`, `prompts/knowledge.yaml` | event-driven sync (D-57) and the knowledge layer's data-built texts (D-55) | WS-6 |
| `src/foo_coworkers/security/`, `src/foo_coworkers/mcp/guard.py`, `prompts/security/`, `tests/security/` | security layer: rate limits, citation check, injection and sensitive-data screening (schema `security`) | WS-7 |
| `src/foo_coworkers/coworkers/`, `src/foo_coworkers/observability/`, `templates/`, `evals/`, `tests/coworkers/`, `docker-compose.langfuse.yml` | coworkers, scheduler, Langfuse, evals | WS-3 |

## Commands (from the project root)
Run the checks (format, ruff, mypy, pytest) **once, at the end of a task**, not after each edit. Use `pytest -q`.
```sh
uv sync                                  # Python 3.12 venv in .venv (pinned by .python-version)
uv run ruff format . && uv run ruff check .
uv run mypy                              # strict, src + tests
uv run pytest                            # tests/test_db.py needs foo-db running
docker compose -p takehome up -d --wait foo-db redis
uv run python -m foo_coworkers.db create   # or `reset`: drop our schemas and create them again
docker exec -it takehome-foo-db-1 psql -U foo -d foo
```
- **Knowledge layer (WS-1):** `uv run python -m foo_coworkers.knowledge crawl --full` (~2 min first time, ~1 min after: unchanged items aren't re-embedded) or `--incremental` (~15s). Try it: `... search "<q>" --as lee.kowalski`, `... conflicts "<topic>" --as ...`, `... who-owns billing --as ada.ali`. `tests/knowledge` runs one real full crawl into a throwaway database per session (~2.5 min); it needs the stack up.

- Ownership evidence and signals are derived at the end of a crawl. After changing `ownership.py` or `signals.py` (or their settings), the shared index only shows the change after a crawl (or `ownership.rebuild(conn, now, settings.ownership)` / `signals.refresh(conn, now, settings.knowledge)`); `tests/knowledge` always crawls fresh, so it sees it at once. Search, conflicts and claim sorting run at query time and need nothing.
- In a worktree agent, some compound shell commands (heredocs piped into an interpreter, shell functions) may be refused by the isolation check: run plain commands, and write scratch scripts with the Write tool.
- If your shell has `VIRTUAL_ENV` set (pyenv), uv prints a warning and ignores it; harmless. `unset VIRTUAL_ENV` silences it.
- New dependency: `uv add <pkg>` (or `uv add --dev`). Mention it in your report; the lead re-locks `uv.lock` on merge.

## Settings and secrets (D-54)
- **Every setting lives in `src/foo_coworkers/settings.py`** (names, types, sections) **with its value in `settings.yaml`** at the repo root (committed, no secrets). No tuning constants in modules: a number or name someone might change (weights, limits, timeouts, model names, ports, the denylist) goes in `settings.yaml` with a comment. What stays in code: regexes, SQL, protocol constants (`MCP_SECRET_HEADER`, `META_PREFIX`, the APIs' page-size limits in `knowledge/clients.py`) and `models.EMBEDDING_DIMENSIONS` (the vector column width; `Embedder` refuses a model of another size at start-up).
- Sections: top level (URLs, admin usernames, `db_url`, secrets), `knowledge` (embedding, chunking, ranking, conflicts), `ownership` (weights, half-life, factors), `mcp` (hosts, ports, timeouts), `coworkers` (templates dir, scheduler poll), `evals` (judge model, chat polling, report widths), `denylist` (D-05; provenance in the comments).
- Code calls `get_settings()` at entry points (`main()`, `build()`, CLIs) and passes the section down: `PgKnowledgeIndex(..., settings.knowledge)`, `PgOwnershipGraph(conn, settings.ownership)`, `crawl(..., settings, full=...)`, `templates.load_all(settings.coworkers.templates_dir)`. Pure functions take the values they need as arguments.
- **Every secret is in one file, `.env`** at the repo root (gitignored, chmod 600, D-70): `OPENAI_API_KEY`; ours as `FOO_*` (admin passwords, BookStack token, Redmine admin API key, `FOO_MCP_SHARED_SECRET`, webhook secrets, Langfuse project keys, `FOO_MM_USER_PASSWORD`); `FLOWER_BASIC_AUTH`; Langfuse's server secrets. `settings.py`, our Compose services (`env_file`), `docker-compose.langfuse.yml` and the skill scripts all read it. Nothing that isn't a secret belongs there. A value with a space is fine for Compose and pydantic, but don't `source` the file in a shell.
- Priority: environment > `.env` > `settings.yaml`. Override one value with `FOO_<NAME>` (top level) or `FOO_<SECTION>__<NAME>` (`FOO_KNOWLEDGE__RRF_K=70`, `FOO_MCP__KNOWLEDGE_PORT=8792` for a test server). A misspelt key in a section of `settings.yaml` is an error; a value missing from every source stops start-up.
- A fresh git worktree has **no `.env` or `.local/`** (the embedding cache, snapshots): copy them from the main checkout (`cp -R ../../.local ../../.env .` or the absolute path of the main repo).
- Redmine admin API key: created on first read of `GET /my/account.json` as admin (there was none in the seed).

## foo-db (D-29)
- `pgvector/pgvector:pg16`, `localhost:5433`, db/user/password `foo`/`foo`/`foopass`, volume `foodb`. `db_url` is a SQLAlchemy URL (`postgresql+psycopg://...`); plain psycopg needs the `+psycopg` stripped (`tests/conftest.py` `plain_url`).
- Schemas: `knowledge`, `audit`, `coworkers`, `sync` (only `cursors`), `security`. **The models in `models.py` are the schema:** `db create` makes the extension, the schemas and the tables; change a model, then `db reset` and `crawl --full` (full dev mode, no migrations).
- Queries use the ORM or SQLAlchemy Core (`select(Document)...`, `insert(...).on_conflict_do_update`); bulk inserts pass a list of dicts to `session.execute(insert(Model), rows)`. A list-of-dicts insert can't hold SQL expressions (`func.now()` → psycopg "cannot adapt"); pass Python values.
- Sessions: `db.session_scope(sessions)` commits or rolls back. Audit rows, rate counts, returned links, the registry and the classifier cache use their **own short sessions** (`Sessions` factory), so they survive a tool call that fails.
- Tests that need a database: the `sessions` fixture in `tests/conftest.py` (a throwaway database with the schema created, dropped afterwards); `scratch_database()` for a bare one.

## Event-driven sync and Celery (D-57, D-64)
```sh
uv run python scripts/register_webhooks.py    # Gitea, BookStack, Redmine hooks -> app :8790/hooks/<source> (idempotent; --remove)
docker compose -p takehome logs -f worker      # the Celery worker with beat runs in Compose (D-68)
```
- The app's `/hooks/{source}` verifies and queues one `foo.sync_item` task per item (by name, `sync/queue.py`); the Mattermost listener runs in the app's lifespan and queues the same tasks; beat runs `foo.mm_catch_up` (60s), `foo.run_scheduler` (60s), `foo.crawl` incremental (3h) and full (28 days).
- A task takes a per-item advisory lock, then the derived rewrite (links, ownership evidence) under one global lock (`store.DERIVED_LOCK`), which the crawl also takes.
- **Failed or retried tasks: Flower** (D-69), http://127.0.0.1:5555, basic auth `FLOWER_BASIC_AUTH` in `.env`. API: `curl -u "$(grep ^FLOWER_BASIC_AUTH= .env | cut -d= -f2-)" 'http://127.0.0.1:5555/api/tasks?state=FAILURE'`. History is in Flower's memory only (a restart forgets it); the full traceback is also in `docker compose -p takehome logs worker`.
- Each worker process keeps one event loop and one `Services` (`tasks.WorkerRuntime`); connectors are new per task. Temporary errors (network, 5xx, 429) retry with exponential backoff; others fail the task (see `docker compose -p takehome logs worker`). There is no queue table any more.
- On macOS Celery uses a spawn pool; each child loads the embedding model on its first task.
- Starlette lower-cases header names in `dict(request.headers)`: pass `request.headers` (case-insensitive) to the webhook verifiers.

## Coworkers, scheduler, evals (WS-3)
```sh
uv run python -m foo_coworkers.coworkers provision   # create/update the agents from templates/*.yaml (idempotent)
uv run python -m foo_coworkers.coworkers scheduler --once     # post due scheduled reports now (beat runs it every minute)
uv run python -m evals run [--live]                  # Langfuse experiments over the Langfuse datasets (D-74); --live chats with the agents
uv run python -m evals.demo [N ...]                  # the end-to-end demo: 6 questions as lee/ada, then 7 live sync, 8 injection, 9 citation flag (D-65)
```

## Full stack for the demo (order matters)
```sh
docker compose -p takehome up -d --wait          # everything, ours included (D-68): setup -> app, worker -> register
docker compose -p takehome exec worker python -m foo_coworkers.knowledge crawl --full   # first time only, ~2 min
docker compose -p takehome logs register         # wait for "error=None" on both servers
docker compose -f docker-compose.langfuse.yml up -d --wait     # optional: traces at :3001
uv run python -m evals.demo                      # from the host
```
- **Our code runs in containers (D-68).** After a code, prompt, template or settings change: `docker compose -p takehome build && docker compose -p takehome up -d --wait` (setup re-runs `db create` + `provision`, register re-runs both registrations). Logs: `docker compose -p takehome logs -f app worker`. `app` and `worker` publish no port; `/health` from inside: `docker compose -p takehome exec worker python -c "import urllib.request; print(urllib.request.urlopen('http://app:8790/health').read())"`. Don't also start a host app or worker: two citation listeners would flag twice, two beats schedule twice.
- **Two URLs per system:** `*_url` (links people open, stored and cited) vs `*_api_url` (where our code calls; Compose sets the service names: `http://mattermost:8065`, `http://gitea:3000`, `http://wiki`, `http://redmine:3000`). New code that calls a system uses `*_api_url`; code that builds a link uses `*_url`.
- **Redmine resolves a webhook's host when it is saved** ("URL is invalid" on a 200 re-render of the form): register webhooks only once the `app` container exists, which is why `register_webhooks.py` runs in `register`, not `setup`.
- One-off scripts in the image against the live network, without starting dependencies: `docker compose -p takehome run --rm --no-deps -v /tmp/x:/x:ro setup python /x/script.py`.
- Host CLIs (`knowledge search`, tests, `evals`) still work: foo-db and Redis stay published on 127.0.0.1, and `settings.yaml` has the localhost URLs.
```
- Demo scenarios 7–9 change real data and undo it (D-65): 7 refuses to start unless BookStack page 6 says "20 weeks fully paid"; if a run is killed mid-way, put the page back by hand. A citation flag is a bot post in the reply's thread too: `evals.chat.wait_for_reply_post` only takes posts with the plugin's `llm_requester_user_id` prop.
- **Form-made coworkers (D-71)** live in `coworkers.form_templates`; `form.all_templates` adds them after the file templates for `provision` and the scheduler. `/coworker` needs `scripts/register_command.py` once (writes `FOO_FORM__COMMAND_TOKEN` to `.env`; then `up -d` so the containers read it). Settings section `form`.
- **Before a demo or hand-in:** `uv run python scripts/check_leftovers.py` lists test agents, foreign MCP entries, open test channels and stray bot tokens (exit 1 if any).
- Re-posting this week's scheduler report: delete its row in `coworkers.scheduled_runs` first (the run key stops repeats by design).
- Templates: `templates/<name>.yaml`, file name = agent username; the agent's instructions are the Langfuse text prompt `coworkers/<name>` (`instructions_prompt:` in the template, D-75). Tool grants are keyed by the MCP server's **base URL** as registered in the plugin (`http://app:8790/knowledge/mcp`). Channel names (globs allowed) must match a real channel or `provision` fails.
- `provision` needs foo-db created (`coworkers` schema) and the scheduler's target channel to exist (`ws3-scheduler-test`, team `foo`).
- Evals run against the real knowledge layer (`foo_coworkers.knowledge.build`), so they need a crawled index; live evals log in as seeded employees with `FOO_MM_USER_PASSWORD`.
- Tests never send traces (`tests/conftest.py` sets `FOO_TRACING__ENABLED=false`), but they do read prompts from Langfuse (D-75), so it must be up.
- **Evals are Langfuse experiments (D-74).** The cases are only in Langfuse: datasets `knowledge` (17), `ownership` (8), `agent` (10 active + 2 archived `where: channel` cases, which need a channel; the runner only DMs). Item `input` is what the task gets (`kind`/`user`/`coworker`/`query`..., `user`/`entity`, `user`/`coworker`/`question`), `expected_output` what the check compares (`expect_*`, `forbid_url`, `must_include*`, `rubric`), ids `<dataset>.<case>`. Edit cases in the Langfuse UI or with the MCP (`upsertDatasetItem`); archive rather than delete.
- Each run is one experiment per dataset named `<dataset> <UTC time>`; our deterministic check is the item evaluator `pass` (BOOLEAN). The rubric is graded by the Langfuse LLM-as-judge evaluator `judge` (`gpt-5.4-mini`, the project's `openai` LLM connection) through the evaluation rule "judge agent experiments" (observations named `experiment-item-task` whose metadata `dataset_id` is the agent dataset's id). Its `judge` score arrives in Langfuse a little after the run; the CLI's PASS/FAIL is the `pass` score only. Recreating the `agent` dataset changes its id: update the rule's filter. Write rubrics that name the expected link and facts; a vague rubric lets the judge pass weak answers. Substring checks treat `’` as `'` (the models write "can’t").
- The SDK runs the experiment in its own thread and loop; tasks are sent back to the CLI's loop (`Experiments.on_loop`) because the DB session belongs to it. `max_concurrency=1`.
- **LLM prompts live in Langfuse (D-75):** `coworkers/<name>`, `mcp/<server>/instructions`, `mcp/<server>/<tool>`, `security/classifier` (a chat prompt with `{{vars}}`; the eval judge's prompt is inside its evaluator). Code reads the `production` label (`settings.prompts`) through `prompts.text` / `prompts.chat_prompt`; a missing prompt is an error (no fallback), so Langfuse must be up for the app, the worker, `provision` and the tests. `scripts/seed_prompts.py` (also run by Compose `setup`) creates only prompts Langfuse lacks, from `foo_coworkers.llm_prompts` (`SEEDS`; Python modules, so f-strings/Jinja can build a prompt, while run-time variables stay Langfuse `{{name}}`); it never overwrites, so after a Langfuse edit the seed file is stale until you copy it back. Langfuse MCP (`mcp__langfuse__*`, same project) can list, read and version them. Deleting one with the SDK needs the `/` URL-encoded: `client.api.prompts.delete("evals%2Fjudge")` (unencoded: 404).
- When a prompt changes in Langfuse (new version, then move `production` to it): coworker instructions need `provision`; MCP descriptions and the classifier are read at start, so restart the app and worker. A new classifier prompt changes the classifier version, so cached verdicts are redone.
- After editing a coworker's instructions, re-run `provision` before a live eval; the plugin uses what was last provisioned.
- Scratch scripts outside the repo that `import evals` need `PYTHONPATH=.` (only `src/` is installed).
- `evals run` prints each case's detail cut to 150 characters, so a live failure doesn't show the whole reply. Read it in the Langfuse experiment, or ask again: `from evals.chat import ask; ask(user, coworker, question)`.
- **After a knowledge-layer change:** rebuild and `up` (above), then `docker compose -p takehome exec worker python -m foo_coworkers.knowledge crawl --incremental` (rebuilds derived signals and ownership evidence).
- **Long-running services:** `app` and `worker` in Compose, `restart: unless-stopped`. `docker compose -p takehome restart app` sends SIGTERM, so the citation listener revokes its bot tokens (grace period 30 s).
- **Merging two streams that both add a dependency:** keep one pin in `pyproject.toml`, take either `uv.lock`, then `uv lock && uv sync`. Check for semantic conflicts with `mypy` (3b: WS-6 added a required `KnowledgeTools` argument that WS-7's new tests didn't pass).
- **Known intermittent failure:** `tests/knowledge/test_traps.py::test_search_flags_the_stale_runbook_and_its_chat_disputes` failed once in a full run (a `team-eng-billing` chat thread outranked "Runbook: identity") and passed alone; the margin on the shared index is thin (0.0282 vs 0.0270). Not root-caused; re-run the file alone before chasing it.

## Langfuse (D-23, D-41, D-73)
```sh
docker compose -f docker-compose.langfuse.yml up -d --wait     # own project "langfuse"; UI http://localhost:3001
```
- Secrets, all in `.env` (D-70): the Langfuse server's (every Langfuse service reads the file; login `LANGFUSE_INIT_USER_EMAIL`/`_PASSWORD`) and `FOO_LANGFUSE_PUBLIC_KEY`/`FOO_LANGFUSE_SECRET_KEY` for our code (must equal `LANGFUSE_INIT_PROJECT_PUBLIC_KEY`/`_SECRET_KEY`; the project is created on first start from these). `LANGFUSE_OTLP_AUTH` = base64 of `public:secret`, for the collector. To regenerate, make new random values for both sets together, then `docker compose -f docker-compose.langfuse.yml down -v` (Langfuse's data only) and `up` again.
- Our code: `from foo_coworkers.observability import tracing`; `with tracing.span("verb-noun", ctx=ctx, tags=[coworker], as_type="tool", input=...) as s: s.update(output=...)`; CLIs call `tracing.flush()`. **Only the agent's path is traced** (user's rule, D-73): tool calls, retrieval, guardrails, LLM calls, evals; never pipeline work (sync, crawls, scheduler, citation check). Names are stable and verb-first (Langfuse best practice); dynamic values go in metadata or tags. A generation sets `model` with `s.update(model=..., usage_details={"input": n, "output": m})` (passing `model` to `span()` breaks the SDK's overloads under mypy). Everything sent is masked for credentials (`credentials.py`). Tests run with `FOO_TRACING__ENABLED=false` (`tests/conftest.py`). A generation links its Langfuse prompt with `s.update(prompt=...)` (same overload reason).
- One trace per turn (D-73): the plugin puts `traceparent` in `_meta`; fastmcp (`tracing.fastmcp_mode: propagation_only`) continues it. **Any other current span stops that** (fastmcp keeps a valid current span over `_meta`): FastAPI ≥0.16x ships native OTel request spans, which is why `app.py` passes `telemetry={"tracing": False}`. If our tool spans show up as their own traces with a parent id nobody exported, look for a span opened before the tool runs (`opentelemetry.trace.get_current_span()` and its `instrumentation_scope`).
- **One trace id is not one row:** Langfuse v4 lists a trace once per *app root*, and the SDK makes any span whose parent came from another process an app root unless the baggage has `langfuse_trace_id` for that trace. `tracing.span` sets it (`_joined_remote_trace`). To check, list observations with `isRootObservation=true` for the turn: expect only `agent run`.
- Langfuse MCP server (query traces, prompts, scores from Claude Code): our instance serves it at `http://localhost:3001/api/public/mcp` with `Authorization: Basic $LANGFUSE_OTLP_AUTH`; registered with `claude mcp add --scope local --transport http langfuse ...` (never the cloud URL: our keys and traces stay local, D-23). Langfuse's own agent skill: `github.com/langfuse/skills` (instrumentation checklist: run, fetch the trace, audit, fix).
- The Agents plugin: `telemetryOutput: "otlp"`, `openTelemetryEndpoint: "host.docker.internal:4317"` (the collector). See the `mattermost-agents` skill.
- Langfuse v4 is "events only": `GET /api/public/traces` and `/observations` answer with an error; read with `GET /api/public/v2/observations?traceId=...&fields=core,basic,io,metadata` (Basic auth public:secret). Scores have no v2 read endpoint; check them in the UI or ClickHouse.
- The web image has no wget/curl/hostname and Next.js listens on `$HOSTNAME` only, hence the node `fetch` healthcheck.

## Ports
Flower 127.0.0.1:5555 · The app 8790 inside the Compose network only, as `app:8790` (`/knowledge/mcp`, `/redmine/mcp`, `/hooks/<source>`, `/health`; host test copies 8792–8799) · Redis 6379 · Langfuse UI 3001 · OTel collector gRPC 4317 (Langfuse project) · foo-db 5433 · Mattermost 8065 · Gitea 3000 · BookStack 6875 · Redmine 3080.

## MCP
`fastmcp` 4.x on the `mcp` 2.x SDK. See the `mcp-servers` skill.

## Rules
- Stack and code rule (CLAUDE.md, D-64): async FastAPI, fastmcp, SQLAlchemy ORM, `Depends`, Celery on Redis; no fallbacks, no backward compatibility, missing trusted context → refuse.
- `ruff` + `mypy` + `pytest` clean before committing (one pass at the end, not per edit). Ruff selects `E F I B UP SIM PLC0415 N C90 RET PIE` with `max-complexity = 8`: imports at the top only (no `# noqa` for imports), PEP 8 names (exceptions end in `Error`), short functions.
- The user's code style rules (round 3a): clear names (no single letters, no `row[4]`: query with the ORM models), every setting in `settings.py`/`settings.yaml`, no prompt text in Python (put it in `prompts/`), lookup tables or one function per case instead of `if/elif` chains on a type.
- Commits: plain messages. **No Claude attribution of any kind** (no `Co-Authored-By`, no "Generated with").
- Never commit `.env` (every secret) or `.local/`.
