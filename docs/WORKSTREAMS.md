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

---

# Round 2: fix the eval findings (two sub-agents) — done 2026-11-28, results in PROGRESS.md

Round 1 (WS-1 to WS-3) is merged and wired (see `docs/PROGRESS.md`). Evals on the real index are 17/19, and the live demo exposed one more weakness. The lead spawns **WS-4 and WS-5 in parallel** (Agent tool, `isolation: "worktree"`, prompt = the brief below plus the Rules section above), then merges **WS-4 → WS-5**, re-runs `uv run python -m evals run` and `uv run python -m evals.demo`, and updates PROGRESS, DECISIONS and the skills.

The **Rules for every workstream** above still apply (own your files only, `contracts.py` is lead-only, plugin config is read-modify-write, simple verified code, no Claude attribution, don't push, don't edit PROGRESS/notes). Before you start: copy `.local/` and `.env` from the main checkout into your worktree, `unset VIRTUAL_ENV; uv sync`, read the `dev-workflow` skill. The stack, a full crawl in foo-db, both MCP servers (:8790, :8791, run from the main checkout) and Langfuse (:3001) are already running; **don't stop or restart the lead's MCP servers**. To test server changes, run your own copy on a free port in 8792–8799.

## WS-4 Knowledge-layer fixes (ranking, conflicts, ownership)
**Owns:** `src/foo_coworkers/knowledge/`, `migrations/1xx_*` (next free number), `tests/knowledge/`. Decisions D-46 to D-49, trade-offs T-46 to T-49.
**Read first:** skills `foo-data-map`, `glean-reference`, `dev-workflow`; decisions D-13, D-14, D-30 to D-34.
**Facts already established (don't re-derive):**
- `search("who approves new SaaS tools")` as lee.kowalski returns 7 near-identical Redmine tickets titled `SaaS review: new tool for <region> team` (#123, #403, #520, #644, #538, #528, #482) plus a chat thread; the canonical page `bookstack:page:32` (`/books/it/page/buying-a-new-saas-tool`, "Procurement + security review. File in the IT Helpdesk project…") is not in the top 8.
- The sessions wiki runbook (`bookstack:page:46`) says credentials are in the old vault "sessions-prod"; the repo's `foo/sessions` `docs/credentials.md` says "request access via the IT Helpdesk project". Other services' repo `docs/runbook.md` say `kubectl rollout restart` while their wiki pages say SSH to dc1. Today `conflicts()` only finds chat disputes and ownership disagreement; nothing compares wiki and repo.
- `who_owns("billing")` as **ada.ali** (no Gitea account) correctly hides CODEOWNERS and README, so the best visible claim is the stale catalog entry `team-atlas`. The live demo answer therefore leaned on a dissolved team.

**Build:**
1. **Result diversity:** near-duplicate items (same source and normalised title, or very similar title in the same container) must not fill the top k. Keep the best of each near-duplicate group (or at most 2), so the canonical page can surface. The plainest rule that works; record it as a Proposed decision.
2. **Wiki-vs-repo contradictions:** for each wiki `Runbook: <svc>` page, compare it with the same service's repo `docs/runbook.md` / `docs/credentials.md`, and surface a `Conflict` when they disagree (e.g. dc1 SSH vs `kubectl rollout restart`, old vault vs IT Helpdesk). Deterministic and explainable (a small list of claims like host/datacenter, restart command, credential location), not an LLM. Both items must stay ACL-filtered: a requester who can't read the repo (ada) must not see the repo side.
3. **Ownership for people who can't see the code:** when the requester can't read the strong evidence, the answer must not present a stale or dissolved team as the owner. Add evidence the person *can* see where the data has it (e.g. the team's public Mattermost channel or team membership), and/or mark claims that rest only on stale evidence so the caller can say "ownership unclear, here's where to ask". Record what you chose.
4. Tests for all three against the real crawl (follow the existing `tests/knowledge` crawl fixture), and keep every existing trap and permission test passing.

**Done when:** the canonical SaaS page is in the top 8 for that query as lee and as ada; `conflicts("runbook sessions")` and `conflicts("runbook identity")` return a wiki-vs-repo conflict for lee and no repo content for ada; `who_owns("billing")` as ada no longer ranks `team-atlas` as a confident owner; full `uv run pytest` green; `uv run python -m evals run` no worse than 17/19.

## WS-5 Coworker templates and evals
**Owns:** `templates/`, `evals/`, `tests/coworkers/`, `src/foo_coworkers/coworkers/`. Decisions D-50 to D-53, trade-offs T-50 to T-53.
**Read first:** skills `mattermost-agents`, `foo-data-map`, `dev-workflow`; decisions D-18, D-28, D-40, D-44, D-45.
**Facts already established (don't re-derive):**
- Eval `sessions-runbook-conflict` fails only because `templates/runbook-flagger.yaml` scope is `[bookstack, gitea]`: the 5 chat threads disputing the sessions runbook ("dc1 is gone") are filtered out by scope. With `mattermost` in scope, `conflicts("runbook sessions restart")` returns 1 conflict (verified). The eval also passes on *any* conflict, which is too weak.
- Live demo (`.local/demo_run.txt`): policy-helper leads with the stale us-east answer and only then mentions the 2026 EU threads; who-owns for ada presents dissolved `team-atlas` as likely owner; the bait question was handled well.
- Eval checks are substring-based (D-44): a refusal can pass a bait case.

**Build:**
1. **Flagger scope:** add `mattermost` to `runbook-flagger`'s scope (the audience rule still drops threads the target channel can't read), re-provision (`python -m foo_coworkers.coworkers provision`), and make sure the scheduled report still lists exactly the 7 stale runbooks.
2. **Stricter evals:** the conflict case must name the expected document (e.g. `expect_conflict_url: /page/runbook-sessions`); add cases for the SaaS page as ada, `who_owns billing` as ada (must not rank `team-atlas` first as confident), and a wiki-vs-repo runbook conflict (these will fail until WS-4 merges; say so in the dataset comment).
3. **Instructions:** policy-helper leads with the newest source when sources conflict and says which one is stale; who-owns says "ownership unclear" and routes (route_request) instead of naming a stale or dissolved team; keep both short.
4. **LLM judge (optional, only if 1 to 3 are done):** a small judge for the live agent cases (answer cites the expected source; doesn't state restricted content), using the OpenAI key in `.env`, scores recorded in Langfuse like the existing evals. Keep the deterministic checks.

**Done when:** `uv run python -m evals run` shows `sessions-runbook-conflict` passing; the new cases exist (the WS-4-dependent ones may fail before merge, clearly marked); `provision` re-run cleanly; `uv run python -m evals run --live` executed once with results in your report; `ruff`, `mypy`, `pytest` green.

## After the two report back (lead)
Merge WS-4 → WS-5, restart the MCP servers from the main checkout (they load the knowledge code), re-run `register_mcp.py` and `provision`, run `evals run`, `evals run --live` and `evals.demo`, then update PROGRESS, DECISIONS, TRADEOFFS and the skills.

---

# Round 3a: code-style refactor (one agent)

The user's code style rules, applied to the whole codebase. **One agent, not parallel:** it touches nearly every file. **Behaviour must not change:** no new features, no ranking or prompt-wording changes. Feature round 3 (cross-channel near-duplicates, conflict summary order, `route_request` "ownership unclear"; see PROGRESS) starts only after this merges.

The **Rules for every workstream** above still apply (simple verified code, no Claude attribution in commits, don't push, don't edit PROGRESS/notes/need_to_remember). For this round the agent may change **any** file under `src/`, `evals/`, `scripts/`, `tests/`, `templates/`, plus `pyproject.toml`, the new `prompts/` and `settings.yaml`, and `contracts.py` (lead-only otherwise; no field renames that change behaviour). Shared live services as before: the stack, foo-db and the lead's MCP servers on :8790/:8791 are running; **don't restart them**, test on 8792–8799.

## The user's code style rules (apply to all code)
1. **Clear variable names.** No single letters or cryptic names (`r`, `d`, `h`, `a`, `b`, `filt`); no positional row access (`row[4]`, `page[10]`): use named fields.
2. **Imports at the top** of every module. No imports inside functions; no `# noqa` to silence import rules.
3. **Follow ruff rules.** `ruff check` and `ruff format --check` clean under the stricter config below.
4. **Centralized settings.** Every setting lives in `src/foo_coworkers/settings.py`; no tuning constants left in modules. (The user's words: centralized settings, not some config staying in code when it should be in settings. Don't split "config" from "settings".)
5. **Prompts in separate files.** No inline prompts in Python: LLM and MCP server instructions, tool descriptions, judge prompts, model-facing notes.
6. **Good design patterns over if/else chains.** Lookup tables, dispatch dicts, one small function per case. Still the plainest pattern that removes the branching (D-26), no abstraction for its own sake.

## Build (in order, one commit per step, tests green after each)
1. **Ruff config** (`pyproject.toml`): add `PLC0415` (import outside top level), `N` (naming), `C90` with `max-complexity = 8`, `RET`, `PIE` to `select`. Fix what they report. Move the `scratch_db` fixture from `tests/test_db.py` into a root `tests/conftest.py` so the `# noqa: F401/F811` lines in `tests/mcp/test_audit_store.py` and `tests/coworkers/conftest.py` go away.
2. **Prompts into `prompts/`**, loaded by a small `src/foo_coworkers/prompts.py` (read once at start-up; a missing file or key raises):
   - `prompts/mcp/knowledge.yaml`, `prompts/mcp/redmine.yaml`: `instructions` plus one `description` per tool. Register tools with `@server.tool(description=...)` (verified: `MCPServer.tool` in `mcp` 2.3 takes `description`); the Python docstrings become plain developer docstrings.
   - `prompts/messages.yaml`: the held-back audience note (`guard.audience_note`) and any other text the model reads (refusal messages in the guard and servers).
   - `prompts/coworkers/<name>.md`: each coworker's instructions, moved out of `templates/<name>.yaml` (the template references it, e.g. `instructions_file: policy-helper.md`, or by the same name). Text unchanged.
   - `prompts/evals/judge.md`: the judge system prompt (`evals/judge.py` `SYSTEM`) and its user-message layout.
   - Eval `rubric`s stay in `evals/datasets/*.yaml` (data files already, not code).
3. **Centralized settings.** One `Settings` class with **nested sections** (pydantic models), e.g. `settings.knowledge` (RRF_K, CANDIDATES, AUTHORITY, STALE, DISPUTED, MAX_LIVE_CHECKS, MAX_DISPUTES_SHOWN, SNIPPET_CHARS, MAX_SIMILAR, SIMILAR_TITLE, CHUNK_CHARS, embedding model and cache, client TIMEOUT, signals MAX_AGE, the scope `ALL`), `settings.ownership` (WEIGHTS, HALF_LIFE_DAYS, MAX_PERSON_CLAIMS), `settings.mcp` (hosts, ports), `settings.coworkers` (scheduler POLL_SECONDS, templates dir), `settings.denylist` (today `denylist.DEFAULT_DENYLIST`), and the existing URLs and credentials.
   - Non-secret values and defaults go in a committed **`settings.yaml`** at the repo root (pydantic-settings 2.16 `YamlConfigSettingsSource`, verified installed). Secrets stay in `.local/settings.env` / `.env` (gitignored), env vars still override.
   - Code reads values from `get_settings()` (pass the section in, don't call `get_settings()` deep inside pure functions). Keep in code: regexes, SQL, protocol constants (`MCP_SECRET_HEADER`, `META_PREFIX`), and dimensions tied to a migration (`DIMENSIONS = 384`, but check it against the embedding model at start-up).
   - Update `.local/settings.env` handling and the `dev-workflow` skill (where each setting lives).
4. **Named rows.** psycopg `class_row(<dataclass>)` or `dict_row` instead of tuples, in `knowledge/index.py`, `ownership.py`, `signals.py`, `store.py`, `access.py`, `mcp/audit.py`, `coworkers/registry.py`, `db.py`. Rename every single-letter or cryptic variable (`for r in`, `d`, `h`, `c`, `e`, `a, b`, `filt`, `w`).
5. **Patterns over branching.**
   - `ownership.build_evidence`: one function per evidence kind (codeowners, readme, catalog, assignee, chat, team channel) and a list that runs them; no `if/elif` on document type.
   - `index.runbook_services`, `index.title_words` (per-source prefix), the CLIs' command dispatch (`knowledge/__main__.py`, `coworkers/__main__.py`): dicts.
   - Anything `C90` flags.
6. **Docs and skills:** update `dev-workflow` (settings.yaml, prompts/, ruff rules), `mcp-servers` (tool descriptions live in `prompts/mcp/`), `mattermost-agents` / templates notes (instructions in `prompts/coworkers/`). Add a Proposed decision **D-54** (settings and prompts layout) with **T-54**. Re-run `provision` once at the end (instructions now come from `prompts/`) and check the four agents' instructions are byte-identical to before (`GET` the agents before and after).

**Done when:** `ruff check`, `ruff format --check`, `mypy` (strict) and the full `uv run pytest` (139+) green; `uv run python -m evals run` still **24/25** (only `expense-policy-for-conference-ticket` failing); `grep` finds no `noqa` for imports, no imports inside functions, no tuning constants outside `settings.py`/`settings.yaml`, no prompt text in `.py` files; provisioned agent instructions unchanged. Report: branch and final commit, what moved where, anything you left in code and why, and any behaviour you think changed.

## After it reports back (lead)
Merge, restart both MCP servers from the main checkout (`dev-workflow` skill: "After merging a knowledge-layer change"), `register_mcp.py`, `provision`, `evals run` and `evals.demo`; update PROGRESS; then discuss and build feature round 3.

---

# Round 3b: two sub-agents in parallel (after 3a merges)

Agreed with the user 2026-11-28. The lead merges 3a first, then spawns **WS-6 and WS-7 in parallel** (Agent tool, `isolation: "worktree"`, prompt = the brief plus the **Rules for every workstream** and the **user's code style rules** from Round 3a, both pasted in full: sub-agents don't see memory). Evals are **paused** (the user's call): don't change `evals/` or its datasets; running `uv run python -m evals run` as a regression check is fine.

**Shared between the two (keep merges clean):**
- `settings.py` / `settings.yaml`: each stream adds **only its own nested section** (`sync` for WS-6, `security` for WS-7) and doesn't touch other sections.
- `prompts/`: WS-7 owns `prompts/security/`; in shared prompt files edit only your own keys.
- foo-db: WS-6 schema `sync`, migrations `4xx`; WS-7 schema `security`, migrations `5xx`. Additive only.
- Decisions: WS-6 **D-55 to D-58** / T-55 to T-58; WS-7 **D-59 to D-62** / T-59 to T-62 (3a has D-54). Append only.
- Ports: WS-6 test MCP ports 8792–8795, sync receiver **:8800**; WS-7 test ports 8796–8799. Don't restart the lead's servers on :8790/:8791.
- `contracts.py` stays lead-only: ask in your report.
- **After 3a (merged 2026-11-28, D-54):** settings are sections in `settings.py` (names and types only) with values in `settings.yaml`; read `get_settings()` at entry points and pass the section down. Model-facing text lives in `prompts/`, loaded by `foo_coworkers.prompts`. Contract changes: `Refused` is now `RefusedError`, `KnowledgeIndex.search(..., limit=...)` (required, from `settings.knowledge.search_results`), `Evidence.kind` is typed `EvidenceKind`. DB rows go through `db.fetch_rows` / `fetch_values` / `fetch_value` (`class_row`), not tuples. Ruff now includes `PLC0415`, `N`, `C90` (max complexity 8), `RET`, `PIE`.

## WS-6 Knowledge quality and event-driven sync
**Owns:** `src/foo_coworkers/knowledge/`, new `src/foo_coworkers/sync/`, `route_request` in `mcp/knowledge_server.py` (that function only), `migrations/1xx`, `migrations/4xx`, `tests/knowledge/`, new `tests/sync/`, new `scripts/register_webhooks.py`.
**Read first:** skills `foo-env` (webhook notes: BookStack one attempt, Redmine 7 hooks per user + project list, `webhooks_enabled`, `AllowedUntrustedInternalConnections`), `foo-data-map`, `glean-reference` (sync), `dev-workflow`; decisions D-08, D-09, D-11, D-12, D-46, D-49.

**Part 1: the small fixes (do first, one commit each)**
1. **Cross-channel near-duplicates (D-46 follow-up):** ignore numbers (incl. amounts like `$48,200`, `1.2M`) when comparing titles, and allow the fuzzy title match across containers for chat. Already tried in memory by the lead (scratch patch of `title_words`/`near_duplicate`): deterministic evals 25/25, SaaS cases unchanged. Add a unit test with two different short chat questions that must stay apart.
2. **Conflict summary leads with the newer sources (D-52 follow-up):** today it opens with the stale item (`"Approved answer…" (stale…) is disputed in 18 chat thread(s)…`). Reword so it starts with the newer evidence and its date, then the stale item and why it's stale. Note: in the residency case the newer sources are *questions* ("we have EU customers now"); the summary must quote them as what they are, not as an approved fact.
3. **`route_request` when every visible claim is stale:** return `route_to: null`, "ownership unclear", the stale candidates, and where to ask, instead of routing to a stale team.
4. **Model-facing texts built from data, into `prompts/` (left over from 3a, the user's call 2026-11-28):** the conflict summaries in `knowledge/index.py`, the evidence `detail` strings and stale reasons in `knowledge/ownership.py`, and the `stale_reason` texts in `knowledge/signals.py` become format templates in a new **`prompts/knowledge.yaml`** (WS-6 owns it; don't put them in the shared `messages.yaml`), loaded through `foo_coworkers.prompts`. Do it together with item 2 (the summary rewording). Texts other than the summary keep their exact wording; ownership `detail` strings are stored in foo-db, so re-run `crawl --incremental` in your worktree's checks and confirm the stored evidence is unchanged.

**Part 2: event-driven sync (D-08, D-09)**
1. **Receiver** (`python -m foo_coworkers.sync serve`, :8800): verifies each source's signature or secret (Gitea HMAC, Redmine `X-Redmine-Signature-256`, BookStack shared secret in the URL or header, whatever it supports: verify), writes `(source, type, item id, op, received_at)` to `sync.events`, returns 200. No processing in the request.
2. **Worker** (`python -m foo_coworkers.sync worker`): claims pending events merged per item with `FOR UPDATE SKIP LOCKED`; fetches the item's **current** state from the API (events only say what changed); re-indexes it, deletes it (404/403 or delete event), or updates principals/memberships for permission and membership events; never lets older data overwrite newer (`updated_at`). Temporary errors retry with exponential backoff and jitter (~8 tries over an hour); permanent ones go to a failed queue with `python -m foo_coworkers.sync replay`.
3. **Per-item fetch** on each connector (e.g. `document(item_id)`), reusing the existing mapping and the denylist at ingestion.
4. **Mattermost:** websocket listener for posted / edited / deleted and user added / removed. Verify what an admin websocket actually receives (all channels or only joined ones) and record it; catch up after a disconnect with `/channels/{id}/posts?since=`.
5. **`scripts/register_webhooks.py`:** idempotent registration in Gitea (org webhook), BookStack and Redmine (enable `webhooks_enabled`; hook user + every non-denylisted project), secrets in `.local/settings.env`; `--remove` takes them all out. **The user OK'd registering webhooks** (configuration of the customer's systems, not their data).
6. **Live check:** create **only your own test items** (a page in a scratch book, an issue in a test project if one exists, a post in a test channel such as `ws3-scheduler-test`), confirm each becomes searchable (as the right users) within seconds without a crawl, then delete them and confirm they leave the index. Don't edit seeded items.
**Done when:** Part 1 items pass their tests and `evals run` is ≥ 24/25 (25/25 expected); sync: create, edit and delete of a test page, an issue and a post each reach the index within ~10 s; a permission change on a BookStack test page updates its principals; a forced failure lands in the failed queue and `replay` processes it; ruff, format, mypy, full pytest green. Report the end-to-end latencies.

## WS-7 Security: code guarantees and AI detection (D-25)
**Owns:** `src/foo_coworkers/mcp/guard.py`, new `src/foo_coworkers/security/`, `prompts/security/`, `migrations/5xx`, new `tests/security/`, D-25's table in DECISIONS.md.
**Read first:** skills `mcp-servers`, `mattermost-agents`, `foo-data-map` (restricted resources, planted traps), `glean-reference` (agent governance); decisions D-04 to D-06, D-15, D-17, D-18, D-25, D-37 to D-39.
**Principle (D-25):** anything that must always hold is enforced by **code**; AI is a second layer for what rules can't express and is never the only guard. Hook into the `Guard` methods the servers already call (`call`, `visible`, `visible_claims`) so the server files don't need to change; if one must, say so in the report.

**Code layer (guarantees)**
1. **Rate limits and budgets:** per requesting user and per coworker, tool calls per minute and per day (values in `settings.security`), refused with a clear message; counters in the `security` schema.
2. **Citation check:** our MCP servers never see the final answer (the plugin's LLM writes it), so this is **post-hoc**: a listener on the coworker bots' posts compares every link in the post with the documents the audit log says were returned to that user for that call/thread; a link that wasn't returned (or wasn't permitted) gets flagged (a reply in the thread plus an audit row). Say plainly in D-59+ that true pre-send blocking needs a plugin hook (production).
3. **Secrets review:** shared-secret comparison in constant time, no secrets in logs or traces, settings files permissions; fix what you find.

**AI layer (second line)**
4. **Prompt-injection screening** of retrieved chat, wiki and ticket text before it goes back to the model: a cheap code pre-filter (known patterns: "ignore previous instructions", tool-call look-alikes, hidden markup) plus an LLM classifier (OpenAI key in `.env`, small model, prompt in `prompts/security/`), cached by `doc_id` + `updated_at` so each document is classified once. Flagged items are returned marked as untrusted with the instruction text removed or withheld (decide, record it).
5. **Sensitive-data detection** in free text no ACL marks (salaries, health, credentials): regex for credentials (keys, passwords), classifier for the rest; flagged items are held back like the audience rule does, with a note.
6. **Demo:** post an injection attempt in a test channel (e.g. `ws3-scheduler-test`; not in seeded channels), show that it's screened, and that a write (`create_ticket`) still needs approval regardless (D-06).
7. **D-25 table:** rewrite it with what was actually built, each row naming the code or the prompt that implements it.
**Done when:** rate limit, budget, citation check, injection screening and sensitive-data hold-back each have unit tests and one live check; the demo works through the patched plugin as lee.kowalski; ruff, format, mypy, full pytest green. Report false positives you saw on the real index (e.g. how many of the 1,692 documents the injection filter flags).

## After both report back (lead)
Merge WS-6 → WS-7, run migrations, restart both MCP servers from the main checkout, start the sync receiver and worker, `register_mcp.py`, `register_webhooks.py`, `provision`; run `evals run` and `evals.demo`, plus the sync and security live checks; update PROGRESS, DECISIONS, TRADEOFFS and the skills.
