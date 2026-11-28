---
name: dev-workflow
description: How to set up, lint, type-check, test and run our Python code (src/foo_coworkers) and our database foo-db: uv commands, migrations, settings and secrets, ports, repo layout, ownership of directories across workstreams, and commit rules. Use before writing, running or committing any product code in this project.
---

# Dev workflow

## Layout
| Path | What | Owner |
|---|---|---|
| `src/foo_coworkers/contracts.py` | shared types and Protocols | **lead only** |
| `src/foo_coworkers/settings.py`, `settings.yaml` | every setting: types and sections in `settings.py`, values in `settings.yaml` (D-54) | lead + each WS's own section |
| `src/foo_coworkers/db.py` | foo-db connection, named-row queries (`fetch_rows`, `fetch_values`, `fetch_value`), migrations runner | lead |
| `src/foo_coworkers/prompts.py`, `prompts/` | every text a model reads (D-54): `mcp/<server>.yaml`, `messages.yaml`, `coworkers/<name>.md`, `evals/judge*.md` | the owner of the code that uses it |
| `src/foo_coworkers/knowledge/`, `migrations/1xx_*`, `tests/knowledge/` | knowledge layer | WS-1 |
| `src/foo_coworkers/mcp/`, `migrations/2xx_*`, `tests/mcp/`, `scripts/register_mcp.py` | MCP servers | WS-2 |
| `src/foo_coworkers/sync/`, `migrations/4xx_*`, `tests/sync/`, `scripts/register_webhooks.py`, `prompts/knowledge.yaml` | event-driven sync (D-57) and the knowledge layer's data-built texts (D-55) | WS-6 |
| `src/foo_coworkers/security/`, `src/foo_coworkers/mcp/guard.py`, `prompts/security/`, `migrations/5xx_*`, `tests/security/` | security layer: rate limits, citation check, injection and sensitive-data screening (schema `security`) | WS-7 |
| `src/foo_coworkers/coworkers/`, `src/foo_coworkers/observability/`, `templates/`, `evals/`, `migrations/3xx_*`, `tests/coworkers/`, `docker-compose.langfuse.yml` | coworkers, scheduler, Langfuse, evals | WS-3 |

