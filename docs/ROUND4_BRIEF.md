# Round 4 brief: finish for hand-in

One agent, six parts, in this order. Work on a branch `round-4` in the main checkout (not a worktree: parts 3 and 6 change the running services). Commit after each part. Don't push or merge; the lead merges.

The user said "do all of it" (2026-11-28), which settles the open questions below as written. Anything else that needs a choice: take the simplest option, record it in `docs/DECISIONS.md` as **Proposed**, and list it in the report.

## Read first
- `docs/PROGRESS.md` (whole); `docs/DECISIONS.md` at-a-glance table, then D-18, D-42, D-43, D-57, D-60, D-61, D-63, D-64 in full; `docs/TRADEOFFS.md` T-38, T-42, T-57, T-60, T-63, T-64.
- `DESIGN.md` §9 (demo script) and `README.md` (how to run).
- Skills: `dev-workflow`, `mcp-servers`, `mattermost-agents`, `foo-env`, `foo-data-map`.

## Current state (2026-11-28, `main` at `57e5146`)
The app (`uv run uvicorn foo_coworkers.app:app --port 8790`, log `.local/app.log`) and the Celery worker with beat (`uv run celery -A foo_coworkers.tasks worker --beat --concurrency 2`, log `.local/celery.log`) run as host processes. foo-db, Redis and the four seeded systems run in Compose (project `takehome`). 197 tests pass; `evals run` 25/25; `evals.demo` answers all six scenarios.

## Part 1: demo script, steps 6 and 7 (DESIGN §9)
**Goal:** the two demo moments that aren't scripted, reproducible with one command each.
- Step 6, live sync: change a BookStack page the demo asks about, show the coworker's answer change within seconds, then put the page back exactly as it was (the seeded data must end unchanged).
- Step 7, security: (a) a Mattermost post in a test channel (`ws3-scheduler-test`) carrying an injected instruction; a coworker search that hits it returns it withheld, with its link; (b) a coworker reply with a made-up link gets the citation flag in its thread. Delete the test posts afterwards.
- Add them to `evals/demo.py` (or a sibling script) as scenarios with setup and cleanup; keep the existing six unchanged.
- Keep the demo order of §9; update §9 only if a step had to change.

**Done when:** each new scenario runs twice in a row from a clean state and prints the expected outcome; the seeded page and channel are as before.

## Part 2: citation check sees channel replies
**Goal:** close the gap in PROGRESS "Gotchas": a coworker answering in a channel it isn't a member of (`@it-helpdesk` in `#help-it`) never gets its reply checked, because its bot's websocket only sees channels the bot is in.
- **Decided:** `provision` adds each coworker's bot to the team(s) and to every channel its template allows by name (`channels.access: allow`). Coworkers with `block` (usable everywhere except a list) stay as they are; note in DECISIONS that their channel replies are only checked where the bot is a member, and why adding them to every channel is not done.
- Reuse what `scheduler.BotPoster.post` already does to add a bot to a team and channel.

**Done when:** after `provision` and an app restart, the `#help-it` demo scenario produces a row in `security.citation_checks`; a unit test covers which channels a template's bot joins.

## Part 3: containerise our app and worker (T-38)
**Goal:** `docker compose -p takehome up -d --wait` runs everything, survives a reboot, publishes no port of ours.
- One image for our code (`Dockerfile`, uv-based, Python 3.12), two Compose services: `app` (uvicorn, **one** worker) and `worker` (celery worker with beat), `restart: unless-stopped`, healthchecks, `depends_on` foo-db and redis healthy. A one-shot `setup` service (or documented command) runs `db create`, `register_mcp.py`, `provision`, `register_webhooks.py`; all are idempotent.
- Secrets via `env_file:` (`.env`, `.local/settings.env`); the fastembed cache (`.local/fastembed`) as a volume so the model isn't downloaded per start. `security.check_secret_files` must still pass inside the container, or be fed what it needs.
- **Watch out: two kinds of URL.** `settings.mm_url` etc. are used both to call the systems *and* to build the links users click (`http://localhost:8065/...` in every indexed document and citation). Inside a container, `localhost` is wrong for calls, but the stored links must stay user-facing. Propose the plainest split (e.g. separate internal API base URLs in settings, defaulting to the public ones on the host) and record it as a Proposed decision. Don't change the stored URLs.
- Mattermost must reach the app by service name: update `app.public_host`, the template tool URLs, the plugin's `AllowedUntrustedInternalConnections` (read-modify-write, only that key; see `mattermost-agents`), the MCP servers' allowed hosts, and re-run `register_mcp.py` and `register_webhooks.py` (it finds old hooks by path).
- Stop the host processes first (SIGTERM, so the citation listener revokes its bot tokens).

**Done when:** with no host processes running, `docker compose ... up -d --wait` brings everything up; `/health` answers from inside the network; `evals.demo` passes; a Mattermost post is indexed within seconds (see `dev-workflow` for the check); the README's "Run it" section matches.

