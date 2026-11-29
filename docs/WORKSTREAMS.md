# Workstreams: how to brief a sub-agent

Rounds 1 to 3b are finished and merged. Their briefs are in git history (`git show 03b20a7:docs/WORKSTREAMS.md`). This file holds only what a new sub-agent needs. Sub-agents don't see memory or chat, so **paste this file's rules into each brief**, and point to docs by section rather than pasting whole docs.

## Brief template
```
Goal: <one paragraph: what and why>
Owns: <directories and files>
Read: docs/PROGRESS.md; DECISIONS.md at-a-glance table plus D-<nn>, D-<nn> only; TRADEOFFS T-<nn> only; skills <names>
Done when: <observable checks, e.g. a command and its expected output>
Report: what you built, how to run it, the end-of-work check results, open questions, and
  (a) behaviour changes beyond the brief, (b) style-rule leftovers, (c) contract changes you need.
<the rules below, pasted in full>
```

## Rules for every workstream
- **Full dev mode, no backward compatibility.** There are no users to protect. Change or delete code, schemas, settings and data formats directly. No shims, deprecation paths, compatibility migrations, dual reads, "keep the old one too", or before/after preservation checks unless the brief asks. foo-db can be rebuilt from the models at any time (`python -m foo_coworkers.db reset`, then `crawl --full`). This does **not** cover the seeded customer systems or `docker compose down -v`: ask first.
- **Checks only at the end.** Don't run ruff, format, mypy, pytest or evals after each change. Write all the code, then run the full pass once: `uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest -q`. If something fails, fix it and re-run only the failing check. Keep output quiet (`-q`, tail long logs) so it doesn't flood the context.
- **Stack and code rule (D-64).** Async FastAPI app (`app.py`), fastmcp servers, SQLAlchemy 2 ORM (`models.py` is the schema), FastAPI/fastmcp `Depends`, Celery on Redis (`tasks.py`). Within that: short functions, no speculative options, no fallbacks (missing trusted context → refuse). Add only the code the task needs. Report only code you've run and believe correct; if unsure, say so instead of working around it.
- **Own your files only.** `src/foo_coworkers/contracts.py` is lead-only: ask for contract changes in the report.
- **Shared live services** (Mattermost, the plugin, the four seeded systems): plugin config is a full-replace `PUT`, so read, modify and write straight away, change **only your own entries**, and never send a config you read earlier. Don't modify the seeded data.
- **Ports:** the app is on 8790 (`/knowledge/mcp`, `/redmine/mcp`, `/hooks/<source>`, `/health`); test copies go on 8792–8799. Redis 6379, Langfuse UI 3001, foo-db 5433.
- **DB schemas:** `knowledge`, `audit`, `coworkers`, `sync`, `security`, all defined in `models.py`; a new table is a new model.
- **Docs:** new design choices go into `docs/DECISIONS.md` as **Proposed**, with a row in `docs/TRADEOFFS.md`. Reusable gotchas go into the relevant skill. Don't edit `docs/PROGRESS.md` (lead), `notes.md` or `need_to_remember.md`.
- **Commits:** on your worktree branch, plain messages, **never any Claude attribution** (no `Co-Authored-By`, no "Generated with"). Don't push.
- **Worktree setup:** `git merge --ff-only main` first (a worktree can start from an older base). Copy `.env` (every secret) and `.local/` (embedding cache) from the main checkout, `unset VIRTUAL_ENV; uv sync`, and read the `dev-workflow` skill.

## The user's code style rules (apply to all code)
1. **Clear variable names.** No single letters or cryptic names (`r`, `d`, `a`, `filt`); no positional row access (`row[4]`): use named fields.
2. **Imports at the top** of every module. No imports inside functions; no `# noqa` to silence import rules.
3. **Follow ruff rules** under the project config.
4. **Centralized settings.** Every setting lives in `src/foo_coworkers/settings.py` with its value in `settings.yaml`; no tuning constants left in modules.
5. **Prompts in separate files** (`prompts/`). No inline prompts in Python: LLM and MCP server instructions, tool descriptions, judge prompts, model-facing notes.
6. **Good design patterns over if/else chains.** Lookup tables, dispatch dicts, one small function per case. Still the plainest pattern that removes the branching, never abstraction for its own sake. Protocol constants, regex tables, SQL and logs may stay in code.

## Lead, after an agent reports
If it reports a behaviour change or a style-rule leftover, ask the user before merging. Merge, run the end-of-work checks once, then do the post-merge steps in `dev-workflow` (`db reset` if a model changed + `crawl --full`, restart the app and the Celery worker, `register_mcp.py`, `provision`).
