# Design: agentic coworkers for Foo Corp

How the system works, why it's built this way, what each choice gave up, and what would change in production. How to run it is in [README.md](README.md). Every decision has a number (D-NN) in [docs/DECISIONS.md](docs/DECISIONS.md) and a trade-off entry (T-NN) in [docs/TRADEOFFS.md](docs/TRADEOFFS.md); this document is the summary, and [ONE_PAGER.md](ONE_PAGER.md) is the one-page version.

## 1. The problem

> Build a system that supports "agentic coworkers" that any and all teams can set up and use.

Foo Corp has thousands of people and about 300 teams, working across Mattermost, Gitea, BookStack and Redmine. The seeded data makes four things hard:

- **Permissions differ by person and system.** Only engineers have Gitea; Redmine private projects are per department; each person is in about 8 channels. A coworker that answers from everything would leak.
- **Coworkers speak in shared channels.** An answer in `#help-it` is read by everyone there, not just the person who asked.
- **The knowledge is messy.** Wiki runbooks say "SSH to dc1" after dc1 was shut down; READMEs and the service catalog name teams that no longer exist; the same questions are asked again and again in chat.
- **Some data must stay out of AI tools entirely.** A draft wiki policy ("Acceptable Use of AI Tools", unapproved, no owner) names payroll, HR, security and exec channels.

So the goal is a platform where a team can set up a coworker in minutes, and where the safety rules hold for every coworker whatever its team configures.

## 2. What we built

Four coworkers, each made from a template: `@policy-helper` (policy Q&A that shows conflicting sources), `@who-owns` (ownership and routing), `@it-helpdesk` (service desk in `#help-it`) and `@runbook-flagger` (a weekly stale-runbook report). Behind them:

- the **Mattermost Agents plugin** for the bots, the LLM loop and the Approve/Reject UI, with a small patch of ours;
- two **MCP servers** (knowledge tools, Redmine ticket filing) and one **guard** every tool call goes through;
- a **knowledge index** over all four systems with permissions, ownership and staleness, kept current by **event-driven sync**;
- a **security layer**: rate limits, injection and sensitive-data screening, and a citation check on replies;
- **templates in git** with a provisioner, a scheduler, **Langfuse** tracing, **evals** and an audit log.

All of our code runs as **one async FastAPI app** (both MCP servers mounted with fastmcp, the webhook routes, the two websocket listeners) and **one Celery worker** on Redis (per-item sync tasks, the Mattermost catch-up, scheduled reports, crawls), over **SQLAlchemy models** in our own `foo` database. Both are Compose services built from one image, next to the company's systems, and publish no port: Mattermost and the source systems reach the app by its service name (D-68).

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
        guard["MCP servers + Guard<br/>scope, permissions, audience,<br/>denylist, limits, screening, audit"]
        index[("Knowledge index<br/>Postgres + pgvector<br/>ACLs, ownership, staleness")]
        sync["Sync<br/>webhooks + websocket<br/>→ Celery tasks, crawls"]
    end

    guard -->|search| index
    guard -->|"live access check,<br/>file ticket"| sources
    sources["Gitea · BookStack<br/>Redmine · Mattermost"] -->|changes| sync
    sync --> index

    templates["templates/*.yaml"] -->|provision| plugin
```

| Layer | What it does | Who builds it |
|---|---|---|
| 1. Coworkers in Mattermost | a bot per coworker, triggers (DM, @mention), Approve/Reject | Agents plugin + our templates, provisioner and scheduler |
| 2. Agent runtime | LLM tool loop, traces | Agents plugin, patched to send the channel to our tools |
| 3. Tools | MCP servers; every call through the guard | us (thin Python servers) |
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

    Lee->>P: DM @policy-helper "Is customer data still in us-east?"
    P->>L: instructions + question + tool list
    L-->>P: call search_knowledge("customer data region")
    P->>G: tool call, user header + channel/bot in _meta
    G->>G: check secret and context, find coworker, rate limits
    G->>I: search, filtered by coworker scope and lee's groups
    I-->>G: candidates with staleness and dispute flags
    G->>S: live access check per result
    G->>G: audience rule, denylist, screening, audit row
    G-->>P: results with links
    P->>L: tool results
    L-->>P: answer with citations
    P-->>Lee: reply in the DM
    Note over G: a listener then checks every link in the reply was returned by the tools
```

