# Workstreams: first build (D-28)

The build runs as **one lead agent plus three sub-agents in parallel**, each in its own git worktree. The lead does Step 0 alone (the shared foundation), then spawns WS-1, WS-2 and WS-3, then merges their branches. Read `docs/PROGRESS.md` and the `DECISIONS.md` at-a-glance tables first.

## Step 0: lead only, before spawning (sequential)
1. **First commit:** `git rm --cached docker-compose.upgrade.yml`, check that nothing secret is staged (`.local/`, `.env` are ignored), then commit. Worktrees need a commit to branch from.
2. **Skeleton:**
   - `pyproject.toml` (uv, Python ≥ 3.12, ruff, mypy, pytest), with code in `src/foo_coworkers/` and tests in `tests/<area>/`.
   - Pick the MCP SDK major (1.x `FastMCP` vs 2.x `MCPServer`, see the `mcp-servers` skill) and pin it.
3. **Shared contracts:** `src/foo_coworkers/contracts.py`, typed dataclasses and Protocols that all three streams code against. After Step 0, **only the lead changes this file.**
   - `CallContext`:
     - Fields: `user_id`, `username`, `channel_id`, `channel_type` (D/G/P/O), `team_id`, `bot_user_id`.
     - Constructor `from_request(headers, meta)` checks the shared secret, reads `X-Mattermost-UserID` and the `com.mattermost/*` `_meta` keys, and **raises** if anything is missing or inconsistent (D-17, D-27).
   - `Principal` (str, e.g. `mm:channel:<id>`, `bookstack:role:<id>`, `redmine:project:<id>`, `gitea:repo:<owner>/<name>`, `user:<login>`, `public`).
   - `Visibility = frozenset[Principal]`.
   - `SearchHit`: source, url, title, snippet, `updated_at`, owner, visibility, staleness and conflict signals.
   - `OwnerClaim`: who, evidence, confidence.
   - `CoworkerConfig`: name, `bot_user_id`, owner, scope of sources, spaces, projects, repos and channels.
   - Protocols:
     - `KnowledgeIndex.search(query, *, ctx, scope, k)`
     - `KnowledgeIndex.conflicts(topic, *, ctx, scope)`
     - `OwnershipGraph.who_owns(entity, *, ctx)`
     - `AccessChecker.readers(ctx) -> set[user]`
     - `AccessChecker.all_can_read(readers, visibility) -> bool` (the D-18 audience rule: D = requester, P/G = members, O = whole team)
     - `CoworkerRegistry.by_bot_user_id(id) -> CoworkerConfig`
4. **`settings.py`** (pydantic-settings, env + `.local/`), plus a **`foo-db` service** in `docker-compose.yml`: `pgvector/pgvector:pg16`, host port **5433**, its own volume (D-29). Add a tiny SQL migrations runner (`migrations/NNN_*.sql`).
5. **The `dev-workflow` skill:** how to run lint, type checks and tests, and how to run each service.
6. Commit, then spawn the three agents (Agent tool, `isolation: "worktree"`), pasting each brief below as the prompt.

## Rules for every workstream
- **Own your directories only** (listed per stream). If you need a contract change, stop and ask the lead in your final report.
- **Shared live services** (Mattermost, the plugin, the four seeded systems) are used by all three:
  - Plugin config is a full-replace `PUT`: always read, modify and write straight away, change **only your own entries**, and never send a config you read earlier.
  - Don't modify the seeded data (CLAUDE.md).
- **Ports:** our MCP servers 8790–8799 (the spike stub owns 8787); Langfuse UI **3001** (Gitea has 3000); foo-db 5433.
- **DB schemas in foo-db:** WS-1 `knowledge`, WS-2 `audit`, WS-3 `coworkers`. Migrations are numbered 1xx (WS-1), 2xx (WS-2), 3xx (WS-3).
- **Simple, verified code (user rule, D-26).** The plainest code that works: short functions, no clever abstractions or frameworks, no speculative options, **no backward compatibility, no fallbacks** (missing trusted context → refuse). Only report code you've run and believe is correct. If you think something is wrong or you're unsure, say so in your report instead of working around it. Typed, tested, `ruff` + `mypy` + `pytest` clean before you report back.
- New design choices go into `docs/DECISIONS.md` as **Proposed**, with a line in `docs/TRADEOFFS.md`. Reusable gotchas go into the relevant skill. **Don't edit `docs/PROGRESS.md`** (the lead owns it), `notes.md` or `need_to_remember.md`.
- **Commits:** commit on your worktree branch with plain messages. **Never add Claude attribution** (no `Co-Authored-By`, no "Generated with"). Don't push.
- **Setup in your worktree:** copy `.local/` and `.env` from the main checkout, then `uv sync`. Read the `dev-workflow` skill.
- Final report: what you built, how to run it, test results, open questions, and contract changes you need.

---

