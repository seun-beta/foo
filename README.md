# Agentic coworkers for Foo Corp

Foo Corp runs on Mattermost, with about 300 teams. This system lets any team set up an **agentic coworker**: a Mattermost bot that answers questions and does work in the company's chat, code (Gitea), wiki (BookStack) and tickets (Redmine): it files and updates tickets, edits wiki pages and opens draft pull requests. A coworker only uses what the person asking is allowed to see (in a channel, only what everyone there can see), and only changes something with that person's rights, after they click Accept.

The task is in [TASK.md](TASK.md). The design, trade-offs and production changes are in [DESIGN.md](DESIGN.md); the one-page summary is [ONE_PAGER.md](ONE_PAGER.md).

## How it works

```mermaid
flowchart LR
    person([Person in Mattermost]) -->|"DM or @mention"| plugin

    subgraph mm [Mattermost]
        plugin["Agents plugin<br/>one bot per coworker<br/>LLM tool loop"]
    end

    plugin <-->|prompt and tool calls| llm[(OpenAI)]
    plugin -->|"tool call + who is asking<br/>and in which channel"| guard

    subgraph ours [Our app: FastAPI + Celery]
        guard["MCP servers + Guard<br/>scope, permissions, audience,<br/>denylist, limits, screening, audit"]
        index[("Knowledge index<br/>Postgres + pgvector<br/>ACLs, ownership, staleness")]
        sync["Sync<br/>webhooks + websocket<br/>→ Celery tasks, crawls"]
    end

    guard -->|search| index
    guard -->|"live checks; writes as the asker:<br/>tickets, wiki pages, draft PRs"| sources
    sources["Gitea · BookStack<br/>Redmine · Mattermost"] -->|changes| sync
    sync --> index

    templates["templates/*.yaml"] -->|provision| plugin
```