## Commands (from the project root)
Run the checks (format, ruff, mypy, pytest) **once, at the end of a task**, not after each edit. Use `pytest -q`.
```sh
uv sync                                  # Python 3.12 venv in .venv (pinned by .python-version)
uv run ruff format . && uv run ruff check .
uv run mypy                              # strict, src + tests
uv run pytest                            # tests/test_db.py needs foo-db running
uv run python -m foo_coworkers.db migrate
docker compose -p takehome up -d --wait foo-db
docker exec -it takehome-foo-db-1 psql -U foo -d foo
```
- **Knowledge layer (WS-1):** `uv run python -m foo_coworkers.knowledge crawl --full` (~2 min first time, ~1 min after: unchanged items aren't re-embedded) or `--incremental` (~15s). Try it: `... search "<q>" --as lee.kowalski`, `... conflicts "<topic>" --as ...`, `... who-owns billing --as ada.ali`. `tests/knowledge` runs one real full crawl into a throwaway database per session (~2.5 min); it needs the stack up.

- Ownership evidence and signals are derived at the end of a crawl. After changing `ownership.py` or `signals.py` (or their settings), the shared index only shows the change after a crawl (or `ownership.rebuild(conn, now, settings.ownership)` / `signals.refresh(conn, now, settings.knowledge)`); `tests/knowledge` always crawls fresh, so it sees it at once. Search, conflicts and claim sorting run at query time and need nothing.
- In a worktree agent, some compound shell commands (heredocs piped into an interpreter, shell functions) may be refused by the isolation check: run plain commands, and write scratch scripts with the Write tool.
- If your shell has `VIRTUAL_ENV` set (pyenv), uv prints a warning and ignores it; harmless. `unset VIRTUAL_ENV` silences it.
- New dependency: `uv add <pkg>` (or `uv add --dev`). Mention it in your report; the lead re-locks `uv.lock` on merge.

## Settings and secrets (D-54)
- **Every setting lives in `src/foo_coworkers/settings.py`** (names, types, sections) **with its value in `settings.yaml`** at the repo root (committed, no secrets). No tuning constants in modules: a number or name someone might change (weights, limits, timeouts, model names, ports, the denylist) goes in `settings.yaml` with a comment. What stays in code: regexes, SQL, protocol constants (`MCP_SECRET_HEADER`, `META_PREFIX`, the APIs' page-size limits in `knowledge/clients.py`) and `embed.DIMENSIONS` (tied to a migration; `Embedder` refuses a model of another size at start-up).
- Sections: top level (URLs, admin usernames, `db_url`, secrets), `knowledge` (embedding, chunking, ranking, conflicts), `ownership` (weights, half-life, factors), `mcp` (hosts, ports, timeouts), `coworkers` (templates dir, scheduler poll), `evals` (judge model, chat polling, report widths), `denylist` (D-05; provenance in the comments).
- Code calls `get_settings()` at entry points (`main()`, `build()`, CLIs) and passes the section down: `PgKnowledgeIndex(..., settings.knowledge)`, `PgOwnershipGraph(conn, settings.ownership)`, `crawl(..., settings, full=...)`, `templates.load_all(settings.coworkers.templates_dir)`. Pure functions take the values they need as arguments.
- Secrets come from `.env` (`OPENAI_API_KEY`) and **`.local/settings.env`** (gitignored; admin passwords, BookStack token, Redmine admin API key, `FOO_MCP_SHARED_SECRET`, Langfuse keys, `FOO_MM_USER_PASSWORD`); nothing else belongs there.
- Priority: environment > `.env` / `.local/settings.env` > `settings.yaml`. Override one value with `FOO_<NAME>` (top level) or `FOO_<SECTION>__<NAME>` (`FOO_KNOWLEDGE__RRF_K=70`, `FOO_MCP__KNOWLEDGE_PORT=8792` for a test server). A misspelt key in a section of `settings.yaml` is an error; a value missing from every source stops start-up.
- A fresh git worktree has **no `.local/` or `.env`**: copy them from the main checkout (`cp -R ../../.local ../../.env .` or the absolute path of the main repo).
- Redmine admin API key: created on first read of `GET /my/account.json` as admin (there was none in the seed).

## foo-db (D-29)
- `pgvector/pgvector:pg16`, `localhost:5433`, db/user/password `foo`/`foo`/`foopass`, volume `foodb`. Resetting our data alone: `docker compose -p takehome rm -sf foo-db && docker volume rm takehome_foodb` (never `down -v`, which wipes the customer's systems too).
- Schemas: `knowledge` (`1xx`), `audit` (`2xx`), `coworkers` (`3xx`), `sync` (`4xx`), `security` (`5xx`). Each stream's first migration creates its schema. `000_extensions.sql` enables `vector`.
- Migrations: plain SQL, `migrations/NNN_name.sql`, run in name order, one transaction each, recorded in `public.schema_migrations`, never re-run. Full dev mode: edit a migration in place when that's simpler, then reset foo-db (above), `migrate` and `crawl --full`. No compatibility migrations.
- Tests that need a database: the `scratch_db` fixture in `tests/conftest.py` (a throwaway database, dropped afterwards); `tests/coworkers` adds `db` (migrated).

## Event-driven sync (WS-6, D-57)
```sh
uv run python scripts/register_webhooks.py           # Gitea, BookStack, Redmine hooks -> :8800 (idempotent; --remove)
uv run python -m foo_coworkers.sync serve            # webhook receiver on 127.0.0.1:8800
uv run python -m foo_coworkers.sync worker           # applies pending events (loads the embedding model)
uv run python -m foo_coworkers.sync listen           # Mattermost websocket + catch-up every 60s
uv run python -m foo_coworkers.sync replay           # failed events back to pending
```
- Needs migration `400_sync.sql` and the `FOO_SYNC__*` secrets in `.local/settings.env` (`GITEA_SECRET`, `REDMINE_SECRET`, `BOOKSTACK_SECRET`, `BOOKSTACK_ADMIN_PASSWORD`, `REDMINE_ADMIN_PASSWORD`); every program's `get_settings()` fails without them.
- The queue: `select source, item_type, item_id, status, attempts, last_error from sync.events order by id desc limit 20;`.
- Only one worker is needed; several are safe (per-item advisory lock). The worker reloads connectors (users, roles, projects, channels) per batch, so a BookStack event takes ~5s.
- Changing a text in `prompts/knowledge.yaml` that is stored (evidence `detail`, stale reasons) shows after the next crawl or sync batch.

## Coworkers, scheduler, evals (WS-3)
```sh
uv run python -m foo_coworkers.coworkers provision   # create/update the agents from templates/*.yaml (idempotent)
uv run python -m foo_coworkers.coworkers scheduler [--once]   # post due scheduled reports (loop, or once)
uv run python -m evals run [--live]                  # datasets in evals/datasets, against the real index; --live chats with the agents
uv run python -m evals.demo [N]                      # the end-to-end demo: 6 scenarios as lee/ada, DMs + #help-it
```

## Full stack for the demo (order matters)
```sh
docker compose -p takehome up -d --wait
uv run python -m foo_coworkers.db migrate
uv run python -m foo_coworkers.knowledge crawl --full          # ~2 min first time
uv run python -m foo_coworkers.mcp.knowledge_server &          # :8790 (loads the embedding model)
uv run python -m foo_coworkers.mcp.redmine_server &            # :8791
uv run python scripts/register_mcp.py
uv run python -m foo_coworkers.coworkers provision
docker compose -f docker-compose.langfuse.yml up -d --wait     # optional: traces at :3001
uv run python -m evals.demo
```
- Re-posting this week's scheduler report: delete its row in `coworkers.scheduled_runs` first (the run key stops repeats by design).
- Templates: `templates/<name>.yaml`, file name = agent username; the agent's instructions are in `prompts/coworkers/<name>.md` (`instructions_file:` in the template). Tool grants are keyed by the MCP server's **base URL** as registered in the plugin (`http://host.docker.internal:8790/mcp`). Channel names (globs allowed) must match a real channel or `provision` fails.
- `provision` needs foo-db migrated (`coworkers` schema) and the scheduler's target channel to exist (`ws3-scheduler-test`, team `foo`).
- Evals run against the real knowledge layer (`foo_coworkers.knowledge.build`), so they need a crawled index; live evals log in as seeded employees with `FOO_MM_USER_PASSWORD`.
- Tests that touch tracing use the `spans` fixture in `tests/coworkers/conftest.py`, so they never call Langfuse.
- `--live` also runs the LLM judge (`evals/judge.py`, `gpt-5.4-mini`, `OPENAI_API_KEY`, D-53): every agent case needs a `rubric`, and passes only if the substring checks and the judge both pass. Write rubrics that name the expected link and facts; a vague rubric lets the judge pass weak answers. Substring checks treat `’` as `'` (the models write "can’t").
- After editing a coworker's instructions (`prompts/coworkers/<name>.md`), re-run `provision` before a live eval; the plugin uses what was last provisioned.
- Scratch scripts outside the repo that `import evals` need `PYTHONPATH=.` (only `src/` is installed).
- `evals run` prints each case's detail cut to 150 characters, so a live failure doesn't show the whole reply. Read it in Langfuse, or ask again: `from evals.chat import ask; ask(user, coworker, question)` (and `evals.judge.judge(question, reply, rubric)`).
- **After merging a knowledge-layer change (lead):** run `crawl --incremental` (rebuilds derived signals and ownership evidence), kill and restart both MCP servers from the main checkout (`nohup uv run python -m foo_coworkers.mcp.knowledge_server > .local/mcp_knowledge.log 2>&1 &`, the same for `redmine_server` → `.local/mcp_redmine.log`), then `register_mcp.py` and `provision`. The servers load the knowledge code once at start.
- **Long-running processes after round 3b (all from the main checkout, logs in `.local/`):** the two MCP servers, `sync serve` / `sync worker` / `sync listen` (→ `sync_<cmd>.log`) and `security listen` (→ `security_listen.log`). None survive a reboot. Stop the security listener with Ctrl-C or SIGTERM (not `kill -9`), or its per-bot tokens stay live.
- **Merging two streams that both add a dependency:** keep one pin in `pyproject.toml`, take either `uv.lock`, then `uv lock && uv sync`. Check for semantic conflicts with `mypy` (3b: WS-6 added a required `KnowledgeTools` argument that WS-7's new tests didn't pass).
- **Known intermittent failure:** `tests/knowledge/test_traps.py::test_search_flags_the_stale_runbook_and_its_chat_disputes` failed once in a full run (a `team-eng-billing` chat thread outranked "Runbook: identity") and passed alone; the margin on the shared index is thin (0.0282 vs 0.0270). Not root-caused; re-run the file alone before chasing it.

## Langfuse (D-23, D-41)
```sh
docker compose -f docker-compose.langfuse.yml up -d --wait     # own project "langfuse"; UI http://localhost:3001
```
- Secrets: `.local/langfuse.env` (server side; every Langfuse service reads it, login `LANGFUSE_INIT_USER_EMAIL`/`_PASSWORD`) and `FOO_LANGFUSE_PUBLIC_KEY`/`FOO_LANGFUSE_SECRET_KEY` in `.local/settings.env` (must equal `LANGFUSE_INIT_PROJECT_PUBLIC_KEY`/`_SECRET_KEY`; the project is created on first start from these). `LANGFUSE_OTLP_AUTH` = base64 of `public:secret`, for the collector. To regenerate, make new random values for both files together, then `docker compose -f docker-compose.langfuse.yml down -v` (Langfuse's data only) and `up` again.
- Our code: `from foo_coworkers.observability import tracing`; `with tracing.span("name", ctx=ctx, as_type="tool", input=...) as s: s.update(output=...)`; CLIs call `tracing.flush()`.
- The Agents plugin: `telemetryOutput: "otlp"`, `openTelemetryEndpoint: "host.docker.internal:4317"` (the collector). See the `mattermost-agents` skill.
- Langfuse v4 is "events only": `GET /api/public/traces` and `/observations` answer with an error; read with `GET /api/public/v2/observations?traceId=...&fields=core,basic,io,metadata` (Basic auth public:secret). Scores have no v2 read endpoint; check them in the UI or ClickHouse.
- The web image has no wget/curl/hostname and Next.js listens on `$HOSTNAME` only, hence the node `fetch` healthcheck.

## Ports
MCP servers 8790–8799 (lead 8790–8791, sub-agents 8792–8799) · Langfuse UI 3001 · OTel collector gRPC 4317 (Langfuse project) · foo-db 5433 · Mattermost 8065 · Gitea 3000 · BookStack 6875 · Redmine 3080.

## MCP SDK
`mcp>=2.3,<3`: `from mcp.server.mcpserver import MCPServer, Context` (2.x renamed FastMCP). See the `mcp-servers` skill.

## Rules
- Simple, verified code (CLAUDE.md, D-26): no fallbacks, no backward compatibility, missing trusted context → refuse.
- `ruff` + `mypy` + `pytest` clean before committing (one pass at the end, not per edit). Ruff selects `E F I B UP SIM PLC0415 N C90 RET PIE` with `max-complexity = 8`: imports at the top only (no `# noqa` for imports), PEP 8 names (exceptions end in `Error`), short functions.
- The user's code style rules (round 3a): clear names (no single letters, no `row[4]`: query with `db.fetch_rows(conn, <dataclass>, ...)` or `fetch_values`), every setting in `settings.py`/`settings.yaml`, no prompt text in Python (put it in `prompts/`), lookup tables or one function per case instead of `if/elif` chains on a type.
- Commits: plain messages. **No Claude attribution of any kind** (no `Co-Authored-By`, no "Generated with").
- Never commit `.local/` or `.env`.