## WS-1 Knowledge layer (the Glean part)
**Owns:** `src/foo_coworkers/knowledge/`, `migrations/1xx_*`, `tests/knowledge/`.
**Read first:** skills `foo-data-map`, `glean-reference`, `foo-env`. Decisions D-05, D-07, D-11 to D-14, D-29.
**Build:**
1. **Connectors** for BookStack, Redmine, Gitea and Mattermost: full crawl plus incremental crawl (updated-since), and the **identity crawl** (users, groups, roles, project and channel memberships → principals and memberships, D-12). Apply the restricted **denylist** at ingestion (D-05).
2. **Index:** chunk, embed with fastembed (local), store in foo-db (`knowledge` schema); hybrid search (Postgres full-text + pgvector) with ranking signals; staleness and **conflict** signals (D-14).
3. **Ownership graph** (D-13): CODEOWNERS, the service catalog, ticket assignees and chat evidence, weighted by evidence; stale catalog entries are flagged.
4. Implement `KnowledgeIndex`, `OwnershipGraph` and `AccessChecker` from `contracts.py`. Re-check access live before citing (D-07).
5. A CLI: `python -m foo_coworkers.knowledge crawl --full|--incremental`.

**Done when:** a full crawl of the seeded data works, and the tests pass for:
- the planted traps (the stale dc1 runbooks, the us-east answer, ownership conflicts);
- **permission tests** (`ada.ali` vs `lee.kowalski` never see each other's restricted content);
- the denylist (restricted channels, book and projects never indexed).

## WS-2 MCP servers and enforcement
**Owns:** `src/foo_coworkers/mcp/`, `migrations/2xx_*`, `tests/mcp/`, `scripts/register_mcp.py`.
**Read first:** skills `mcp-servers`, `mattermost-agents`, `foo-env`. Decisions D-04, D-05, D-06, D-15 to D-18, D-25, D-27.
**Build:**
1. **Server base:**
   - stateless streamable HTTP;
   - a `CallContext` per call (refuse without it);
   - coworker scope from `bot_user_id` through `CoworkerRegistry` (D-04);
   - the **audience rule** on every result (D-18);
   - the denylist (D-05);
   - an **audit log** row per tool call in `audit` (D-15);
   - write tools need a unique key so retries don't repeat them (D-06).
2. **`foo-knowledge` server** (port 8790). Tools: `search_knowledge`, `find_conflicts`, `who_owns`, `route_request` (owning team + channel), `get_document`. Results carry who can see them and their citations.
3. **Reuse checks (D-16):** does `gitea-mcp` work per user (token or `Sudo`)? Does `jztan/redmine-mcp-server` work on Redmine 7? If either fails, write thin servers for just the tools the four templates need (e.g. create a Redmine ticket = a write tool at `ask`), acting as the user (D-17).
4. **`scripts/register_mcp.py`:** idempotently registers our servers in the plugin config (shared secret header; read tools `auto_run_everywhere`, writes `ask`), then clears the tool cache and toggles the server off and on.
5. Until WS-1 merges, develop against **fakes** of `KnowledgeIndex` / `OwnershipGraph` / `AccessChecker` / `CoworkerRegistry`.

**Done when:** unit tests cover refusal without context, scope, the audience rule (D, P, O), the denylist and audit. A live call through the patched plugin (a test agent, DM and channel, as lee.kowalski) returns permission-correct results.

## WS-3 Coworkers, scheduler and observability
**Owns:** `src/foo_coworkers/coworkers/`, `src/foo_coworkers/observability/`, `templates/`, `evals/`, `migrations/3xx_*`, `tests/coworkers/`, `docker-compose.langfuse.yml`.
**Read first:** skills `mattermost-agents`, `foo-data-map`, `foo-env`. Decisions D-03, D-06, D-15, D-22 to D-24, D-28.
**Build:**
1. **Templates** (`templates/*.yaml`) for the four D-28 coworkers: instructions, tool grants, channel and user access, owner, scope. Write a **registry** (`coworkers` schema) that implements `CoworkerRegistry`.
2. **Provisioning:** `python -m foo_coworkers.coworkers provision` creates or updates the agents idempotently through the plugin API (`POST/PUT /agents`; one bot per coworker, D-03) and stores `bot_user_id` in the registry.
3. **Scheduler** for the runbook-staleness flagger (the plugin has no cron). Investigate the plugin's `activate_ai` post property, where a bot post starts an agent turn, versus the scheduler calling the knowledge layer and posting itself. Record the choice as a Proposed decision.
4. **Langfuse, self-hosted** (`docker-compose.langfuse.yml`, UI on 3001, D-23). Check whether the plugin's `openTelemetryEndpoint` sends spans Langfuse can ingest. Add a tracing helper for our Python services.
5. **Evals harness** (`evals/`, D-24): a runner plus datasets built from the seeded traps (conflicts, ownership, the repeated `#help-it` questions, bait questions). WS-1 and WS-2 add cases later.

**Done when:**
- `provision` creates the four agents;
- the scheduler posts a staleness report into a test channel;
- a coworker run shows up in Langfuse;
- `python -m evals run` executes the datasets (it can run against fakes until WS-1 and WS-2 merge).

---

## After the three report back (lead)
Merge WS-1 → WS-2 → WS-3, resolve contract changes, wire real implementations in place of fakes, run the end-to-end demo (all four coworkers as lee.kowalski and ada.ali, DM and channel), then update PROGRESS, DECISIONS and the skills.
