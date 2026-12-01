# Design: agentic coworkers for Foo Corp

How the system works, why it's built this way, what each choice gave up, and what would change in production. How to run it is in [README.md](README.md). Every decision has a number (D-NN) in [docs/DECISIONS.md](docs/DECISIONS.md) and a trade-off entry (T-NN) in [docs/TRADEOFFS.md](docs/TRADEOFFS.md); this document is the summary, and [ONE_PAGER.md](ONE_PAGER.md) is the one-page version.

## 1. The problem

> Build a system that supports "agentic coworkers" that any and all teams can set up and use.

Foo Corp has thousands of people and about 300 teams, working across Mattermost, Gitea, BookStack and Redmine. The seeded data makes four things hard:

- **Permissions differ by person and system.** Only engineers have Gitea; Redmine private projects are per department; each person is in about 8 channels. A coworker that answers from everything would leak.
- **Coworkers speak in shared channels.** An answer in `#help-it` is read by everyone there, not just the person who asked.
- **The knowledge is messy.** Wiki runbooks say "SSH to dc1" after dc1 was shut down; READMEs and the service catalog name teams that no longer exist; the same questions are asked again and again in chat.
- **Some data should stay out of AI tools entirely** (payroll, HR cases, security, exec). The seed even has a draft wiki policy naming such channels; it's unapproved and has no owner, so we treat it as customer content, not a requirement: the denylist is our own safe default (D-05).
- **Coworkers must do work, not only answer.** Teams want a bot that files and updates tickets, fixes a wiki page or opens a pull request, safely.

So the goal is a platform where a team can set up a coworker in minutes, choose what it may do, and where the safety rules hold for every coworker whatever its team configures. **Requirements come from the task; the seeded content (stale runbooks, ownership arguments, the draft policy) is demo and eval material that shows the general features cope with messy data.**

## 2. What we built

A **front door** and **team coworkers** (D-77, D-85), modelled on Glean's Assistant routing to specialised agents:

- `@assistant`, in every channel except restricted ones: answers anything (policies, ownership, where things are, with conflicts and stale sources shown), files and updates tickets, fixes wiki pages, and names the team coworker that fits better;
- starter agents: `@devops` (repositories, draft pull requests, eng tickets, runbooks), `@pr-helper` (the review queue), `@incident-coordinator` (incident ticket and postmortem draft), `@support-escalation` (customer problem → eng bug, as the support agent) and `@it-helpdesk` (the IT desk in `#help-it`);
- **`/coworker`**: any team makes its own **from Blank with its own instructions** or from a starting template (Service desk, Team assistant, ...) and **ticks what it may do** (tickets, wiki edits, pull requests; each off until ticked, D-78); the owner can pause it at once (D-84).

Behind them:

- the **Mattermost Agents plugin** for the bots, the LLM loop and the Approve/Reject UI, with a small patch of ours;
- four **MCP servers** (knowledge; Redmine, Gitea and BookStack writes) and one **guard** every tool call goes through; every write follows the same steps (D-79);
- a **knowledge index** over all four systems with permissions, ownership and staleness, kept current by **event-driven sync**;
- a **security layer**: rate limits, injection and sensitive-data screening, and a citation check on replies;
- **templates in git** with a provisioner, **Langfuse** tracing, **evals** and an audit log.

All of our code runs as **one async FastAPI app** (four MCP servers mounted with fastmcp, the webhook routes, the two websocket listeners, `/coworker`) and **one Celery worker** on Redis (per-item sync tasks, the Mattermost catch-up, crawls), over **SQLAlchemy models** in our own `foo` database. Both are Compose services built from one image, next to the company's systems, and publish no port: Mattermost and the source systems reach the app by its service name (D-68).

## 3. Architecture

