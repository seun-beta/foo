# Agentic coworkers for Foo Corp

Foo Corp runs on Mattermost, with about 300 teams. This system lets **any team set up agentic coworkers**: Mattermost bots that answer questions *and do work* in the company's chat, code (Gitea), wiki (BookStack) and tickets (Redmine). They file and update tickets, fix and write wiki pages, and open draft pull requests.

A coworker never shows anyone what they couldn't open themselves (in a channel, only what everyone there can see), and never changes anything the person asking couldn't change: every change waits for them to click Accept, and runs with their rights.

The task is in [TASK.md](TASK.md). The design, trade-offs and production changes are in [DESIGN.md](DESIGN.md); the one-page summary is [ONE_PAGER.md](ONE_PAGER.md); every decision is in [docs/DECISIONS.md](docs/DECISIONS.md) (D-NN) with its trade-off in [docs/TRADEOFFS.md](docs/TRADEOFFS.md) (T-NN).

## What teams get

- **One front door.** `@assistant` works in every channel (except restricted ones) and in DMs. People ask it anything; it answers, files and updates tickets, fixes wiki pages, and when a team's own coworker fits better, it says which one and where (D-77).
- **Their own coworkers, made in a minute.** `/coworker` opens a form: start from a template, pick what it may read, and **tick what it may do** (tickets, wiki edits, pull requests). Every write is off until ticked (D-78).
- **The same safe steps for every change** (D-79): an Accept card shows the exact change; it runs with the asker's rights; a repeat doesn't write twice; the reply links what changed; undo stays in the source system.
- **Owners stay in control.** Every coworker has a named owner, who can stop it at once with `/coworker pause <name>`; it then only says it's paused (D-84, D-93). Every tool call is audited.

### The coworkers in this build

| Coworker | Where | What it does |
|---|---|---|
| `@assistant` | everywhere except restricted channels | the front door: answers (policies, ownership, where things are; conflicting and stale sources shown), files and updates tickets, fixes and writes wiki pages, hands an action to the coworker that does it, in the same thread (D-90) |
| `@devops` | `team-eng-*`, `#incidents`, `#deploys` | reads repositories and pull requests, opens draft pull requests, files and updates `eng` tickets, fixes wiki runbooks |
| `@pr-helper` | `team-eng-*` | lists pull requests waiting for review, summarises one, comments when asked |
| `@incident-coordinator` | `#incidents` | opens and updates the incident ticket, names the owning team, drafts the postmortem page |
| `@support-escalation` | `#support-escalations` | turns a customer problem into an `eng` bug ticket, as the support agent asking |
| `@it-helpdesk` | `#help-it` | the IT desk: answers from the IT wiki and earlier threads, files and updates `it` tickets, fixes IT wiki pages |

[service-desk.yaml](templates/service-desk.yaml) and [team-assistant.yaml](templates/team-assistant.yaml) are starting points for `/coworker` only; they have no bot of their own. Nothing runs on a schedule: stale content is something you ask `@assistant` about (D-83).

### What a coworker can do in each system

