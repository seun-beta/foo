# Agentic coworkers for Foo Corp

Any team at Foo Corp can set up **agentic coworkers**: Mattermost bots that answer from the company's chat, code (Gitea), wiki (BookStack) and tickets (Redmine), and *do work there*, such as filing tickets, fixing wiki pages and opening draft pull requests. A coworker never shows you what you couldn't open yourself, and every change waits for you to click Accept, then runs with your rights.

- **[DESIGN.md](DESIGN.md)**: architecture, design decisions, trade-offs, what I'd change in production.
- **[ONE_PAGER.md](ONE_PAGER.md)**: the same on one page.
- **[DEMO.md](DEMO.md)**: a 15-minute walk through every part.
- The task: [TASK.md](TASK.md).

## Run it

Needs Docker with Compose (about 5 GB free memory; Mattermost is `linux/amd64`, so it runs under Rosetta on Apple silicon), [uv](https://docs.astral.sh/uv/), Go ≥ 1.21 (to build the plugin patch) and an OpenAI API key.

```sh
cp .env.example .env          # then set OPENAI_API_KEY in it
scripts/bootstrap.sh          # ~15 min the first time
```

[bootstrap.sh](scripts/bootstrap.sh) generates the other secrets and starts Langfuse and the company's systems (the first start restores [seed/](seed/)). It sets the demo logins below, then adds what the seed lacks (a BookStack token, a Redmine API key), builds and installs our patched Agents plugin, registers `/coworker`, starts our services and runs the first crawl of the index. It's safe to run again.

| System | URL | Admin | Employees |
|---|---|---|---|
| Mattermost | http://localhost:8065 | `admin` | `lee.kowalski` |
| Gitea | http://localhost:3000 | `admin@example.com` (user `foo-admin`: Gitea reserves `admin`) | `riley.osei` (engineers only) |
| BookStack | http://localhost:6875 | `admin@example.com` | `lee.kowalski@foo.example` |
| Redmine | http://localhost:3080 | `admin` | `lee.kowalski` |
| Langfuse (prompts, traces) | http://localhost:3001 | `admin@example.com` / `adminadmin` (Langfuse needs 8+) | |
| Flower (Celery tasks) | http://127.0.0.1:5555 | `admin` | |
| Our app (`/health`, `/docs`) | http://localhost:8790 | | |

Every password is `admin` (Langfuse: `adminadmin`): a local demo shortcut that bootstrap writes over the seed's passwords. Employees log in as `firstname.lastname`.

**Reset:** `docker compose -p takehome down -v && scripts/bootstrap.sh` (Langfuse is a separate project and keeps its data; `docker compose -f docker-compose.langfuse.yml down -v` wipes it too). **After a code change:** `docker compose -p takehome up -d --wait --build`.

## Try it

Log in to Mattermost as `lee.kowalski` (an engineer).

| Ask | What happens |
|---|---|
| DM `@assistant`: *"Where is customer data stored? Is it still us-east?"* | an answer citing only what lee can open, with the stale page shown next to the newer source. Ask again as `ada.ali` (not an engineer) and compare |
| As `casey.lopez` in `#team-eng-checkout`: *"@assistant open a pull request in foo/checkout that adds a short Retries section to the README"* | `@assistant` hands the thread to `@devops`; Accept shows the files; the result is a `WIP:` draft PR by casey |
| In `#help-it`: *"@it-helpdesk file a ticket: my laptop won't charge"*, then *"add a note that I tried another charger and close it"* | a ticket in `it`, then a comment and status change, by lee |
| `/coworker` → *Service desk* → Finance book and project → tick *File and update tickets* | `@finance-desk` works at once; `/coworker pause finance-desk` stops it |

Scripted, read-only, with live sync, injection and citation checks:

```sh
uv run python -m evals.demo
uv run python -m foo_coworkers.knowledge search "vpn after macos update" --as lee.kowalski
```

## Add a coworker

- **From chat:** `/coworker` in any channel. Start from Blank (write its instructions) or a template, pick what it reads, tick what it may do. You own it.
- **As a reviewed template:** add `templates/<name>.yaml` (copy [it-helpdesk.yaml](templates/it-helpdesk.yaml)) and a Langfuse prompt `coworkers/<name>` with its instructions, then `docker compose -p takehome up -d --wait --build`.

## Develop

```sh
uv run ruff format . && uv run ruff check . && uv run mypy
uv run pytest -q              # needs the stack and Langfuse up; the knowledge tests run a real crawl
uv run python -m evals run    # one Langfuse experiment per dataset; --live chats with the real agents
```

| Path | What |
|---|---|
| [src/foo_coworkers/mcp/](src/foo_coworkers/mcp/) | the four MCP servers, the guard every call goes through ([guard.py](src/foo_coworkers/mcp/guard.py)), the write contract ([writes.py](src/foo_coworkers/mcp/writes.py)) |
| [src/foo_coworkers/knowledge/](src/foo_coworkers/knowledge/) | connectors, index, ACLs, ownership, staleness and conflicts |
| [src/foo_coworkers/coworkers/](src/foo_coworkers/coworkers/) | templates, provisioning, registry, `/coworker` and pause |
| [src/foo_coworkers/sync/](src/foo_coworkers/sync/), [tasks.py](src/foo_coworkers/tasks.py) | webhooks, Mattermost listener, Celery tasks |
| [src/foo_coworkers/security/](src/foo_coworkers/security/) | rate limits, screening, citation check |
| [src/foo_coworkers/setup/](src/foo_coworkers/setup/) | `python -m foo_coworkers.setup <step>`: prompts, db, plugin, coworkers, mcp, webhooks, command |
| [settings.py](src/foo_coworkers/settings.py), [models.py](src/foo_coworkers/models.py) | every setting (and the restricted-resources `DENYLIST`); every table |
| [templates/](templates/) · [plugin-patch/](plugin-patch/) · [evals/](evals/) | coworker templates · the Agents plugin patch · eval runner and demo |

Bootstrap loads the eval cases ([evals/datasets.json](evals/datasets.json)) and the rubric judge ([evals/judge.json](evals/judge.json)) into Langfuse; the judge needs `JEV_API_KEY` in `.env` and is left out without it.
