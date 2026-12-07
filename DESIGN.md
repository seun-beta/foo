# Design: agentic coworkers for Foo Corp


**4 MCP servers, 15 tools.** Reads run automatically; writes need Accept.

**foo-knowledge** (6 reads, from the index)
- `search_knowledge`: search all four systems
- `find_conflicts`: sources that disagree, with dates
- `get_document`: one full document, live-checked
- `who_owns`: ownership evidence
- `route_request`: which team and channel to ask
- `find_coworker`: which coworker can help here

**foo-redmine** (2 writes)
- `create_ticket`
- `update_ticket`

**foo-gitea** (3 reads, 2 writes)
- `get_file`, `list_pull_requests`, `get_pull_request`
- `open_pull_request` (draft), `comment_on_pull_request`

**foo-bookstack** (2 writes)
- `update_page` (find and replace, must match exactly once)
- `create_page`

**One line to say:** "One knowledge server for reading across everything, and one thin write server per system. Every tool runs as the asker and goes through the same guard."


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