| System | Reads | Writes (each asks to Accept) | Runs as |
|---|---|---|---|
| Gitea | `get_file`, `list_pull_requests`, `get_pull_request` (live) | `open_pull_request` (a `WIP:` draft from a new `coworker/…` branch; a person merges), `comment_on_pull_request` | the asker (`Sudo`); no Gitea account → refused |
| Redmine | through the index | `create_ticket`, `update_ticket` (comment, status, assignee) | the asker (switch-user); Redmine's roles decide |
| BookStack | through the index | `update_page` (one exact find → replace), `create_page` | admin token, after we check the asker's edit right with BookStack's own rules (it can't act as a user; history shows Admin) |
| Mattermost | through the index | — | — |
| All | `search_knowledge`, `find_conflicts`, `get_document`, `who_owns`, `route_request`, `find_coworker` | | the asker's permissions ∩ the coworker's scope; in a channel the asker chooses what is shared (D-91) |

## How it works

```mermaid
flowchart LR
    person([Person in Mattermost]) -->|"DM or @mention,<br/>Accept / Reject"| plugin

    subgraph mm [Mattermost]
        plugin["Agents plugin<br/>one bot per coworker<br/>LLM tool loop"]
    end

    plugin <-->|prompt and tool calls| llm[(OpenAI)]
    plugin -->|"tool call + who is asking<br/>and in which channel"| guard

    subgraph ours [Our app: FastAPI + Celery]
        guard["4 MCP servers + Guard<br/>scope, permissions,<br/>denylist, pause, limits,<br/>screening, audit"]
        index[("Knowledge index<br/>Postgres + pgvector<br/>ACLs, ownership, staleness")]
        sync["Sync<br/>webhooks + websocket<br/>→ Celery tasks, crawls"]
    end

    guard -->|search| index
    guard -->|"live checks; writes as the asker:<br/>tickets, wiki pages, draft PRs"| sources
    sources["Gitea · BookStack<br/>Redmine · Mattermost"] -->|changes| sync
    sync --> index

    templates["templates/*.yaml<br/>+ /coworker form"] -->|provision| plugin
```

1. **Coworkers live in the Mattermost Agents plugin.** Each is a bot with its own instructions, model, tools and channel access, created from a YAML template or the `/coworker` form.
2. **The plugin runs the LLM loop and the Accept/Reject UI**, and calls our tools over MCP. A small patch ([plugin-patch/](plugin-patch/)) tells our tools which channel and coworker a call comes from, so the rules below are enforced in code, not left to the model.
3. **Every tool call goes through one guard** ([guard.py](src/foo_coworkers/mcp/guard.py)): trusted context, a registered and unpaused coworker, rate limits, no restricted channel; then results are kept only if they're in the coworker's scope, readable by the asker *and* everyone who will see the reply, and not restricted; screened for prompt injection and sensitive data; one audit row per call.
4. **Every write follows the same steps** ([writes.py](src/foo_coworkers/mcp/writes.py)): target inside scope and not restricted, then a server-computed write key so a retry or a duplicate call writes once, then the reply with a markdown link.
5. **The knowledge index** holds all four systems with each item's permissions, owner and freshness, so a coworker can say "the wiki page says X, but newer chat says it changed" or "billing is owned by team Y, according to CODEOWNERS".
6. **Sync** keeps it current within seconds: webhooks and the Mattermost websocket queue one Celery task per changed item; periodic crawls catch what events miss.

Our code is one async FastAPI app (four fastmcp servers: knowledge, Redmine, Gitea, BookStack; webhooks; the websocket listeners; `/coworker`) plus a Celery worker on Redis (sync, crawls), over SQLAlchemy models in our own Postgres database.

## Run it

Needs Docker with Compose (about 3 GB of free memory, 5 GB with Langfuse), [uv](https://docs.astral.sh/uv/), and an OpenAI API key.

### 1. Start everything

| System | URL | Admin login |
|---|---|---|
| Mattermost (chat) | http://localhost:8065 | `admin` / `Foo-Admin-2026!` |
| Gitea (code) | http://localhost:3000 | `foo-admin` / `Foo-Admin-2026!` |
| BookStack (wiki) | http://localhost:6875 | `admin@foo.example` / `Foo-Admin-2026!` |
| Redmine (tickets) | http://localhost:3080 | `admin` / `Foo-Admin-2026!` |
| Langfuse (prompts, traces, evals) | http://localhost:3001 | from `.env` |

Every employee has an account, e.g. `lee.kowalski` / `Foo-User-2026!` (BookStack uses the email, `lee.kowalski@foo.example`).

```sh
docker compose -f docker-compose.langfuse.yml up -d --wait   # Langfuse: the LLM prompts live there
docker compose -p takehome up -d --wait                      # the company's systems and ours; first start restores seed/
uv sync
```

`docker compose -p takehome down -v` resets everything, including our data and the patched plugin. To re-seed only the databases, remove the `pgdata` volume instead: the patched plugin and Mattermost's `config.json` survive; the steps below marked *(after a re-seed)* don't.

### 2. One-off setup

- **Secrets, all in `.env`** (gitignored, `chmod 600`), each value once: `OPENAI_API_KEY`; ours as `FOO_*` (admin password, BookStack API token, Redmine admin API key, `FOO_MCP_SHARED_SECRET`, webhook secrets, Langfuse keys, the `/coworker` token); `FLOWER_BASIC_AUTH`; Langfuse's server secrets. The names are in [settings.py](src/foo_coworkers/settings.py); a missing one stops start-up with its name.
- **Patched Agents plugin:** `plugin-patch/build.sh && plugin-patch/install.sh`.
- **Plugin config** *(after a re-seed: it lives in Mattermost's database)*, System Console → Plugins → Agents: an LLM service named `OpenAI`; MCP on; `enableChannelMentionToolCalling` on; telemetry `otlp` to `host.docker.internal:4317`.
- **Redmine admin API key** *(after a re-seed)*: the seed has none; put the one from `.env` back, or make one (`GET /my/account.json` as admin) and store it in `.env`.
- **The `/coworker` command** *(after a re-seed)*: `uv run python -m foo_coworkers.setup command` on the host, then `docker compose -p takehome up -d`.
- **Mattermost** `ServiceSettings.AllowedUntrustedInternalConnections` = `app`, so the plugin and `/coworker` reach our app by its service name: `python3 .claude/skills/foo-env/scripts/foo_api.py mm PUT /config/patch '{"ServiceSettings":{"AllowedUntrustedInternalConnections":"app"}}'`.
- **The index**, the first time and after `setup reset-db`: `docker compose -p takehome exec worker python -m foo_coworkers.knowledge crawl --full` (~4–5 min). Celery beat keeps it current after that.

### 3. Our services

Part of the same `docker compose -p takehome up -d --wait`, built from the [Dockerfile](Dockerfile) (`docker compose -p takehome build` after a code change, then `up -d` again).

| Service | What it runs |
|---|---|
| `setup` (one-shot) | `python -m foo_coworkers.setup prompts db coworkers`: seeds missing prompts in Langfuse, creates the tables, provisions every coworker (templates and `/coworker` ones; `base_only` templates get no bot), and makes `@assistant` the plugin's default bot (see below) |
| `app` | uvicorn, one worker: `/knowledge/mcp`, `/redmine/mcp`, `/gitea/mcp`, `/bookstack/mcp`, `/hooks/{source}`, `/coworker/...`, `/health`; the Mattermost sync listener and the citation listener |
| `worker` | Celery with beat: one task per changed item, the Mattermost catch-up every minute, incremental and full crawls |
| `register` (one-shot, after `app`) | `python -m foo_coworkers.setup mcp webhooks`: the four MCP servers in the plugin (reads auto-run, writes `ask`), then the Gitea, BookStack and Redmine webhooks |
| `flower` | Celery's dashboard on http://127.0.0.1:5555 (`FLOWER_BASIC_AUTH`): failed and retried tasks |
| `postgres`, `redis` | one Postgres with pgvector for the company's databases and ours (`foo`, `127.0.0.1:5433`); Celery's broker (`127.0.0.1:6379`) |

- The one-shot steps are idempotent and run on every `up`. `app` and `worker` publish no port; the other systems reach the app as `app:8790`. `docker compose -p takehome logs register` shows `error=None` for all four servers once it's done.
- After provisioning new coworkers, `docker compose -p takehome restart app` so the citation listener watches them. `provision` never deletes an agent: after removing a template, delete its agent in System Console → Plugins → Agents.
- **Why `@assistant` is the default bot:** the plugin checks every Accept/Reject against its default bot, not the bot that asked. If that were a coworker limited to a few channels, Accept would fail everywhere else ("Failed to submit tool decisions"). The front door is allowed everywhere except restricted channels (`settings.coworkers.default_bot`).
- Two URLs per system: `mm_url`, `gitea_url`, ... are what people open (every link uses them, `http://localhost:...`); `mm_api_url`, ... are where our code calls (service names in Compose, `localhost` on the host).

## Try it

Log in to Mattermost as `lee.kowalski` (an engineer) and DM `@assistant`: *"Where is customer data stored? Is it still us-east?"* Ask the same as `ada.ali` (not an engineer) and compare the sources each gets.

Then ask for changes. Each shows an Accept card with the exact change (in a channel you then choose Share or Keep private for the result), and the reply links what changed:

| Ask | What happens |
|---|---|
| lee, DM `@devops`: *"Open a pull request in foo/checkout that adds a short Retries section to the README"* | reads the README live, proposes the new file; after Accept a `WIP:` draft PR authored by lee. As `ada.ali` (no Gitea account): refused |
| lee, DM `@assistant`: *"Can you open a pull request in foo/checkout?"* | it has no Gitea tools, so it names `@devops` and where to use it |
| lee, `#help-it`: *"@it-helpdesk file a ticket: my laptop won't charge"*, then *"add a note that I tried another charger and close it"* | a ticket in `it`, then a comment and a status change, by lee |
| `/coworker` → service-desk → pick the Finance book and project → tick *File and update tickets* | `@finance-desk` works at once; `/coworker pause finance-desk` stops it |

The scripted demo asks six read-only questions as different people, then shows live sync (a wiki edit reaching the answer), an injected post coming back withheld and a made-up link being flagged, undoing each change. It makes no writes: those need a person to Accept.

```sh
uv run python -m evals.demo                  # or e.g. `evals.demo 3 7` for scenarios 3 and 7
uv run python -m foo_coworkers.knowledge search "vpn after macos update" --as lee.kowalski   # the index without Mattermost
uv run python -m foo_coworkers.knowledge who-owns billing --as ada.ali
```

## Add a coworker for your team

### From Mattermost: `/coworker`

Type `/coworker` in any channel of the Foo Corp team. The form asks for:

- **Start from:** *Blank* (you write what it does) or a template (its instructions, model and the most it may do), e.g. *service-desk* or *team-assistant*;
- **Instructions:** what it's for and how it should help. Required for Blank (its first sentence is how `@assistant` knows when to hand over to it); for a template, added after its instructions. Our shared rules (cite sources, writes need Accept) always come first;
- **Username** and **display name**;
- **Where it can be used** (empty: DMs and every channel except restricted ones);
- **What it reads:** wiki books, Redmine projects, channels, repositories. Empty means everything you can see. Only what you can see is listed; restricted items never appear and are refused if sent anyway;
- **What it can do:** *File and update tickets*, *Edit wiki pages*, *Open pull requests*. Only the ones its template allows are offered, each off until ticked, and they act only inside what it reads.

You become its owner and it works at once. No YAML is written: it's a row in our database (`coworkers.form_templates`: the template, your picks and ticks), so later `provision` runs keep it, and it can never do more than its template. The owner or a system admin stops it with `/coworker pause <name>` (from then on it only replies that it's paused, and who owns it) and restarts it with `/coworker resume <name>`. For now the form only creates (no edit or delete) and needs no admin approval (D-71, D-78, D-93, D-95). Restart the app afterwards so the citation check watches its replies.

### From a template file

New *kinds* of coworker are YAML files in [templates/](templates/), added by a reviewed pull request; their instructions are a Langfuse prompt. Start from the closest one:

| Template | Good starting point for |
|---|---|
| [service-desk.yaml](templates/service-desk.yaml) | a team's desk: answers from its wiki, files and follows up its tickets (form only) |
| [team-assistant.yaml](templates/team-assistant.yaml) | a team's own Q&A over its sources, with every write available (form only) |
| [it-helpdesk.yaml](templates/it-helpdesk.yaml) | a desk with a bot of its own in one channel |
| [devops.yaml](templates/devops.yaml) | engineering work: repositories, draft pull requests, tickets, runbooks |
| [incident-coordinator.yaml](templates/incident-coordinator.yaml) | a process in one channel: a ticket and a drafted page |

```sh
cp templates/it-helpdesk.yaml templates/finance-desk.yaml     # the file name is the bot's username
```

```yaml
name: finance-desk                 # must match the file name; becomes @finance-desk
display_name: Finance Desk
owner: some.person                 # the accountable human
max_tool_turns: 6
# model: gpt-5.4                   # optional: its own model; default settings.coworkers.model (D-86)
routing: Finance questions and requests. Expenses, invoices, purchase orders.   # what find_coworker shows

channels:                          # where people can use it: all, allow, block or none
  access: allow
  names: [ask-finance]             # globs allowed; a name that matches no channel is an error
users:
  access: all

tools:                             # which of our MCP tools it may call; writes always ask to Accept
  http://app:8790/knowledge/mcp: [search_knowledge, get_document, route_request]
  http://app:8790/redmine/mcp: [create_ticket, update_ticket]
  http://app:8790/bookstack/mcp: [update_page]

scope:                             # where it may read and act; an empty list means the whole source
  sources: [bookstack, redmine, mattermost]
  spaces: [finance]                # BookStack book slugs
  projects: [finance]              # Redmine project identifiers
  channels: [ask-finance]          # Mattermost channel names
  # repos: [foo/billing]           # Gitea repositories

# base_only: true                  # only a starting point in /coworker, no bot of its own

instructions_prompt: coworkers/finance-desk   # its instructions, a Langfuse prompt
```

Write its instructions as a Langfuse text prompt `coworkers/finance-desk` with label `production` (copy `coworkers/it-helpdesk` and keep its rules about sources and doing things). Then:

```sh
docker compose -p takehome build && docker compose -p takehome up -d --wait   # setup provisions it
docker compose -p takehome restart app                                         # citation check watches it
```

What no team can change: the restricted-resources list (admins own it, `DENYLIST` in [settings.py](src/foo_coworkers/settings.py)), that a reply only uses what the asker and the channel can see, that writes run with the asker's rights, and that every write asks to Accept.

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
| [src/foo_coworkers/mcp/](src/foo_coworkers/mcp/) | the four MCP servers, the guard every call goes through (`guard.py`), the shared write steps (`writes.py`), audit, dependencies |
| [src/foo_coworkers/coworkers/](src/foo_coworkers/coworkers/) | templates, provisioning, the registry, the `/coworker` form and pause |
| [src/foo_coworkers/knowledge/](src/foo_coworkers/knowledge/) | connectors, index, ACLs, ownership graph, staleness and conflicts |
| [src/foo_coworkers/sync/](src/foo_coworkers/sync/) | webhook routes, per-item sync, Mattermost listener and catch-up |
| [src/foo_coworkers/security/](src/foo_coworkers/security/) | rate limits, citation check, injection and sensitive-data screening |
| [models.py](src/foo_coworkers/models.py), [settings.py](src/foo_coworkers/settings.py) | every table (the models are the schema), every setting (secrets from `.env`) |
| [llm_prompts/](src/foo_coworkers/llm_prompts/) | first versions of the prompts; Langfuse owns them after seeding |
| [setup/](src/foo_coworkers/setup/) | `python -m foo_coworkers.setup <step>`: `prompts`, `db`, `reset-db`, `coworkers`, `mcp`, `webhooks`, `command` |
| [templates/](templates/) | coworker templates |
| [plugin-patch/](plugin-patch/) | the Agents plugin patch |
| [evals/](evals/) | eval runner (Langfuse experiments), demo script |
| [docs/](docs/) | decisions, trade-offs, progress |