```mermaid
flowchart LR
    person([Person in Mattermost]) -->|"DM or @mention"| plugin

    subgraph mm [Mattermost]
        plugin["Agents plugin<br/>one bot per coworker<br/>LLM tool loop"]
    end

    plugin <-->|prompt and tool calls| llm[(OpenAI)]
    plugin -->|"tool call + who is asking<br/>and in which channel"| guard

    subgraph ours [Our app: FastAPI + Celery]
        guard["MCP servers + Guard<br/>scope, permissions,<br/>denylist, limits, screening, audit"]
        index[("Knowledge index<br/>Postgres + pgvector<br/>ACLs, ownership, staleness")]
        sync["Sync<br/>webhooks + websocket<br/>→ Celery tasks, crawls"]
    end

    guard -->|search| index
    guard -->|"live checks; writes as the asker:<br/>tickets, wiki pages, draft PRs"| sources
    sources["Gitea · BookStack<br/>Redmine · Mattermost"] -->|changes| sync
    sync --> index

    templates["templates/*.yaml"] -->|provision| plugin
```

| Layer | What it does | Who builds it |
|---|---|---|
| 1. Coworkers in Mattermost | a front door + team coworkers, triggers (DM, @mention), Approve/Reject, `/coworker` with capabilities, pause | Agents plugin + our templates, provisioner and form |
| 2. Agent runtime | LLM tool loop, traces | Agents plugin, patched to send the channel to our tools |
| 3. Tools | four MCP servers (read and write); every call through the guard, every write through the same steps | us (thin Python servers) |
| 4. Knowledge | connectors, hybrid index, ACLs, ownership graph, ranking, conflicts | us; most of the engineering, modelled on Glean |
| 5. Governance and ops | denylist, owners, audit, limits, screening, sync health | us |

### One question, end to end

```mermaid
sequenceDiagram
    actor Lee as lee (engineer)
    participant P as Agents plugin
    participant L as OpenAI
    participant G as foo-knowledge + Guard
    participant I as Index
    participant S as Source system

    Lee->>P: DM @assistant "Is customer data still in us-east?"
    P->>L: instructions + question + tool list
    L-->>P: call search_knowledge("customer data region")
    P->>G: tool call, user header + channel/bot in _meta
    G->>G: check secret and context, find coworker, rate limits
    G->>I: search, filtered by coworker scope and lee's groups
    I-->>G: candidates with staleness and dispute flags
    G->>S: live access check per result
    G->>G: scope, denylist, screening, audit row
    G-->>P: results with links
    P->>L: tool results
    L-->>P: answer with citations
    P-->>Lee: reply in the DM
    Note over G: a listener then checks every link in the reply was returned by the tools
```

## 4. Key decisions