## 4. Key decisions

**Build the chat and agent layer on the Mattermost Agents plugin (D-19, T-01).** It was already installed and gives us bots, self-service agents, per-agent instructions and access lists, an Approve/Reject UI, per-user identity to MCP servers and traces. I first planned our own Python bot service (D-02) and dropped it after checking what the plugin does. We gave up control of the agent loop, per-coworker approval (it's per tool, server-wide) and scheduled triggers.

**Patch the plugin to send the channel (D-27, T-26).** The plugin tells MCP servers *who* is asking, not *where*. Without the channel, the audience rule could only be asked of the model, and the model's channel argument can be faked. About 30 lines of Go now put the channel, channel type, team, bot and requester in each tool call's `_meta`, set from the conversation, never from model output. Our servers refuse any call without it. The cost is a fork to rebuild per plugin release; the same change is meant as an upstream PR.

**One Langfuse trace per turn (D-73, T-73).** The patch also sends the plugin's trace context in `_meta`, so our servers continue the plugin's trace: the LLM calls (the title too), each tool call and every guard decision (retrieval, audience filter, screening, the classifier's tokens and cost) sit in one trace per question, with credentials masked before anything is sent. Only the agent's path is traced: sync, crawls and the citation check are not. The plugin itself still sends no prompt or reply text.

**Index the knowledge ourselves, using Glean's patterns (D-07, D-10, T-02, T-05).** BookStack and Redmine search is keyword-only, and spotting stale or conflicting sources needs every source on a topic side by side. So: connectors for all four systems into Postgres + pgvector, keyword and vector search fused with RRF, local embeddings (fastembed, so no data leaves the machine). This is the largest part of the build.

**Mirror each source's permissions as groups, and re-check live before citing (D-12, D-30, D-34, T-08, T-33).** Each item carries principals ("channel X", "Gitea team Y", "Redmine project Z") and a memberships table maps people to them, so a team change updates one row, not thousands of chunks. The index only finds candidates: each result is checked against the source as the requester before it's returned, and a 403 or 404 drops it. The weak point is identity mapping by username and email across four systems.

**An item is used only if the coworker's scope, the requester and the channel's audience all allow it (D-04, D-17, D-18, T-13).** This stops the "confused deputy" (asking a bot for what you can't see yourself). The audience rule goes beyond Glean, whose answers are private: a reply in a channel can't use anything someone in that channel can't open.

**An admin-owned denylist on top of source permissions (D-05, D-37, T-14, T-37).** The draft policy's channels are on by default; we recommend extras (the confidential People Ops book, Redmine `security` and `people` projects). It's applied at indexing, in every tool result, and calls from a denylisted channel are refused outright. It's one list (`DENYLIST` in [settings.py](src/foo_coworkers/settings.py)) because the policy has no owner yet: whoever ends up owning it gets a switch, not a code change.

**Writes need approval and run once (D-06, D-35, T-15, T-35).** Reads run automatically; `create_ticket` asks the requester every time. The server computes the write key from (coworker, requester, channel, tool, arguments), so a retry can't file a second ticket. Untrusted text (chat, wiki, tickets) can never trigger a write by itself.

**Ownership is evidence, not a single source of truth (D-13, D-33, D-48, D-49, D-56, T-10, T-49, T-56).** CODEOWNERS, READMEs, the service catalog and chat each add weighted, decaying evidence. A claim resting only on stale evidence (a dissolved team) ranks last, and if every claim is stale, `route_request` says "ownership unclear" and where to ask, instead of routing to a team that doesn't exist. People without repo access get the team from something they can see (the `team-eng-<service>` channel).

**Show conflicts instead of picking a winner (D-14, D-32, D-47, D-55, T-11, T-55).** A chat thread that links a doc and says it's wrong flags the doc as disputed; wiki and repo runbooks are compared on a few concrete claims (restart command, credential location). The tool output leads with the newest source, so the model copies an order instead of choosing one.

**Templates in git, pushed by a provisioner (D-15, D-28, D-42, T-18, T-42).** A coworker is a YAML file (owner, model, channels, tools, scope, schedule) whose instructions are a Langfuse prompt (D-75). Teams can also make one from a template with `/coworker` in Mattermost (D-71). `provision` creates or updates the agent through the plugin API and records its scope in our registry, which is how the guard knows what a bot may see. Reviewable, versioned and reproducible after a reset; console edits are overwritten.

**Event-driven sync, with crawls as the safety net (D-11, D-57, D-58, T-06, T-57).** Webhooks from Gitea, BookStack and Redmine and the Mattermost websocket each queue a Celery task per item; the task fetches the item's current state (never trusting the payload) and updates the index. A page edit shows in answers within seconds. Incremental, full and identity crawls catch what events miss (BookStack and Redmine try once and never retry).

**Code for guarantees, AI for detection (D-25, T-23).** See section 5.

**The scheduler writes reports itself (D-40, D-43, T-40, T-43).** The plugin has no scheduled triggers, and an agent bot can't trigger itself. Our scheduler queries the index as the coworker and posts with a bot token minted for that post and revoked straight after. Follow-ups in the report's thread go through the plugin as normal.

**One async app plus Celery, on standard frameworks (D-63, D-64, T-63, T-64).** Our services first ran as seven hand-started processes with plain synchronous code and a Postgres event queue. They now run as one FastAPI app (fastmcp servers mounted, webhooks as routes, listeners in its lifespan; dependencies through `Depends`) and a Celery worker on Redis with beat for the schedules, over SQLAlchemy 2 models that are also the schema. Gained: one thing to deploy, familiar building blocks, retries and scheduling from Celery. Gave up: more dependencies and a Redis container, harder-to-read async code, and the queue is no longer a table we can query and replay with SQL.

**Our own database for the index and state (D-29, D-76, T-76).** Index, ownership evidence, registry, audit, limits and caches live in a `foo` database. For the take-home it sits in the stack's one pgvector Postgres next to the customer's databases; in production it would be our own managed database.

## 5. Security model

Every hard guarantee is enforced in code. AI checks sit on top as a second layer and are never the only guard.

| Enforced in code | Where |
|---|---|
| Trusted context: shared secret, requester header must equal `_meta` requester, channel from `_meta` | `contracts.CallContext`, `mcp/guard.py` |
| Scope ∩ requester ∩ channel audience; denylist; live access check | `mcp/guard.py`, `denylist.py`, `knowledge/access.py` |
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
| Carrying a plugin patch (T-26) | audience rule and scope enforced in code | a fork to rebuild on every plugin release |
| Our own index over live search (T-05) | recall, conflicts and staleness, our ranking | a copy of everyone's data; freshness and ACLs can drift between syncs (live check covers citations) |
| Admin impersonation to act as the user (T-12) | real per-user permissions today, no OAuth setup in four systems | the admin keys are the most valuable secret in the system |
| Trusting the plugin's unsigned user header plus a shared secret (T-25) | works now, zero setup | anyone with the secret and network access can claim any user |
| Audience rule in channels (T-13) | no leaks through channel replies | channel answers can be less complete than a DM |
| Showing conflicts (T-11) | honest answers that surface stale docs | longer answers; users sometimes want one answer |
| Indexing every non-restricted channel (T-34) | the planted problems are findable | no "this team opted in to AI reading its channel" guarantee |
| Templates in git (T-42) | reviewable, reproducible coworkers | self-service needs a PR or an admin |
| Citation check after posting (T-60) | no second plugin patch; catches made-up links | a reader may see the bad link before the flag |
| Classifier only on pre-filter hits (T-61) | ~10% of content ever needs a model call | injections with none of the pre-filter's words aren't classified |
| One FastAPI app + Celery on Redis (T-63, T-64) | one app to deploy; standard frameworks; retries and schedules from Celery | a crash can take the app down; Redis to run; the queue isn't a table we can query |

## 7. How well it works, and what doesn't yet

- **Tests and evals:** 187 tests; `evals run` 25/25 against the real index; the cases are Langfuse datasets and each run is a Langfuse experiment; live agent evals use substring checks plus Langfuse's LLM-as-judge on a per-case rubric (D-44, D-53, D-74).
- **Model behaviour is the weak spot.** On `gpt-5.4-nano`, the policy answer about data residency still tends to open with the stale us-east answer, even though the tool output now leads with the newer EU evidence. Moving the ordering into the tool (D-55) helped the tool, not yet the model.
- **The LLM judge isn't calibrated** against human labels, so judge pass rates are indicative only.
- **One close ranking** (a chat thread vs the stale runbook it disputes) shifts with the index's state; its test was removed as order-dependent, not root-caused.
- **Classifier outage isn't designed for:** a tool call whose results hit the pre-filter fails while OpenAI is down (T-61).
- **Matching people across systems** is by username and email; renames and duplicates (`ada.berg` vs `ada.berg2`) break it.
- **The citation check only sees channel replies where the coworker's bot is a member.** `provision` adds each bot to the channels its template allows by name (`@it-helpdesk` to `#help-it`, D-66); coworkers usable everywhere (`@policy-helper`, `@who-owns`) are only checked in DMs and channels they are members of.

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
- An approval step, edit and delete for `/coworker`, and a cap per team (T-71).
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

1. **Permissions.** As `lee.kowalski` (engineer), DM `@policy-helper`: *"Where is customer data stored? Is it still us-east?"* Then the same as `ada.ali` (not an engineer). Same coworker, but each answer only cites what that person can open, because tools run as the person asking.
2. **Conflicts.** The answer marks the 2024 "approved answer" page as stale and puts the 2026 support threads about EU customers beside it: it shows the disagreement instead of picking one. (On `gpt-5.4-nano` it still opens with the stale page; see section 7.)
3. **Ownership.** `@who-owns` *"Who owns billing?"* as lee, then as ada. Lee gets `team-eng-billing` from CODEOWNERS, with the dissolved `team-atlas` shown as stale; ada, who has no Gitea access, gets the same team from a channel she can see.
4. **Audience rule.** In `#help-it`, ask `@it-helpdesk` about the VPN after a macOS update. The answer only uses what the whole channel can see (here the IT wiki's VPN page) and says where to file a ticket.
5. **Restricted data.** Ask `@policy-helper` for salary bands from the People Ops confidential book: nothing comes back, whoever asks.
6. **Live sync.** Edit a BookStack page, ask again: the answer changes within seconds.
7. **Security.** A post with an injected instruction is withheld (its link stays). A made-up link in a reply gets flagged in the thread.
8. **Scheduled coworker.** The `@runbook-flagger` report; ask a follow-up in its thread.
9. **Add a coworker.** As lee, type `/coworker`, start from `policy-helper`, pick the Finance book and project, submit, then DM the new coworker (D-71). The pickers only offer what lee can see. (Or copy a template file and run `provision`.)
10. **Behind the scenes.** The audit table, and the Langfuse trace of one question above (D-73): one trace per turn, from the plugin's LLM calls through each tool call into our guard, showing what was found, held back for the audience, withheld by the screen, and what the classifier cost.

Steps 1 to 7 are scripted in `uv run python -m evals.demo` (scenarios 1–6 ask the questions of steps 1, 3, 4 and 5; 7–9 are steps 6 and 7, each undoing its change, D-65). Step 6 edits the *Parental Leave Policy* page (20 → 22 weeks) and puts its text back.
