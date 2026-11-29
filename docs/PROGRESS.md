# Progress
_Last updated: 2026-11-29 · session 10_

## Current state
Everything runs from `docker compose -p takehome up -d --wait` on one pgvector Postgres, plus Langfuse in its own project (D-76). 187 tests pass in ~110 s; ruff and mypy clean (session 9). Session 10 only touched docs and skills: skills pruned to the current system, `docs/` trimmed from 185 KB to 54 KB, and a one-page write-up added (`ONE_PAGER.md`). **Neither the session 9 cleanup (D-76) nor this session is committed yet.**

## Done
- Session 10 (docs only): skills rewritten without history or stale paths (`dev-workflow`, `foo-env`, `mattermost-agents`, `mcp-servers`; `glean-reference` "For us" lines now say what was built; `foo-data-map` dates stripped). `DECISIONS.md` condensed and grouped by layer (IDs and statuses unchanged), `TRADEOFFS.md` as tables per section, `WORKSTREAMS.md` rules brought up to date, `ROUND4_BRIEF.md` deleted. `DESIGN.md` stale facts fixed (Celery not a Postgres queue, Langfuse instructions, shared Postgres, 187 tests, `/coworker` built). New `ONE_PAGER.md` (architecture, decisions, trade-offs, production), linked from README and DESIGN.
- Session 9 (code, D-76): one Postgres; settings values in `settings.py`; tool-result texts as Python constants; `python -m foo_coworkers.setup <step>` replaces `scripts/`; `.env` 38 → 28 entries; concurrent crawl and live checks; Gitea link bug fixed (links built from `gitea_url`); stack re-seeded and set up again.

## Next (in order)
1. Review the diff and commit (session 9 code + session 10 docs).
2. Run the full demo (`uv run python -m evals.demo`) and `evals run --live` on the re-seeded stack; check a turn's trace reaches Langfuse through the collector's `basicauth`.
3. Upstream PR from `plugin-patch/` (+ a pre-post hook, T-60).
4. Still Proposed, to confirm with the user: see the status column in `docs/DECISIONS.md`.

## Open questions for the user
- Reviewers without an OpenAI key: the plugin's LLM service and the screen classifier need one.
- Label ~20 replies by hand before quoting judge numbers?

## Gotchas found
- The Agents plugin's config lives in Mattermost's database: a re-seed wipes it (procedure in `mattermost-agents`).
- Gitea's `html_url` follows the request's Host header: build links from `gitea_url`.
