# Design: agentic coworkers for Foo Corp

What was built, the decisions behind it, what each one gave up, and what I'd change in production. How to run it: [README.md](README.md). The short version: [ONE_PAGER.md](ONE_PAGER.md). The demo: [DEMO.md](DEMO.md).

## 1. The problem

> Build a system that supports "agentic coworkers" that any and all teams can set up and use.

Foo Corp has thousands of people in about 300 teams, working across Mattermost, Gitea (code), BookStack (wiki) and Redmine (tickets). Five things make this hard:

- **Permissions differ by person and system.** Only engineers have Gitea accounts, Redmine projects are private per department, and each person is in about 8 channels. A bot that answers from everything leaks.
- **Coworkers speak in shared channels.** Everyone in the channel reads the answer, not only the person who asked.
- **The knowledge is messy.** Runbooks still say "SSH to dc1" after dc1 was shut down, READMEs name teams that no longer exist, and the same question is asked again and again.
- **Some data must stay out of AI tools** (payroll, HR cases, security, exec).
- **Coworkers must do work, not only answer:** file tickets, fix a wiki page, open a pull request, all safely.

Requirements come from the task. The seeded mess (stale runbooks, ownership disputes, a draft AI policy) is demo and eval material, not a spec.

## 2. What it is

- **One front door, `@assistant`**, in every channel except restricted ones and in DMs. It answers anything (policies, ownership, where things are), files and updates tickets, and fixes wiki pages. For work a team coworker does, it **hands the thread to that coworker**.
- **Team coworkers.** The starter set is `@devops` (draft PRs, eng tickets, runbooks), `@pr-helper` (review queue), `@incident-coordinator`, `@support-escalation` and `@it-helpdesk`.
- **`/coworker` lets any team make its own in a minute.** You start from Blank with your own instructions, or from a template (Service desk, Team assistant, ...). You pick what it reads and **tick what it may do** (tickets, wiki edits, pull requests); every write is off until ticked. You become its owner, and `/coworker pause <name>` stops it at once.
- **Every write takes the same steps.** An Accept card shows the exact change. The change runs with the asker's rights and happens once even if retried. The reply links what changed, and undo stays in the source (draft PRs a human merges, ticket journals, page revisions).

| System | Reads | Writes (each needs Accept) | Runs as |
|---|---|---|---|
| Gitea | files and pull requests, live | draft PR from a new branch; PR comment | the asker (`Sudo`) |
| Redmine | through the index | create and update tickets | the asker (switch-user) |
| BookStack | through the index | replace text in a page; create a page | admin token, after our check of the asker's edit right |
| Mattermost | through the index | none | n/a |
| All | `search_knowledge`, `find_conflicts`, `who_owns`, `route_request`, `find_coworker` | | asker's rights ∩ coworker's scope |

A new *kind* of coworker is a YAML file in [templates/](templates/) (owner, channels, tools, scope, a routing line) plus a Langfuse prompt with its instructions. It goes in through a reviewed PR.

## 3. Architecture

```mermaid
flowchart LR
    person([Person in Mattermost]) -->|"@mention or DM<br/>Accept / Reject<br/>/coworker"| plugin

    subgraph mm [Mattermost]
        plugin["Agents plugin + our patch<br/>one bot per coworker<br/>LLM tool loop, Accept UI, hand-off"]
    end

    plugin <-->|prompts, tool calls| llm[(OpenAI)]
    plugin -->|"MCP tool call<br/>+ user, channel, bot in _meta"| guard

    subgraph app [Our FastAPI app]
        guard["4 MCP servers<br/>knowledge · Redmine · Gitea · BookStack<br/>→ one guard on every call"]
        form["/coworker form<br/>+ provisioner"]
    end

    subgraph data [Our data]
        index[("Postgres + pgvector<br/>index, ACLs, ownership,<br/>registry, audit")]
    end

    subgraph bg [Celery worker on Redis]
        sync["per-item sync<br/>+ crawls"]
    end

    guard -->|search| index
    guard -->|"live access check<br/>writes as the asker"| sources["Gitea · BookStack<br/>Redmine · Mattermost"]
    sources -->|"webhooks, websocket"| sync
    sync --> index
    form -->|"create / update agents"| plugin
    templates["templates/*.yaml"] --> form
    plugin -.->|traces| langfuse[(Langfuse<br/>prompts, traces, evals)]
    guard -.->|traces| langfuse
```