## Part 4: Flower for Celery
**Goal:** a page that shows failed and retried tasks, since `sync.events` is gone (T-64).
- Add Flower as a Compose service, bound to `127.0.0.1` only, with basic auth from a secret in `.local/settings.env`.
- **Done when:** a task that fails (e.g. a sync of an item id that doesn't exist and raises) shows as failed in Flower; README and `dev-workflow` say where to look.

## Part 5: `/coworker` slash command (D-15, T-42)
**Goal:** a team creates a coworker from a template inside Mattermost, without editing files.
- **Decided:** create only (no edit or delete yet); form-made coworkers live in the database, not in git (the four starting templates stay in `templates/`); the requester becomes the owner; no admin approval step for now (record as Proposed with the production alternative). Restricted resources can never be picked.
- Flow: a custom slash command `/coworker` (registered through the Mattermost API by a script, like `register_mcp.py`) → the app opens an interactive dialog (`/api/v4/actions/dialogs/open`) with: base template, name, display name, channels, and scope pickers (BookStack books, Redmine projects, channels) filled from the index → on submit, validate (name free, everything picked exists and isn't denylisted, the requester can see what they pick) and run the same `Provisioner.provision` the CLI uses, with instructions from the base template.
- Store form-made templates in a new model (table in schema `coworkers`) so `provision`, the scheduler and the guard treat them like file templates. Verify the slash command's token on every request (secret in `.local/settings.env`).
- Check first whether custom slash commands are enabled (`ServiceSettings.EnableCommands`); if a setting must change, it's a Mattermost server setting: read-modify-write only that key and report it.

**Done when:** as `lee.kowalski`, `/coworker` → dialog → submit creates a working coworker scoped to what was picked; a DM to it gets an answer through the guard; a second submit with the same name is refused with a clear message; tests cover validation.

## Part 6: cleanup for hand-in
**Decided:** delete the specific leftovers; **no `docker compose down -v`.**
- Test agents `@d19-probe`, `@ws2-probe`, `@ws7-probe` and their DMs (via the plugin API); channels `d19-identity-test` (and its posts); the `d19-stub` entry in the plugin's MCP config (read-modify-write); stale citation-check bot tokens if any.
- Demo threads by lee/ada in `#help-it` and DMs, and the scheduler's reports in `ws3-scheduler-test`, except what the demo script itself needs.
- Keep `ws3-scheduler-test` (the runbook flagger posts there) unless you move its schedule to a real channel; if you do, record why.
- Keep the registered webhooks (sync needs them) and Redmine `webhooks_enabled`.
- List everything you deleted, with ids, in the report. Nothing in the seeded data (pages, issues, repos, real channels' posts) may change.

**Done when:** a scripted check lists no leftover test agents, channels, plugin entries or tokens; the demo still passes.

## Report
What you built per part; how to run it; the end-of-work check results (`uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest -q`, `uv run python -m evals run`, `uv run python -m evals.demo`); decisions you added; open questions; and (a) behaviour changes beyond this brief, (b) style-rule leftovers, (c) contract changes you need (`contracts.py` is lead-only).

## Rules (from `docs/WORKSTREAMS.md`, in full)
- **Full dev mode, no backward compatibility.** Change or delete code, schemas, settings and data formats directly; no shims or compatibility paths. foo-db can be rebuilt from the models (`python -m foo_coworkers.db reset`, then `crawl --full`). This does **not** cover the seeded customer systems or `docker compose down -v`: ask first.
- **Checks only at the end.** Write the code, then run the full pass once; fix and re-run only what fails. Keep output quiet.
- **Stack and code rule (D-64).** Async FastAPI app, fastmcp servers, SQLAlchemy 2 ORM (`models.py` is the schema), FastAPI/fastmcp `Depends`, Celery on Redis. Short functions, no speculative options, no fallbacks (missing trusted context → refuse). Only code you've run and believe correct; if unsure, say so.
- **`contracts.py` is lead-only:** ask for changes in the report.
- **Shared live services:** plugin config and Mattermost config are full-replace `PUT`s: read, modify only your keys, write straight away. Don't modify the seeded data.
- **Ports:** app 8790, test copies 8792–8799, Redis 6379, Langfuse 3001, foo-db 5433.
- **Docs:** new design choices into `docs/DECISIONS.md` as **Proposed** with a `docs/TRADEOFFS.md` row; reusable gotchas into the relevant skill; README and DESIGN.md kept true. Don't edit `docs/PROGRESS.md`, `notes.md` or `need_to_remember.md`.
- **Commits:** plain messages, **never any Claude attribution** (no `Co-Authored-By`, no "Generated with"). Don't push.
- **Code style:** clear names (no single letters, no `row[4]`); imports at the top; ruff clean; every setting in `settings.py` + `settings.yaml`; every model-facing text in `prompts/`; lookup tables or one function per case instead of if/elif chains on a type.