**Build the chat and agent layer on the Mattermost Agents plugin (D-19, T-01).** It was already installed and gives us bots, self-service agents, per-agent instructions and access lists, an Approve/Reject UI, per-user identity to MCP servers and traces. I first planned our own Python bot service (D-02) and dropped it after checking what the plugin does. We gave up control of the agent loop, per-coworker approval (it's per tool, server-wide), scheduled triggers and handing a thread from one bot to another.

**One front door that suggests specialists (D-77, T-77).** People shouldn't have to know which of many bots to ask. `@assistant` works everywhere; each template carries a `routing` line, and `find_coworker` lists the others with where they can be used, so the assistant says "ask @devops in #team-eng-checkout". It's a suggestion, not a hidden hand-off (the plugin can't pass a thread between bots): one extra message, but people always know which bot is acting.

**Teams choose what their coworker can do (D-78, T-78).** `/coworker` offers one checkbox per write capability the starting template allows (tickets, wiki edits, pull requests), each off until ticked, with pickers that only list what the creator can see. The coworker is a database row (template + picks + ticks), never more than its template; new starting templates are YAML added by a reviewed PR.

**Patch the plugin to send the channel (D-27, T-26).** The plugin tells MCP servers *who* is asking, not *where*. Without the channel, the denylist and channel-aware checks could only be asked of the model, and the model's channel argument can be faked. About 30 lines of Go now put the channel, channel type, team, bot and requester in each tool call's `_meta`, set from the conversation, never from model output. Our servers refuse any call without it. The cost is a fork to rebuild per plugin release; the same change is meant as an upstream PR.

**One Langfuse trace per turn (D-73, T-73).** The patch also sends the plugin's trace context in `_meta`, so our servers continue the plugin's trace: the LLM calls (the title too), each tool call and every guard decision (retrieval, scope filter, screening, the classifier's tokens and cost) sit in one trace per question, with credentials masked before anything is sent. Only the agent's path is traced: sync, crawls and the citation check are not. The plugin itself still sends no prompt or reply text.

**Index the knowledge ourselves, using Glean's patterns (D-07, D-10, T-02, T-05).** BookStack and Redmine search is keyword-only, and spotting stale or conflicting sources needs every source on a topic side by side. So: connectors for all four systems into Postgres + pgvector, keyword and vector search fused with RRF, local embeddings (fastembed, so no data leaves the machine). This is the largest part of the build.

**Mirror each source's permissions as groups, and re-check live before citing (D-12, D-30, D-34, T-08, T-33).** Each item carries principals ("channel X", "Gitea team Y", "Redmine project Z") and a memberships table maps people to them, so a team change updates one row, not thousands of chunks. The index only finds candidates: each result is checked against the source as the requester before it's returned, and a 403 or 404 drops it. The weak point is identity mapping by username and email across four systems.

**An item is used only if the coworker's scope and the requester both allow it; in a channel the requester decides what is shared (D-04, D-17, D-91, T-91).** This stops the "confused deputy" (asking a bot for what you can't see). We first also required everyone in the channel to be able to read an item (the audience rule, D-18); that made repo work impossible in team channels, so the plugin's Share / Keep private step now leaves that choice to the requester.

**The front door hands actions to team coworkers (D-90, T-90).** `@assistant` answers questions itself and, for an action a team coworker does (a pull request, an incident, a service-desk request), calls `HandOff`: a tool our plugin patch adds. The coworker answers in the same thread as the person who asked, with its own tools and scope, only where that person may use it and it is allowed. That person then keeps talking to it without an @mention: a thread reply straight after a coworker's answer to you goes to that coworker; anyone else still @mentions it (D-94, T-94).

**An admin-owned denylist on top of source permissions (D-05, D-37, T-14, T-37).** The draft policy's channels are on by default; we recommend extras (the confidential People Ops book, Redmine `security` and `people` projects). It's applied at indexing, in every tool result, and calls from a denylisted channel are refused outright. It's one list (`DENYLIST` in [settings.py](src/foo_coworkers/settings.py)) because the policy has no owner yet: whoever ends up owning it gets a switch, not a code change.

**Every write follows the same steps, as the person asking (D-06, D-35, D-79 to D-82, T-15, T-35, T-79, T-82).** Reads run automatically; every write (`create_ticket`, `update_ticket`, `open_pull_request`, `comment_on_pull_request`, `update_page`, `create_page`) asks the requester to Accept, with the exact change in its arguments (ticket fields, the wiki text replaced, the files of the PR). It then runs with *their* rights: Gitea `Sudo` and Redmine switch-user, so the source decides; BookStack can't act as a user, so we check their edit right with the same rules we mirror for reads and write with the admin token (the page history shows Admin; the audit row and the reply name the person). The server computes a write key from (coworker, requester, channel, tool, arguments), so a retry can't write twice; the reply links what changed; undo stays in the source (pull requests are `WIP:` drafts a human merges, tickets keep their journal, pages their revisions). Untrusted text (chat, wiki, tickets) can never trigger a write by itself.

**Ownership is evidence, not a single source of truth (D-13, D-33, D-48, D-49, D-56, T-10, T-49, T-56).** CODEOWNERS, READMEs, the service catalog and chat each add weighted, decaying evidence. A claim resting only on stale evidence (a dissolved team) ranks last, and if every claim is stale, `route_request` says "ownership unclear" and where to ask, instead of routing to a team that doesn't exist. People without repo access get the team from something they can see (the `team-eng-<service>` channel).

**Show conflicts instead of picking a winner (D-14, D-32, D-47, D-55, T-11, T-55).** A chat thread that links a doc and says it's wrong flags the doc as disputed; wiki and repo runbooks are compared on a few concrete claims (restart command, credential location). The tool output leads with the newest source, so the model copies an order instead of choosing one.

**Templates in git, pushed by a provisioner (D-15, D-42, D-85, T-18, T-42).** A coworker is a YAML file (owner, model, channels, tools, scope, routing line) whose instructions are a Langfuse prompt (D-75); `base_only` templates are starting points for `/coworker` with no bot of their own. Teams can also make one from a template with `/coworker` in Mattermost (D-71). `provision` creates or updates the agent through the plugin API and records its scope in our registry, which is how the guard knows what a bot may see. Reviewable, versioned and reproducible after a reset; console edits are overwritten.

**Event-driven sync, with crawls as the safety net (D-11, D-57, D-58, T-06, T-57).** Webhooks from Gitea, BookStack and Redmine and the Mattermost websocket each queue a Celery task per item; the task fetches the item's current state (never trusting the payload) and updates the index. A page edit shows in answers within seconds. Incremental, full and identity crawls catch what events miss (BookStack and Redmine try once and never retry).

**Code for guarantees, AI for detection (D-25, T-23).** See section 5.

**No scheduled coworkers (D-83, T-83).** Nothing acts on its own: no unattended writes, and less code (an earlier weekly stale-runbook report and its scheduler are gone). Stale content is something you ask `@assistant` about; search results carry the staleness flag. Glean-style independent agents (their own scoped identity, an allowlist of background writes) are a production item.

**Owners can stop a coworker at once (D-84, T-84).** `/coworker pause <name>` (owner or admin) sets a flag the guard checks on every call, and re-provisions the agent with no tools and instructions that only say it's paused and who owns it (D-93); `resume` lifts both.

**One async app plus Celery, on standard frameworks (D-63, D-64, T-63, T-64).** Our services first ran as seven hand-started processes with plain synchronous code and a Postgres event queue. They now run as one FastAPI app (fastmcp servers mounted, webhooks as routes, listeners in its lifespan; dependencies through `Depends`) and a Celery worker on Redis with beat for the sync schedules, over SQLAlchemy 2 models that are also the schema. Gained: one thing to deploy, familiar building blocks, retries and scheduling from Celery. Gave up: more dependencies and a Redis container, harder-to-read async code, and the queue is no longer a table we can query and replay with SQL.

**Our own database for the index and state (D-29, D-76, T-76).** Index, ownership evidence, registry, audit, limits and caches live in a `foo` database. For the take-home it sits in the stack's one pgvector Postgres next to the customer's databases; in production it would be our own managed database.

## 5. Security model

Every hard guarantee is enforced in code. AI checks sit on top as a second layer and are never the only guard.

| Enforced in code | Where |
|---|---|
| Trusted context: shared secret, requester header must equal `_meta` requester, channel from `_meta` | `contracts.CallContext`, `mcp/guard.py` |
| Scope ∩ requester; denylist; live access check | `mcp/guard.py`, `denylist.py`, `knowledge/access.py` |
| Tool allowlist per coworker; writes ask every time and run once | templates, `setup/mcp.py`, `mcp/redmine_server.py` |
| Rate limits and budgets per requester (20/min, 500/day) and per coworker | `security/limits.py` |
| Every link in a reply was returned to that requester in that conversation (checked after posting) | `security/citations.py`, `security/listener.py` |
| Known injection and credential patterns withheld | `security/screen.py` |
| Audit row for every tool call; servers refuse to start with readable secret files | `mcp/audit.py`, `security/__init__.py` |

| Detected by AI (reduces risk, guarantees nothing) | Where |
|---|---|
| Prompt injection the patterns don't know, in chat, wiki, ticket and code text | `security/screen.py` classifier, on keyword pre-filter hits only, cached |
| Sensitive data no ACL marks (someone's pay, health, credentials written out) | the same classifier call |

A flagged item is withheld whole; its citation stays so the person can open the source themselves. A scan of all 1,697 indexed documents gave 161 pre-filter hits and 0 classifier flags (after one prompt fix), for a few cents.

## 6. Trade-offs

The full list, with "revisit when" for each, is [docs/TRADEOFFS.md](docs/TRADEOFFS.md). The ones that matter most:

| Chose | Gained | Gave up |
|---|---|---|
| The Agents plugin over our own bot (T-01) | most of layers 1–2 for free | control of the loop; approval per tool, not per coworker; no schedules |
| Carrying a plugin patch (T-26, T-90, T-94) | scope enforced in code; the hand-off; follow-ups without an @mention | a fork to rebuild on every plugin release |
| Our own index over live search (T-05) | recall, conflicts and staleness, our ranking | a copy of everyone's data; freshness and ACLs can drift between syncs (live check covers citations) |
| Admin impersonation to act as the user (T-12) | real per-user permissions today, no OAuth setup in four systems | the admin keys are the most valuable secret in the system |
| Trusting the plugin's unsigned user header plus a shared secret (T-25) | works now, zero setup | anyone with the secret and network access can claim any user |
| Requester decides what a channel sees (T-91) | repo work and hand-offs work in team channels | a careless Share can show content to people who can't read it |
| Showing conflicts (T-11) | honest answers that surface stale docs | longer answers; users sometimes want one answer |
| Indexing every non-restricted channel (T-34) | the planted problems are findable | no "this team opted in to AI reading its channel" guarantee |
| Templates in git (T-42) | reviewable, reproducible coworkers | self-service needs a PR or an admin |
| Citation check after posting (T-60) | no second plugin patch; catches made-up links | a reader may see the bad link before the flag |
| Classifier only on pre-filter hits (T-61) | ~10% of content ever needs a model call | injections with none of the pre-filter's words aren't classified |
| One FastAPI app + Celery on Redis (T-63, T-64) | one app to deploy; standard frameworks; retries and schedules from Celery | a crash can take the app down; Redis to run; the queue isn't a table we can query |

## 7. How well it works, and what doesn't yet

- **Tests and evals:** 213 tests; `evals run` 24/24 against the real index (one case per retired coworker remapped to its successor, the stale-report case archived); the cases are Langfuse datasets and each run is a Langfuse experiment; live agent evals use substring checks plus Langfuse's LLM-as-judge on a per-case rubric (D-44, D-53, D-74).
- **Model behaviour is the weak spot.** On `gpt-5.4-nano`, the policy answer about data residency still tends to open with the stale us-east answer, even though the tool output now leads with the newer EU evidence. Moving the ordering into the tool (D-55) helped the tool, not yet the model.
- **The LLM judge isn't calibrated** against human labels, so judge pass rates are indicative only.
- **One close ranking** (a chat thread vs the stale runbook it disputes) shifts with the index's state; its test was removed as order-dependent, not root-caused.
- **Classifier outage isn't designed for:** a tool call whose results hit the pre-filter fails while OpenAI is down (T-61).
- **Matching people across systems** is by username and email; renames and duplicates (`ada.berg` vs `ada.berg2`) break it.
- **The citation check only sees channel replies where the coworker's bot is a member.** `provision` adds each bot to the channels its template allows by name (`@it-helpdesk` to `#help-it`, `@devops` to every `team-eng-*` channel, D-66); `@assistant`, usable everywhere, is only checked in DMs and channels it is a member of.
- **BookStack edits show Admin as the author** and rely on our copy of BookStack's permission rule (D-82); `page-update-own` isn't modelled, so owners who only have that right are refused.
- **Routing costs an extra message:** the assistant names the coworker; the person asks again.

## 8. What changes in production

**Identity and trust**
- Per-user OAuth to every system instead of admin impersonation (T-12); our MCP servers become OAuth resource servers with Mattermost as the identity provider, so identity is a signed token, not an unsigned header (T-25).
- Identity and groups from SSO/SCIM, not username matching (T-08).
- Upstream the plugin patch and drop the fork; until then rebuild it in CI per plugin release (T-26). Add a pre-post hook so uncited links are blocked, not flagged (T-60).

**Platform**
- An MCP gateway that applies the denylist, audit and limits centrally, so reused third-party MCP servers get the same rules as ours (T-03).
- A Celery result backend and alerts, so failed tasks outlive Flower's in-memory history (T-69). (The app and worker already run as containers with no published port, D-68, and Flower shows failed and retried tasks, D-69.)
- A Mattermost server plugin for full event coverage instead of the catch-up poll (T-16, T-57); a real job queue behind Redmine webhooks (T-20).
- Alerts and dashboards on event lag, failed events, crawl health; tuned crawl cadences.
- Hosted embeddings or a dedicated vector store once scale or retrieval evals need it (T-09).

**Self-service for 300 teams**
- An approval step for write capabilities, edit and delete for `/coworker`, and a cap per team (T-71, T-78).
- Glean-style independent agents for proactive work (their own scoped identity, an allowlist of background writes, an inbox for runs waiting on a person) (T-83); a real hand-off between coworkers (T-77); per-coworker approval policies so high-volume desks can auto-approve low-risk writes (T-79).
- BookStack writes with per-user tokens or OAuth, so the page history names the person (T-82).
- Opt-in indexing per channel once the AI policy is agreed (T-16, T-34); a policy owner for the denylist (T-14).
- Per-team token budgets on top of tool-call limits (T-59); coworker instructions reviewed before they get the `production` label, and exported to git in CI (T-75).

**Quality and safety**
- A labelled set to calibrate the judge; judge runs on sampled production traces (T-53).
- A red-team set for prompt injection through chat, wiki and tickets; measure the classifier's recall, then widen the pre-filter or screen at index time (T-61).
- A classifier-outage path: withhold, or fail over to a second classifier (T-61).
- Retention rules for summaries and traces once Legal answers (T-21); a company-approved trace store (T-22).
- Change-managed upgrades with backups and rollback, not `down -v` (T-04).

## 9. Demo script

Proposed order (each step shows one part of the design):

1. **Front door and permissions.** As `lee.kowalski` (engineer), DM `@assistant`: *"Where is customer data stored? Is it still us-east?"* Then the same as `ada.ali` (not an engineer). Same coworker, but each answer only cites what that person can open, and shows the stale page beside the newer source instead of picking one.
2. **Ownership.** `@assistant` *"Who owns billing?"* as ada: `team-eng-billing` from a channel she can see, with the dissolved `team-atlas` shown as stale.
3. **Hand-off.** As an engineer in `#team-eng-checkout` (casey.lopez), ask `@assistant` to open a pull request: it hands it to `@devops`, which answers in the same thread with the Accept card (D-90). Ask the same in `#town-square`: `@assistant` says `@devops` isn't available there and where to ask.
4. **A pull request, as the asker.** In `#team-eng-checkout`, `@devops` *"Open a pull request in foo/checkout that adds a short Retries section to the README"*. The Accept card shows the files; after Accept the reply links a `WIP:` draft authored by lee. The same as ada is refused: she has no Gitea account (D-80).
5. **A wiki fix.** `@assistant`, as an engineer who can edit the handbook: *"The identity runbook still says to SSH to dc1, replace that step with kubectl rollout restart"*: Accept shows the exact find → replace; the page changes and a re-ask cites the new text (D-82).
6. **Tickets.** In `#help-it`, `@it-helpdesk` *"File a ticket: my laptop won't charge"*, then *"add a note that I tried another charger and close it"* (D-81). In `#support-escalations`, a support agent asks `@support-escalation` to escalate a bug to eng: Redmine decides whether they may.
7. **Channels and restricted data.** In `#help-it` the asker chooses Share or Keep private before the answer appears (D-91); salary bands from the confidential book never come back, whoever asks.
8. **A team makes its own.** As a Finance lead, `/coworker` → Service desk → pick the Finance book and project → tick "File and update tickets" → `@finance-desk` works at once (D-78). Then `/coworker pause finance-desk` (D-84).
9. **Live sync and security.** Edit a BookStack page, ask again: the answer changes within seconds. A post with an injected instruction is withheld (its link stays); a made-up link in a reply gets flagged.
10. **Behind the scenes.** The audit table (one row per call, writes with their result), and the Langfuse trace of one question (D-73).

`uv run python -m evals.demo` scripts the read-only steps (1–3, 7, 9), undoing each change it makes (D-65). The writes (4–6, 8) are clicked in Mattermost: they need a person to Accept.