| Layer | What | Who builds it |
|---|---|---|
| Coworkers in chat | bots, triggers, Accept/Reject, `/coworker`, pause | Agents plugin, plus our templates, form and provisioner |
| Agent runtime | LLM tool loop, hand-off, traces | Agents plugin, plus our patch (~400 lines of Go incl. tests) |
| Tools | 4 MCP servers; one guard; one write contract | us |
| Knowledge | connectors, hybrid index, ACLs, ownership, conflicts, sync | us (most of the work, modelled on Glean) |
| Governance and ops | denylist, owners, audit, limits, screening, citation check, traces, evals | us |

All our code is **one async FastAPI app** and **one Celery worker**, using SQLAlchemy models in our own Postgres database. Both run in one Docker Compose stack next to the company's systems.

### A write, end to end

```mermaid
sequenceDiagram
    actor Casey as casey (engineer)
    participant A as @assistant (plugin)
    participant D as @devops (plugin)
    participant G as Gitea MCP + guard
    participant S as Gitea

    Casey->>A: in #team-eng-checkout: "open a PR adding a Retries section to the README"
    A->>D: HandOff (same thread, as casey)
    D->>G: get_file(foo/checkout, README.md)
    G->>G: trusted context, coworker, limits, denylist, scope, casey's rights
    G->>S: read as casey (Sudo)
    G-->>D: file
    D-->>Casey: Accept card with the exact files
    Casey->>D: Accept
    D->>G: open_pull_request(...)
    G->>G: same checks + write key (runs once)
    G->>S: branch + WIP draft PR, as casey
    G-->>D: link
    D-->>Casey: Share / Keep private, then reply with the PR link
    Note over G: one audit row per call · one Langfuse trace per turn
```

## 4. Key design decisions

1. **Build on the Mattermost Agents plugin, don't write a bot.** It was already installed and gives bots, self-service agents, access lists, the Accept/Reject UI, per-user identity to MCP servers, and traces. I first planned my own Python bot service and dropped it after reading the plugin's code.
2. **Patch the plugin rather than trust the model.** The plugin tells MCP servers *who* is asking, not *where*, and a channel name the model passes can be faked. Our patch puts channel, team, bot and requester in each tool call's `_meta`, taken from the conversation itself. The patch also adds the `HandOff` tool, follow-up replies without an @mention, and input/output on trace spans.
3. **One front door that hands off to team coworkers.** People learn one name. `@assistant` answers itself and passes actions to the coworker that does them, in the same thread, only where that coworker is allowed.
4. **Teams choose what a coworker can do, not only what it reads.** `/coworker` offers the writes its template allows, all off by default. A coworker is a database row (template, picks and ticks) and can never do more than its template. The platform is the product: most of the 300 teams' coworkers will be ones we never write.
5. **Access = the coworker's scope ∩ the asker's rights**, re-checked live in the source before anything is returned. This stops the confused deputy (asking a bot for what you can't open). **In a channel, the asker decides what is shared** (the plugin's Share / Keep private). I first required everyone in the channel to be able to read each source, which made repo work impossible in team channels.
6. **An admin-owned denylist on top.** Restricted channels, the confidential People Ops book, and the Redmine `security` and `people` projects are never indexed, returned or acted on, and calls from a restricted channel are refused. It's one list in `settings.py`, so a future policy owner gets a switch, not a code change.
7. **Writes run as the asker where the source allows it.** Gitea uses `Sudo` and Redmine uses switch-user, so the source's own permissions decide. BookStack can't act as a user, so we check the edit right with the same rules we mirror for reads, then write with the admin token.
8. **Our own index, on Glean's patterns.** BookStack and Redmine search is keyword-only, and spotting a stale runbook needs every source on a topic side by side. Postgres + pgvector, keyword and vector search fused with RRF, and local embeddings, so no data leaves the machine. Each item carries its source's permissions as group principals, so a team change is one row. Fast-changing fields (a ticket's status, dates, owner) are columns returned with each result, not embedded text, so "is it still open?" is answerable without re-embedding.
9. **Ownership is evidence, not one source of truth.** CODEOWNERS > README > service catalog > chat, each weighted and decaying with age. A claim backed only by stale evidence (a dissolved team) ranks last; if every claim is stale, the answer is "ownership unclear, ask in X".
10. **Show conflicts instead of picking a winner.** A chat thread that says a doc is wrong flags the doc, and wiki and repo runbooks are compared on concrete claims. Tool output leads with the newest source, so the model copies an order instead of choosing.
11. **Event-driven sync, crawls as the safety net.** Webhooks and the Mattermost websocket queue one Celery task per item. The task fetches current state and never trusts the payload. Changes show in answers within seconds, and crawls catch what events miss (BookStack and Redmine never retry a webhook).
12. **Code enforces, AI only detects.** Identity, permissions, the denylist, approvals, write keys, rate limits and the citation check are code. An LLM classifier for prompt injection and sensitive data is a second layer, never the only guard. The citation check guards against links that lead out of Foo Corp: links into our four systems pass (they check access when opened), and any other link is flagged unless a person wrote it in the thread or it's in the coworker's instructions. I first required every link to be one a tool had returned to that person, but it flagged the plugin's own docs.mattermost.com line and links the model built from real ones (a repo's `/pulls`) on almost every reply.
13. **Templates in git, instructions in Langfuse.** Templates are reviewable and reproducible after a reset; instructions can be edited and rolled back without a deploy. Every LLM call, tool call and guard decision lands in one trace per question.
14. **Nothing runs on a schedule.** There are no unattended writes, and that's less code. You ask about stale content; you don't get a weekly report.