1. **Coworkers live in the Mattermost Agents plugin.** Each one is a bot with its own instructions, model, tools and channel access. We create them from YAML templates.
2. **The plugin runs the LLM loop** and calls our tools over MCP. A small patch to the plugin ([plugin-patch/](plugin-patch/)) tells our tools which channel and which coworker the call comes from, so the rules below are enforced in code, not left to the model.
3. **Every tool call goes through one guard** ([guard.py](src/foo_coworkers/mcp/guard.py)): it keeps only items that are inside the coworker's scope, readable by the person asking *and* by everyone who will see the reply, and not on the admin's restricted list. It also applies rate limits, screens for prompt injection and sensitive data, refuses a coworker its owner paused, and writes an audit row.
4. **Writes work the same way in every system** ([writes.py](src/foo_coworkers/mcp/writes.py)): the person asking sees the exact change and clicks Accept; it runs with their rights (Gitea `Sudo`, Redmine switch-user; for BookStack, which can't act as a user, we check their edit right ourselves); a repeat doesn't write twice; the reply links what changed; pull requests are drafts a human merges.
5. **The knowledge index** holds all four systems in one place, with each item's permissions, owner and freshness. It is how a coworker can say "the wiki page says X, but newer chat says it changed" or "billing is owned by team Y, according to CODEOWNERS".
6. **Sync** keeps the index current within seconds: webhooks and the Mattermost websocket queue one Celery task per changed item; periodic crawls catch what events miss.

Our code is one async FastAPI app (four MCP servers with fastmcp, the webhooks, the websocket listeners, `/coworker`) plus a Celery worker on Redis (sync tasks, crawls), over SQLAlchemy models in our own Postgres.

## The coworkers in this build

One front door, plus team coworkers made from starter templates. Teams make their own with `/coworker` (below).

| Coworker | Where | What it does |
|---|---|---|
| `@assistant` | anywhere except restricted channels | the front door: answers anything (policies, ownership, where things are, with conflicts and stale sources shown), files and updates tickets, fixes wiki pages, and names the team coworker that fits better |
| `@devops` | `team-eng-*`, `#incidents`, `#deploys` | reads repositories and pull requests, opens draft pull requests, files and updates eng tickets, fixes wiki runbooks |
| `@pr-helper` | `team-eng-*` | lists pull requests waiting for review, summarises one, comments when asked |
| `@incident-coordinator` | `#incidents` | opens and updates the incident ticket, names the owning team, drafts the postmortem page |
| `@support-escalation` | `#support-escalations` | turns a customer problem into an eng bug ticket, as the support agent asking |
| `@it-helpdesk` | `#help-it` | the IT service desk: answers from the IT wiki and earlier threads, files and updates IT tickets, fixes IT wiki pages |

`service-desk` and `team-assistant` are starting points for `/coworker` only (no bot of their own). Nothing runs on a schedule: stale content is something you ask `@assistant` about.

## Run it

Needs Docker with Compose (about 3 GB of free memory, 5 GB with Langfuse), [uv](https://docs.astral.sh/uv/), and an OpenAI API key.

### 1. The company's systems

| System | URL | Admin login |
|---|---|---|
| Mattermost (chat) | http://localhost:8065 | `admin` / `Foo-Admin-2026!` |
| Gitea (code) | http://localhost:3000 | `foo-admin` / `Foo-Admin-2026!` |
| BookStack (wiki) | http://localhost:6875 | `admin@foo.example` / `Foo-Admin-2026!` |
| Redmine (tickets) | http://localhost:3080 | `admin` / `Foo-Admin-2026!` |

Every employee has an account, e.g. `lee.kowalski` / `Foo-User-2026!` (BookStack uses the email, `lee.kowalski@foo.example`).

```sh
docker compose -p takehome up -d --wait      # first start restores everything from seed/ (under a minute)
uv sync
```

`docker compose -p takehome down -v` resets everything, including our own data and the patched plugin. To re-seed only the databases, remove the `pgdata` volume instead: the patched plugin and Mattermost's `config.json` survive, the one-off steps below marked *(after a re-seed)* don't.

### 2. One-off setup (after a fresh start)

These are done once and survive restarts:

- **Secrets: all in `.env`** (gitignored, `chmod 600`), each value once: `OPENAI_API_KEY`; ours as `FOO_*` (the seeded admin password, a BookStack API token, the Redmine admin API key, `FOO_MCP_SHARED_SECRET`, the webhook secrets, the Langfuse project keys, the `/coworker` token); `FLOWER_BASIC_AUTH`; Langfuse's server secrets. The names of ours are in [settings.py](src/foo_coworkers/settings.py); a missing one stops start-up with its name. Our containers get the file as environment variables; each Langfuse container gets only the values it needs.
- **Patched Agents plugin:** `plugin-patch/build.sh && plugin-patch/install.sh`.
- **Plugin config** *(after a re-seed: it lives in Mattermost's database)* (System Console → Plugins → Agents): an LLM service named `OpenAI`; MCP on; `enableChannelMentionToolCalling` on; telemetry `otlp` to `host.docker.internal:4317`.
- **Redmine admin API key** *(after a re-seed)*: the seed has none; put the one from `.env` back, or make one (`GET /my/account.json` as admin) and store it in `.env`.
- **The `/coworker` command** *(after a re-seed)*: `uv run python -m foo_coworkers.setup command` on the host, then `docker compose -p takehome up -d`.
- **Mattermost** `ServiceSettings.AllowedUntrustedInternalConnections` = `app`, so the plugin (and the `/coworker` command) can reach our app by its Compose service name: `python3 .claude/skills/foo-env/scripts/foo_api.py mm PUT /config/patch '{"ServiceSettings":{"AllowedUntrustedInternalConnections":"app"}}'`.
- **The index**, the first time: `docker compose -p takehome exec worker python -m foo_coworkers.knowledge crawl --full` (~1 min). Celery beat keeps it current after that.

### 3. Our services

They are part of the same `docker compose -p takehome up -d --wait` as the company's systems. Our image is built from the [Dockerfile](Dockerfile) on first start (`docker compose -p takehome build` after a code change, then `up -d` again).

| Service | What it runs |
|---|---|
| `setup` (one-shot) | `python -m foo_coworkers.setup prompts db coworkers`: seeds missing LLM prompts in Langfuse, creates the tables from the models, provisions the agents from `templates/` (bots into their channels, the registry) |
| `app` | uvicorn, one worker: `/knowledge/mcp` and `/redmine/mcp` (fastmcp), `/hooks/{source}` (webhooks), `/health`; the Mattermost sync listener and the citation listener |
| `worker` | Celery with beat: one task per changed item, the Mattermost catch-up every minute, incremental and full crawls |
| `register` (one-shot, after `app` is healthy) | `python -m foo_coworkers.setup mcp webhooks`: both MCP servers in the plugin (then lists their tools), and the Gitea, BookStack and Redmine webhooks → `http://app:8790/hooks/<source>` |
| `flower` | Celery's dashboard on http://127.0.0.1:5555 (login from `FLOWER_BASIC_AUTH` in `.env`): failed and retried tasks, with their arguments and errors |
| `postgres`, `redis` | one Postgres with pgvector for the company's databases and ours (`foo`, published on `127.0.0.1:5433`), and Celery's broker (`127.0.0.1:6379`) |

The one-shot steps are idempotent and run on every `up`. `app` and `worker` publish no port: Mattermost, Gitea, BookStack and Redmine reach the app as `app:8790` on the Compose network. `up --wait` returns while `register` may still be running; `docker compose -p takehome logs register` shows it finish (`error=None` for both servers). Logs: `docker compose -p takehome logs -f app worker`. A health check from inside the network: `docker compose -p takehome exec worker python -c "import urllib.request; print(urllib.request.urlopen('http://app:8790/health').read())"`.

Two URLs per system: `mm_url`, `bookstack_url`, ... are what people open, and every stored link and citation uses them (`http://localhost:...`); `mm_api_url`, ... are where our code calls, the service names inside the containers (set in `docker-compose.yml`), the same `localhost` URLs on the host.

After `provision` with new coworkers, restart the app (`docker compose -p takehome restart app`) so the citation listener watches them. Stopping it (SIGTERM, also on `restart`) revokes the bot tokens the listener made.

Langfuse (optional, traces at http://localhost:3001): `docker compose -f docker-compose.langfuse.yml up -d --wait`.

### 4. Try it

Log in to Mattermost as `lee.kowalski` (an engineer) and DM `@assistant`: *"Where is customer data stored? Is it still us-east?"* Then ask the same as `ada.ali` (not an engineer) and compare the sources each gets. Then ask something that changes data, for example `@devops` in `#team-eng-checkout`: *"Open a pull request in foo/checkout that adds a short Retries section to the README"*, and click Accept.

Or run the scripted demo, which asks six questions as different people and prints the replies, then shows live sync (a wiki edit reaching the answer), an injected post coming back withheld and a made-up link being flagged, undoing each change afterwards:

```sh
uv run python -m evals.demo
```

The CLI works without Mattermost too:

```sh
uv run python -m foo_coworkers.knowledge search "vpn after macos update" --as lee.kowalski
uv run python -m foo_coworkers.knowledge who-owns billing --as ada.ali
```

## Add a coworker for your team

### From Mattermost: `/coworker`

Type `/coworker` in any channel of the Foo Corp team. A form opens: pick a template to start from (its instructions, model and tools; for example **Service desk** or **Team assistant**), a username and display name, where it can be used (empty: DMs and every channel except restricted ones), what it may read (wiki books, Redmine projects, channels, repositories) and **what it may do** beyond answering: file and update tickets, edit wiki pages, open pull requests. Each write is off until you tick it, and only the ones its template allows are offered. The pickers only list what you can see yourself; restricted channels, books and projects never appear and are refused if sent anyway. You become the owner. The new coworker works at once; no YAML file is written: it is a row in our database (`coworkers.form_templates`), so later `provision` runs keep it. For now the form only creates (no edit or delete) and needs no admin approval (D-71, D-78). Restart the app afterwards so the citation check watches its replies.

The owner (or a system admin) can stop it at once with `/coworker pause <name>`: every tool call is refused until `/coworker resume <name>` (D-84).

One-off setup: `uv run python -m foo_coworkers.setup command` (on the host) registers the command and writes its token to `.env` as `FOO_FORM__COMMAND_TOKEN`; then `docker compose -p takehome up -d` so the app reads it.

### From a template file

A coworker is one YAML file in [templates/](templates/) plus its instructions, a Langfuse prompt. Start from the closest existing one:

| Template | Good starting point for |
|---|---|
| [service-desk.yaml](templates/service-desk.yaml) | a team's desk: answers from its wiki, files and follows up its tickets |
| [it-helpdesk.yaml](templates/it-helpdesk.yaml) | the same, used in one channel |
| [devops.yaml](templates/devops.yaml) | engineering work: repositories, draft pull requests, tickets, runbooks |
| [incident-coordinator.yaml](templates/incident-coordinator.yaml) | a process coworker for one channel: tickets and a drafted page |
| [team-assistant.yaml](templates/team-assistant.yaml) | a team's own Q&A over its sources |

**1. Copy the template.** The file name is the bot's username.

```sh
cp templates/it-helpdesk.yaml templates/finance-desk.yaml
```

**2. Edit the YAML.**

```yaml
name: finance-desk                 # must match the file name; becomes @finance-desk
display_name: Finance Desk
owner: some.person                 # the accountable human
routing: Finance questions and requests. Expenses, invoices, purchase orders.   # shown by find_coworker
service: OpenAI                    # LLM service in the Agents plugin
model: gpt-5.4-nano
max_tool_turns: 6

channels:                          # where people can use it: all, allow, block or none
  access: allow
  names: [ask-finance]            # globs allowed; a name that matches no channel is an error
users:
  access: all

tools:                             # which of our MCP tools it may call; writes always ask to Accept
  http://app:8790/knowledge/mcp: [search_knowledge, get_document, route_request]
  http://app:8790/redmine/mcp: [create_ticket, update_ticket]
  http://app:8790/bookstack/mcp: [update_page]

scope:                             # where it may look; an empty list means the whole source
  sources: [bookstack, redmine, mattermost]
  spaces: [finance]                # BookStack book slugs
  projects: [finance]              # Redmine project identifiers
  channels: [ask-finance]         # Mattermost channel names
  # repos: [org/name]              # Gitea repositories

# base_only: true                  # only a starting point in /coworker, no bot of its own

instructions_prompt: coworkers/finance-desk   # its instructions, a prompt in Langfuse
```

**3. Write its instructions** as a Langfuse text prompt named `coworkers/finance-desk` (Langfuse → Prompts → New prompt, label `production`; or copy `coworkers/it-helpdesk` there): who it serves, what to answer, when to route a request elsewhere. Keep the rules about citing sources from the prompt you copied. Every LLM prompt lives in Langfuse, versioned (D-75); `src/foo_coworkers/llm_prompts/` (Python) only seeds a fresh Langfuse.

**4. Create it.**

```sh
docker compose -p takehome build && docker compose -p takehome up -d --wait   # setup runs provision
docker compose -p takehome restart app     # so the citation check watches the new bot's replies
```

This creates or updates the bot in the Agents plugin, adds it to the channels it is allowed in by name, and records its scope in our registry. Running it again is safe. (On the host, `uv run python -m foo_coworkers.setup coworkers` does the same.)

What a team can't change from a template: the restricted-resources list (admins own it, `DENYLIST` in [settings.py](src/foo_coworkers/settings.py)), the rule that a reply only uses what the person asking and the channel can see, that writes run with the asker's rights, and approval for write tools (the person asking clicks Accept every time).

## Develop

```sh
uv run ruff format . && uv run ruff check .
uv run mypy
uv run pytest -q                 # needs the stack and Langfuse up; the knowledge tests run a real crawl
uv run python -m evals run       # eval datasets against the real index; --live chats with the agents
```

| Path | What |
|---|---|
| [app.py](src/foo_coworkers/app.py), [tasks.py](src/foo_coworkers/tasks.py), [services.py](src/foo_coworkers/services.py) | the FastAPI app, the Celery tasks and beat schedule (sync and crawls), what each process opens once |
| [models.py](src/foo_coworkers/models.py), [db.py](src/foo_coworkers/db.py) | every table as a SQLAlchemy model (the models are the schema), sessions |
| [src/foo_coworkers/knowledge/](src/foo_coworkers/knowledge/) | connectors, index, ACLs, ownership graph, staleness and conflicts |
| [src/foo_coworkers/mcp/](src/foo_coworkers/mcp/) | the four MCP servers (fastmcp: knowledge, Redmine, Gitea, BookStack), their dependencies (`deps.py`), the guard every tool call goes through, and the shared write steps (`writes.py`) |
| [src/foo_coworkers/sync/](src/foo_coworkers/sync/) | webhook routes, per-item sync handlers, Mattermost listener and catch-up |
| [src/foo_coworkers/security/](src/foo_coworkers/security/) | rate limits, citation check, injection and sensitive-data screening |
| [src/foo_coworkers/coworkers/](src/foo_coworkers/coworkers/) | templates, provisioning, registry, the `/coworker` form and pause |
| [templates/](templates/) | coworker definitions |
| [settings.py](src/foo_coworkers/settings.py) | every setting with its value (secrets come from `.env`) |
| [setup/](src/foo_coworkers/setup/) | `python -m foo_coworkers.setup <step>`: prompts, db, coworkers, MCP servers, webhooks, `/coworker` |
| [plugin-patch/](plugin-patch/) | the Agents plugin patch |
| [evals/](evals/) | eval runner (Langfuse experiments; cases and the LLM judge live in Langfuse), demo script |
| [docs/](docs/) | decisions (`DECISIONS.md`), trade-offs (`TRADEOFFS.md`), progress |
