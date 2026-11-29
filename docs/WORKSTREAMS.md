# How to brief a sub-agent

Sub-agents don't see memory or chat. **Paste the rules below into each brief**, and point to docs by ID rather than pasting them.

## Brief template
```
Goal: <one paragraph: what and why>
Owns: <directories and files>
Read: docs/PROGRESS.md; docs/DECISIONS.md at-a-glance table plus D-<nn> only; TRADEOFFS T-<nn> only; skills <names>
Done when: <observable checks, e.g. a command and its expected output>
Report: what you built, how to run it, the end-of-work check results, open questions, and
  (a) behaviour changes beyond the brief, (b) style-rule leftovers, (c) contract changes you need.
<the rules below, pasted in full>
```

## Rules for every sub-agent
- **Full dev mode, no backward compatibility.** Change or delete code, schemas, settings and data formats directly: no shims, fallbacks, dual paths or "keep the old one too". foo-db can be rebuilt from the models at any time (`uv run python -m foo_coworkers.setup reset-db`, then `crawl --full`). This does **not** cover the seeded customer systems or `docker compose down -v`: ask first.
- **Checks only at the end:** `uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest -q`, once, when the work is done. Re-run only what failed. Keep output quiet.
- **Stack (D-64):** async FastAPI app (`app.py`), fastmcp servers, SQLAlchemy 2 ORM (`models.py` is the schema), `Depends`, Celery on Redis (`tasks.py`). Short functions, no speculative options, missing trusted context → refuse. Report only code you've run and believe correct; if unsure, say so.
- **Own your files only.** `src/foo_coworkers/contracts.py` is the lead's: ask for contract changes in the report.
- **Shared live services:** the plugin config is a full-replace `PUT`: read, modify and write straight away, change only your own entries. Don't modify the seeded data.
- **Docs:** new design choices go into `docs/DECISIONS.md` as **Proposed** with a row in `docs/TRADEOFFS.md`; reusable gotchas into the relevant skill. Don't edit `docs/PROGRESS.md`, `notes.md` or `need_to_remember.md`.
- **Commits:** on your branch, plain messages, **never any Claude attribution** (no `Co-Authored-By`, no "Generated with"). Don't push.
- **Worktree setup:** `git merge --ff-only main` first; copy `.env` and `.local/` from the main checkout; `unset VIRTUAL_ENV; uv sync`; read the `dev-workflow` skill.

## The user's code style rules
1. Clear names: no single letters or cryptic names; no positional row access (`row[4]`).
2. Imports at the top of every module; no `# noqa` for import rules.
3. Follow ruff under the project config.
4. Every setting in `src/foo_coworkers/settings.py`, with its value as the default; no tuning constants in modules.
5. LLM prompts in Langfuse, seeded from `src/foo_coworkers/llm_prompts/`; tool-result texts as constants in `messages.py` / `*/texts.py`. No inline prompts.
6. Lookup tables or one function per case over `if/elif` chains; never abstraction for its own sake. Regexes, SQL, protocol constants and logs may stay in code.

## Lead, after an agent reports
If it reports a behaviour change or a style leftover, ask the user before merging. Merge, run the checks once, then rebuild and restart (`dev-workflow` → Running the stack): `setup reset-db` and `crawl --full` if a model changed.