## 5. Security model

| Guarantee (code) | Where |
|---|---|
| Trusted context: shared secret; user header must match `_meta`; channel from `_meta` | `contracts.py`, `mcp/guard.py` |
| Scope ∩ asker; denylist; live access check per result | `mcp/guard.py`, `denylist.py`, `knowledge/access.py` |
| Every write asks first, runs as the asker, and runs once | `mcp/writes.py`, the plugin's tool approval |
| Rate limits per person (20/min, 500/day) and per coworker | `security/limits.py` |
| Every link in a reply points into our systems, or a person gave it (checked after posting) | `security/citations.py` |
| Owner pause; one audit row per call | `coworkers/form.py`, `mcp/audit.py` |

| Detection (AI, a second layer) | Where |
|---|---|
| Prompt injection and sensitive data in chat, wiki, ticket and code text; only items that hit a keyword pre-filter are classified (~10%), and a flagged item is withheld whole, with its link | `security/screen.py` |

## 6. Trade-offs

| Chose (over) | Gained | Gave up | Revisit when |
|---|---|---|---|
| Agents plugin (own bot) | most of the chat and agent layer for free | control of the loop; approval per tool server-wide, not per coworker; no schedules | need per-coworker approval or triggers |
| A plugin patch (DB lookups or trusting the model) | channel rules, hand-off and follow-ups enforced in code | a fork to rebuild on every plugin release | upstream merges it |
| Our own index (live search) | recall, conflicts, staleness, our ranking | a copy of everyone's data; drift between syncs (live checks cover what's returned) | scale beyond pgvector |
| Admin impersonation (per-user OAuth) | real per-user permissions today, no OAuth setup in four systems | the admin keys are the most valuable secrets in the system | production |
| Unsigned user header + shared secret (OAuth with Mattermost as IdP) | works with zero setup | anyone with the secret and network access can claim any user | production |
| Asker decides what a channel sees (everyone-can-read rule) | repo work and hand-offs work in team channels | a careless Share can show content to people who can't read it | a team needs a hard guarantee: a per-channel switch |
| Accept on every write (auto-approve low risk) | nothing changes without a person; Accept/Reject ratio as a quality signal | friction for high-volume desks | per-coworker approval policies |
| `/coworker` with no approval (PR or admin approval) | a team is live in a minute, never beyond its template | no review of who gets which write; no edit or delete yet | more than a few teams |
| BookStack writes via admin token after our check | wiki edits without per-user tokens | page history shows Admin; our code decides, not BookStack | per-user tokens |
| Show conflicts (pick a winner) | honest answers that surface stale docs | longer answers | detection is reliable: "use X (Y is stale)" |
| Index every non-restricted channel (opt-in) | the real problems are findable | no "this team agreed to AI reading its channel" | the AI policy has an owner |
| Citation check after posting (pre-post hook) | no second patch; catches phishing and exfiltration links | a reader may see the bad link before the flag | upstream the patch with a hook |
| Trust every link on our own hosts (only links a tool returned) | no false flags on the plugin's docs link or links the model builds from real ones | made-up internal links aren't flagged (a 404 at worst; evals catch wrong citations) | the pre-post hook exists: then verify internal links exist before sending |
| Classify only pre-filter hits | ~10% of content needs a model call | injections without the trigger words go unclassified; a call fails if the classifier is down | a red-team set to measure recall |
| One FastAPI app + Celery on Redis (several processes) | one thing to deploy; retries and schedules from Celery | Redis to run; a crash takes all tools down; the queue isn't SQL-queryable | a part needs its own scaling |
| Prompts and eval cases edited in Langfuse, seeded from git | edit without a deploy; runs compared side by side | Langfuse is a hard dependency; edits there skip code review until copied back | several environments: promote by label, export in CI |
| No scheduled coworkers | no unattended writes; less code | proactive work (reports, triage, nudges) | independent agents with their own identity |
| Demo logins: every password `admin`, set by bootstrap (the seed's passwords) | log in as anyone in the demo without a cheat-sheet | anyone who reaches localhost can be anyone; admin emails become `admin@example.com` | anything beyond a laptop: SSO |

## 7. What I'd do differently in production

**Identity and trust**
- Per-user OAuth to every system instead of admin impersonation. Our MCP servers become OAuth resource servers with Mattermost as the identity provider, so identity is a signed token, not a header.
- People and groups from SSO/SCIM, not username and email matching (`ada.berg` vs `ada.berg2` breaks today).
- Upstream the plugin patch. Add a pre-post hook so made-up links are blocked, not just flagged.

**Platform**
- An MCP gateway that applies the denylist, audit and limits to third-party MCP servers too.
- A vault with per-service secrets instead of one `.env`; our own managed database (here it shares Postgres with the customer's systems).
- Alerts on sync lag, failed tasks and crawl health; a Celery result backend; a Mattermost server plugin for full event coverage.
- Change-managed upgrades with backups and rollback.

**Self-service at 300 teams**
- Admin approval for write capabilities; edit and delete in `/coworker`; a cap and a token budget per team.
- Per-coworker approval policies, so a desk can auto-approve low-risk writes.
- Independent agents for proactive work: their own scoped identity, an allowlist of background writes, an inbox for blocked runs.
- Opt-in channel indexing once the AI policy has an owner.

**Quality and safety**
- Evals gating CI; a human-labelled set to calibrate the LLM judge, then run it on sampled production traces.
- A red-team set for injection through chat, wiki and tickets; an outage path for the classifier.
- Retention rules for indexed chat and traces, agreed with Legal.

## 8. How well it works

- 218 tests (ruff and mypy strict clean). Evals are Langfuse experiments: **offline 32/33** against the real index, **live 47/48** chatting with the real agents on `gpt-5.4-mini` (substring checks plus an LLM judge on a per-case rubric).
- **Model behaviour is the weak spot.** On small models, the data-residency answer sometimes still opens with the stale "us-east" page, even though the tools list the newer source first. A couple of live cases vary from run to run.
- The LLM judge isn't calibrated against human labels, so its pass rate is indicative only.
- The citation check only sees replies in channels the coworker's bot is a member of.
- BookStack edits show Admin as the author.
