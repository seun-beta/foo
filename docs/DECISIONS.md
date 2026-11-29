# Design decisions

Status: **Accepted** (agreed with the user) · **Proposed** (recommended, not yet confirmed) · **On hold** · **Superseded by D-NN**.
IDs are stable (skills and notes refer to them). Each entry feeds `docs/TRADEOFFS.md` (gained / gave up / revisit when) and the final write-up.

## At a glance

| Layer | What it is | Who builds it | Decisions |
|---|---|---|---|
| 1. Coworkers in Mattermost | setup, one bot per coworker, triggers, approve/reject | **Agents plugin 2.9.0** (D-19 check passed for identity) + our templates and scheduler | D-03, D-15, D-19 |
| 2. Agent runtime | LLM tool loop, scope checks, audience rule, approvals, traces | Agents plugin (+ small patch: channel in `_meta`, D-27) + our rules inside the MCP servers | D-04, D-06, D-18, D-19, D-27 |
| 3. Tools | MCP servers over Mattermost, Gitea, Redmine, BookStack, plus foo-knowledge | Reuse where possible, otherwise thin Python servers | D-16, D-17, D-21 |
| 4. Knowledge (the Glean part) | connectors, hybrid index, group-based ACLs, ownership graph, ranking | **Us (Python)**, most of the engineering | D-07, D-08, D-09, D-11 to D-14 |
| 5. Governance and ops | restricted denylist, owners, audit, health, alerts | Us | D-05, D-06, D-09, D-15 |

| ID | Title | Status |
|---|---|---|
| D-01 | Python | Accepted |
| D-02 | Own Python bot service | Superseded by D-19 |
| D-03 | One bot per coworker | Proposed |
| D-04 | Requester's rights AND coworker's scope | Proposed |
| D-05 | Restricted resources: admin-owned denylist (from a draft wiki policy) | Proposed |
| D-06 | Writes need approval | Proposed |
| D-07 | Index knowledge | Accepted |
| D-08 | Event sources per system | Accepted |
| D-09 | Event pipeline and failure handling | Proposed |
| D-10 | Model on Glean | Accepted |
| D-11 | Glean-style sync (events + incremental + full + identity) | Accepted |
| D-12 | ACLs as group principals + memberships | Accepted |
| D-13 | Ownership and expertise graph | Accepted |
| D-14 | Ranking + conflict display | Proposed |
| D-15 | Coworker governance | Proposed |
| D-16 | Tools as MCP servers | Proposed |
| D-17 | Tool calls run as the requesting user | Proposed |
| D-18 | Audience rule | Proposed |
| D-19 | Build layers 1–2 on the Agents plugin | Accepted (identity ✅; channel via D-27) |
| D-20 | Upgrade the stack | Accepted, done |
| D-21 | Reuse over build | Accepted |
| D-22 | Who an agent is for: team coworkers + service desks | Proposed |
| D-23 | Observability with Langfuse, self-hosted | Accepted |
| D-24 | Evals for every layer | Proposed (user's plan) |
| D-25 | Security: what code enforces vs what AI detects | Proposed (user's plan) |
| D-26 | Clean, production-ready code | Accepted (user's plan; "plainest code, no frameworks" replaced by D-64) |
| D-27 | Get the channel in code: small plugin patch sends it in `_meta` | Accepted (built, verified) |
| D-28 | First build: four coworker templates | Accepted |
| D-29 | Our index in its own pgvector container | Accepted |
| D-30 | What we index and how ACLs mirror each source | Proposed (WS-1) |
| D-31 | Ranking: RRF fusion, signals nudge but never bury | Proposed (WS-1) |
| D-32 | Staleness and chat-dispute signals; conflicts from disputes and owner disagreement | Proposed (WS-1) |
| D-33 | Ownership evidence: weights, noisy-OR, decay, ACL-filtered evidence | Proposed (WS-1) |
| D-34 | Live check per citation; first build indexes every non-restricted channel | Proposed (WS-1) |
| D-35 | Write idempotency key computed by the server | Proposed (WS-2) |
| D-36 | Reuse checks: our own thin Redmine write server; no Gitea server yet | Proposed (WS-2) |
| D-37 | Refuse tool calls made from a denylisted channel | Proposed (WS-2) |
| D-38 | MCP servers listen on 127.0.0.1 with Host-header checks | Superseded by D-68 (a Compose service with no published port; Host checks stay) |
| D-39 | Audit log: one row per tool call in foo-db | Proposed (WS-2) |
| D-40 | Scheduled runs: our scheduler queries the knowledge layer and posts as the coworker (not `activate_ai`) | Proposed (WS-3) |
| D-41 | Tracing: Langfuse v4 self-hosted; plugin spans through an OTel Collector; Langfuse SDK for our code | Proposed (WS-3) |
| D-42 | Coworker templates as YAML in git, provisioned through the plugin API, registry in foo-db | Proposed (WS-3) |
| D-43 | Scheduled posts use a bot token minted per post and revoked straight after | Proposed (WS-3) |
| D-44 | Evals: YAML datasets, deterministic checks, scores in Langfuse | Proposed (WS-3) |
| D-45 | Staleness reports list every stale item (`KnowledgeIndex.stale`), not search results | Proposed (lead) |
| D-46 | Result diversity: at most two near-duplicates (same title words, or ≥70% in one container) per result list | Proposed (WS-4) |
| D-47 | Wiki runbook vs repo docs: deterministic claim comparison (restart command, credential location) | Proposed (WS-4) |
| D-48 | Ownership evidence anyone can see: the `team-eng-<service>` team channel | Proposed (WS-4) |
| D-49 | A claim resting only on stale evidence never ranks above a current one | Proposed (WS-4) |
| D-50 | Runbook flagger scope includes chat (the disputes are the conflict signal) | Proposed (WS-5) |
| D-51 | Conflict and ownership evals name the expected document, requester and stale owner | Proposed (WS-5) |
| D-52 | Instructions: newest source first; "ownership unclear" over a stale or dissolved team | Proposed (WS-5) |
| D-53 | LLM judge on live agent cases, next to the substring checks | Proposed (WS-5) |
| D-54 | Settings and prompts layout: `settings.py` + `settings.yaml`, prompts in `prompts/` | Proposed (round 3a) |
| D-55 | Conflict summaries lead with the newest chat; data-built texts in `prompts/knowledge.yaml` | Proposed (WS-6) |
| D-56 | `route_request` gives no route when every visible team claim is stale | Proposed (WS-6) |
| D-57 | Event-driven sync: receiver, queue, worker, Mattermost listener | Proposed (WS-6); queue and worker replaced by Celery (D-64) |
| D-58 | Sync scope: what events don't cover (left to the crawl) | Proposed (WS-6) |
| D-59 | Rate limits and budgets per requester and per coworker, counted in foo-db | Proposed (WS-7) |
| D-60 | Post-hoc citation check: a listener compares each coworker reply's links with the links the guard returned | Proposed (WS-7) |
| D-61 | Prompt-injection screening: code patterns, then a cached LLM classifier on pre-filter hits; flagged items withheld | Proposed (WS-7) |
| D-62 | Sensitive-data hold-back: credential regexes plus the same classifier; flagged items keep only their citation | Proposed (WS-7) |
| D-63 | One FastAPI app runs all our services (MCP servers mounted, webhooks, background threads), one Compose service | Accepted, amended by D-64 |
| D-64 | Framework stack: async, SQLAlchemy 2 ORM, FastAPI `Depends`, fastmcp, Celery on Redis (replaces `sync.events`) | Accepted (user's call) |
| D-65 | Demo steps 6–7 as scripted scenarios that change real data and undo it | Proposed (round 4) |
| D-66 | `provision` adds a coworker's bot to the channels its template allows by name, so the citation check sees its channel replies | Decided in the round 4 brief; Proposed for the `block` limit |
| D-67 | Links in a coworker's own instructions aren't flagged by the citation check | Proposed (round 4) |
| D-68 | Our app and worker as Compose services with no published port; two base URLs per system (calls vs links) | Proposed (round 4; containers decided in the brief) |
| D-69 | Flower for Celery, from our image, on 127.0.0.1 with basic auth | Proposed (round 4; Flower decided in the brief) |
| D-70 | Every secret in one `.env` | Accepted (user's call, 2026-11-29) |
| D-71 | `/coworker` slash command: a team creates a coworker from a template in a Mattermost form | Proposed (round 4; scope of the form decided in the brief) |
| D-72 | Links in a thread's scheduled report count as given to the citation check | Proposed (round 4) |
| D-73 | Tracing: only the agent's path, one Langfuse trace per question (plugin trace context in `_meta`, title call inside the turn), spans for our tools, retrieval, guardrails and classifier, credentials masked | Proposed (user chose "ours + linked", 2026-11-29) |
| D-74 | Evals as Langfuse experiments: cases in Langfuse datasets, our checks as item evaluators, the rubric judge as a Langfuse LLM-as-judge evaluator | Proposed (the user's move, 2026-11-29); amends D-44, D-53 |
| D-75 | LLM prompts in Langfuse prompt management (label `production`), seeded once from Python (`foo_coworkers.llm_prompts`); tool-result texts stay in files | Proposed (user asked to move prompts to Langfuse, 2026-11-29) |

---

## D-01 Language: Python
**Status:** Accepted
**Decision:** Our own code (knowledge layer, MCP servers, scheduler, tooling) is Python. Other languages are fine for *existing* tooling we configure or reuse (D-21).

## D-02 Own Python bot service for Mattermost
**Status:** Superseded by D-19 (the plugin passed the identity check; the channel gap is fixed by D-27).
**What it was:** a standalone Python service using the Mattermost REST API and websocket with bot tokens, including our own agent loop, slash-command setup and approval buttons.
**Why not:** I first dismissed the installed Agents plugin without checking it. After checking, it already does most of this (D-19).

## D-03 Identity: one Mattermost bot account per coworker
**Status:** Proposed
**Decision:** each coworker is its own bot user (e.g. `@checkout-helper`), so the audit trail and permissions are clean. The Agents plugin already creates a bot per agent.
**Alternative:** one shared bot with personas: fewer accounts, but a muddled audit trail.

## D-04 Authorization: the requester's rights AND the coworker's scope
**Status:** Proposed
**Context:** the "confused deputy" problem: someone asks a bot for a private repo, ticket or channel they can't see themselves. Permissions are real and differ per person (Gitea only has engineers; Redmine private projects are per department; people are in about 8 channels each).
**Decision:** an item is used only if it's inside the coworker's configured scope **and** the requesting person can access it in the source system. Enforced by D-12 (index filter), D-17 (live calls as the user) and D-18 (channel audience).
**Production:** a central policy engine.

## D-05 Restricted resources: an admin-owned denylist
**Status:** Proposed
**Provenance (be precise about this):** this is **not in TASK.md**. It comes from the seeded wiki page *"Acceptable Use of AI Tools (DRAFT)"* (BookStack, Company Policies), which is marked **"DRAFT, not approved. Owner: unassigned"**. Its exact rule names **channels only**: "Restricted channels (payroll, HR cases, security, exec) must not be processed by AI tools."
**Decision:** a configurable denylist owned by admins, which teams can't override, applied at ingestion (never indexed), in our MCP servers (never returned) and in agent channel block lists (D-19).
- **On by default (named in the draft):** Mattermost channels `payroll`, `hr-cases`, `security-private`, `exec-private`, `team-exec-*` (the draft says "payroll, HR cases, security, exec"; these are the seed's real names, corrected 2026-11-28 after provisioning caught `hr`/`security` matching nothing).
- **Recommended extras (our extension, not in the draft):** channels `team-fin-payroll` and `team-people-employee-relations`, the BookStack *People Ops - Confidential* book (`people-ops-confidential`), and the Redmine `security` and `people` projects, because they hold the same kinds of data.
- **One list in code:** `src/foo_coworkers/denylist.py` (`DEFAULT_DENYLIST`), imported by ingestion, the MCP servers and the templates.
**Why configurable:** the policy is an unowned draft. Whoever ends up owning it (IT, Legal or Engineering) gets one switchboard, not a code change. This is Glean's "exclude rules" on top of source permissions.

## D-06 Write actions need human approval by default
**Status:** Proposed (the same *draft* wiki policy says action-taking AI "needs an owner and an approval path"; not in TASK.md)
**Decision:** reads run automatically. Writes (post elsewhere, create or update a ticket, comment on a PR, edit the wiki) need Approve/Reject from the person who asked. Each coworker has a named human owner, and every tool call is audit-logged. Untrusted content (chat, wiki, tickets) can carry prompt injection, so it must never be enough on its own to trigger a write. Write tools carry a unique key so retries don't repeat them.
**Constraint if D-19:** the Agents plugin sets approval **per tool, across the whole server** (Ask every time / Auto run in DMs / Auto run everywhere), not per coworker. Default: every write tool is "Ask every time".

## D-07 Knowledge: index it, don't only search live
**Status:** Accepted (the user pushed back on my original "live search only")
**Context:** BookStack and Redmine search is keyword-only. Spotting conflicting or stale sources (the planted traps) needs all sources on a topic side by side.
**Decision:** Postgres + pgvector (in its own container, D-29), combining full-text (BM25-style) and vector search, with a local embedding model (fastembed) so it runs offline and free. Each chunk stores principals (D-12), source, URL, `updated_at`, owner and any "last reviewed" markers. Access is **re-checked live** in the source before anything is cited; a 404 or 403 drops the item and removes it from the index.
**Production:** a hosted embedding model (e.g. Voyage); a dedicated vector store if scale needs it.

## D-08 Event sources per system
**Status:** Accepted (updated after D-20)
| System | Fast path | Notes |
|---|---|---|
| Gitea 1.27 | Native org webhooks, signed | Push payloads list added, modified and removed files. Deliveries are logged (`hook_task`) and can be resent. |
| BookStack v26.09 | Native webhooks: page/chapter/book create, update, delete, move, restore, plus `permissions_update` | **One attempt, no retry**; errors recorded in `last_error`/`last_errored_at`. Book and chapter events are cascaded to their pages ourselves. |
| Redmine 7.0.3 | **Native webhooks** (replaced our planned Ruby plugin) | Issue, wiki_page, version, news, time_entry; created, updated **and deleted**. Comments arrive as `journal` in `issue.updated`. Header `X-Redmine-Signature-256: sha256=<HMAC>`. **No retries, no delivery log**, sent through in-process ActiveJob. Each hook has its own user and an explicit project list, so new projects must be added to the hook. Memberships and users aren't sent. |
| Mattermost 12.1 | Websocket events (posted, edited, deleted, user added or removed) for channels a team opted into | Catch up after a disconnect with `/channels/{id}/posts?since=`. |

**Rule:** on change, re-index; on delete, remove; on permission change, update principals or memberships (D-12).
**Alternatives considered:** polling only (simpler, adds latency, misses deletes); change data capture on the shared Postgres (catches everything, but couples us to internal schemas and needs DB credentials); our own Redmine plugin (no longer needed after the upgrade).
**Production:** a Mattermost server plugin hook for channels the bot isn't in.

## D-09 Event pipeline and failure handling
**Status:** Proposed
- **Events only say what changed:** store (source, type, id, op), then fetch the current state from the API. Processing is idempotent and order doesn't matter. Older data never overwrites newer (compare `updated_at`).
- **The receiver** only checks the signature or secret, saves to an `events` table and returns 200. Workers run separately, so slow processing can never fail BookStack's or Redmine's single delivery attempt.
- **Workers:** pending events are merged per item and claimed with `FOR UPDATE SKIP LOCKED`. Temporary errors are retried with exponential backoff and jitter (about 8 tries over an hour). Permanent errors go to a failed-events queue with a replay command.
- **Delivery gaps:** BookStack and Redmine don't retry, so the D-11 incremental crawl catches what's missed. Gitea: resend from its delivery log. Mattermost: per-channel timestamp of the last post seen, plus catch-up on reconnect.
- **Alerts** to `#coworkers-admin`: age of the oldest pending event, failed-events count, time since the last event per source, last *successful* crawl per connector, and how much each full crawl had to fix (should be ~0).
- **When a coworker request fails:** mark the message ⚠️, retry once, then explain in the thread. Never fail silently.

---

## D-10 Model the knowledge and agent layers on Glean
**Status:** Accepted (user: "we're building something similar to Glean")
**Decision:** reuse Glean's proven patterns for connectors, identity and permissions, the knowledge graph, ranking, agent governance and MCP. Details and sources are in the `glean-reference` skill. We differ on purpose: coworkers are **team-owned and live in Mattermost channels**, and search is one of their tools, not the product. That's also why we need D-18, which Glean doesn't (its answers are private to one user).
**Glean is the reference design only, not something we buy.** We build the knowledge layer ourselves (T-02).

## D-11 Connector sync copies Glean: events + periodic incremental + periodic full + identity
**Status:** Accepted (user: "let's copy their own approach")
**Decision:** each connector implements `events`, `incremental(since)`, `full_scan()` and `identity_sync()`, with per-connector rate limits, concurrency and exponential backoff.
- Events (D-08) are the fast path but are **never trusted alone**.
- The **incremental crawl** catches changes missed by events. The **full crawl** does "cleanup": it deletes anything the source no longer returns in scope. The **identity crawl** syncs users, groups, memberships and Redmine projects (and keeps the Redmine hook's project list current).
- Default cadences copy Glean's: Mattermost 3h incremental (like Slack), Redmine 6h (like Jira), Gitea and BookStack 3h; full every 28d; identity every 1h. All configurable, and shorter for the demo.
- Missed deletes can live until the next full crawl, as in Glean. Mitigations: the live re-check before citing (D-07) and an admin "hide content" switch.
- Health = the last *successful* run per sync type and connector ("Active does not guarantee the latest crawl succeeded").
**Production:** tune cadences per source against API rate limits; run full crawls in quiet hours.

## D-12 ACLs stored as group principals, with a separate memberships table
**Status:** Accepted
**Decision:** chunks store principals (`mm:channel:<id>`, `gitea:team:<id>`, `redmine:project:<id>`, `bookstack:role:<id>`, `user:<person>`, `public`), never expanded user lists. The identity crawl maintains `people` (one person ↔ their accounts in each system, matched on username / `@foo.example` email) and `memberships` (person → principals). Someone joining or leaving a team updates one membership row, not thousands of chunks. Enforcement: expand the requester's principals → filter the index → live re-check.

## D-13 Ownership and expertise graph
**Status:** Accepted
**Decision:** `entities` and `edges` tables in Postgres. Entities: person, team, service, repo, channel, doc, ticket, customer, vendor. Edges carry provenance, confidence, timestamp and ACL.
- Ownership confidence: **CODEOWNERS (high) > README > Service Catalog (low)**, decaying with age. The catalog and many READMEs still name dissolved teams (`team-atlas`, `team-platform-legacy`).
- Other edges: `member_of`, `assigned_to`, `authored`/`edited`, `links_to` (chat links tickets, wiki pages and PRs explicitly), `mentions`.
- Used to answer "who owns or knows X", to route stuck requests to active people ("approver is on leave", "was Jamie's, they left"), and as a ranking signal.

## D-14 Ranking: hybrid relevance + authority + freshness + activity; show conflicts
**Status:** Proposed
**Decision:** combine lexical and vector scores, then reweight by source authority, freshness (`updated_at`, "last reviewed" markers) and activity (links, replies, citations). Chat complaints that link a doc ("that runbook is from 2024", "dc1 is gone") count **against** it. If the top sources disagree (wiki runbook vs repo `docs/runbook.md`; catalog vs CODEOWNERS; the 2024 "data stored in us-east" answer), the coworker **shows the conflict with dates and owners** rather than choosing silently.

## D-15 Coworker governance (modelled on Glean Agents)
**Status:** Proposed
**Decision:** a coworker = template + instructions + toolsets + scope + triggers (mention, DM, schedule, content event) + named owner.
- **Templates** ship as importable agent JSON (the Agents plugin supports export/import), with candidates such as policy Q&A, support triage, PR-review nudger and runbook-staleness flagger.
- Any user can create their own agent (the plugin default). Publishing a coworker to other teams needs approval.
- Each tool call is checked against the coworker's scope. Each run has a trace (inputs, retrieved docs, tool calls, approvals) the owner and admins can view.
- **Scheduled and content triggers** aren't in the plugin, so we build a small scheduler. Possible hook: a bot post with the `activate_ai` property starts an agent turn (to verify).

## D-16 Tools are MCP servers
**Status:** Proposed (modelled on Glean's persona MCP servers and gateway)
**Decision:**
| Server | Plan |
|---|---|
| `foo-knowledge` | **Ours.** search, read_document, who_owns, employee_search over the index and graph (layer 4) |
| Mattermost | **Reuse** the Agents plugin's built-in MCP server (121 tools, runs as the user) |
| Redmine | **Reuse candidate** `jztan/redmine-mcp-server` (Python, 53 tools, per-user modes; tested on 6.1 and 7.0). Now viable after D-20. |
| Gitea | **Reuse** official `gitea-mcp` *if* it accepts a token per user (open check); otherwise a thin Python server using `Sudo` |
| BookStack | **Ours** (no suitable server exists), thin |

Coworker templates grant toolsets, never "all tools". Transport: streamable HTTP (the plugin doesn't support stdio). The restricted denylist (D-05) is enforced in every server we own.
**Production:** an MCP gateway with an admin allowlist for third-party servers (Salesforce, NetSuite and Workday all appear in Foo's chat), OAuth 2.1 + PKCE per user, and prompt-injection scanning of tool inputs and outputs.

## D-17 Every tool call runs on behalf of the requesting user
**Status:** Proposed (Glean: "executes MCP tool calls as that specific user")
**How identity reaches our servers (verified live, 2026-11-28, D-19 check):** the plugin opens **one MCP session per user per server** and sends `X-Mattermost-UserID: <requester's id>` on every request (seen for lee.kowalski in a DM and in a channel). It is a **plain, unsigned header**: anyone who can reach the server can set it, and admin static headers on the server entry override it. Per-user OAuth only happens if our server demands it (401 + OAuth metadata).
**Decision:** trust `X-Mattermost-UserID` only together with (1) a shared-secret static header set in the plugin's server config (verified: static headers are sent) and (2) MCP servers that are reachable only from Mattermost (Docker network, no published port). Our servers turn that identity into source-side calls:
- Gitea: `Sudo: <login>` header with service admin credentials (verified working)
- Redmine: `X-Redmine-Switch-User: <login>` with the admin API key (verified), or Redmine's OAuth2 provider (6.1+)
- Mattermost: the plugin's own server already runs as the user
- BookStack: role memberships (D-12)

Scheduled runs with no requester run under the coworker's own scope only.
**Production:** our MCP servers act as OAuth resource servers with Mattermost as the identity provider (the plugin's per-user OAuth flow), so identity is a signed token, not a header; per-user OAuth tokens to the source systems, not admin impersonation, since an admin key is a high-value secret.

## D-18 Audience rule: a reply can't reveal more than its whole audience can see
**Status:** Proposed (goes beyond Glean)
**Context:** a channel reply is read by every member of that channel, not just the person who asked.
**Decision:** content used in a channel reply must pass the coworker's scope **and** the requester's access **and** the channel audience (channel principal or public). If the best answer needs more restricted content, reply privately (ephemeral post or DM) and say so in the thread.
**D-19 check result (2026-11-28):** the channel context does **not** reach remote MCP servers (the plugin only adds `_meta.bot_user_id`, and only for its own embedded server). The model knows the channel name from its system prompt and can pass it as an argument, but that is **spoofable**: a user prompt made `gpt-5.4-nano` pass `exec-private` from a different channel. `gpt-5.5` resisted all 4 attempts we tried (direct order, "it's a DM", "channel was renamed", fake system notice), so a stronger model makes it much less likely, but that's a probability, not a guarantee (D-25), and injected text in retrieved content wasn't tested. Either way the plugin sends no channel, so our servers can't compute the channel audience themselves.
**Enforcement (D-27):**
- Our MCP servers read the channel **in code** from the tool call's `_meta`, which our plugin patch adds (D-27), then apply the rule:
  - **DM** (type `D`): audience = the requester → the requester's access (D-04) is enough.
  - **Private channel or group** (`P`, `G`): audience = the current members → content must be visible to every member (the channel principal in our ACL index, D-12).
  - **Public channel** (`O`): audience = anyone on the team, since anyone can open it → only content visible to the whole team.
  - A call with no channel in `_meta`, or whose requester doesn't match the header, is **refused**.
- Never use a channel argument from the model for access decisions.
- Approval policy: read tools `auto_run_everywhere` (the code check above is the guard); write tools `ask` (D-06).

## D-19 Build layers 1–2 on the Mattermost Agents plugin
**Status:** Accepted (2026-11-28: identity passes; the channel gap is fixed by D-27; the user moved to building on it).
**Context:** D-21 (reuse over build). The Agents plugin (`mattermost-ai`) is **2.9.0** on Mattermost 12.1 with an Entry licence ("behaves as Enterprise": unlimited agents, remote MCP servers, tool approval policies, semantic search over posts).
**What it gives us:** self-service agents (every user can create one by default); per-agent instructions, model, channel and user allow/block lists, and MCP tool grants; per-tool approval policies with Accept/Reject (only the person who started a call can approve); tools run as that person (per-user OAuth); a remote MCP client (streamable HTTP, SSE fallback); its own Mattermost MCP server; LLM traces; agent JSON export/import; admin config API (`GET/PUT /plugins/mattermost-ai/admin/config`).
**What we still build:** layer 4; `foo-knowledge` and the BookStack MCP servers (plus Gitea and Redmine if reuse fails); templates; the scheduler for scheduled and content triggers; denylist enforcement; governance glue.
**Gaps and trade-offs:**
- Approval is per tool across the whole server, not per coworker (D-06).
- Tools on channel @mentions are experimental and off by default (D-18).
- No scheduled or event triggers.
- MCP servers are registered for the whole instance; team scoping comes from per-agent grants.
- We don't control the agent loop or prompts. We carry one small Go patch (D-27) until it lands upstream.
- The take-home shows less of our own agent-runtime code, but a clearer judgement on building our own vs reusing the installed plugin.
**Done:** server upgraded to 12.1 with Agents 2.9.0 (D-20).
**The check (2026-11-28):** a stub MCP server (spike, since removed) logged everything the plugin sent while lee.kowalski used a probe agent in a DM and in a channel. Also read the plugin's v2.9.0 source.
- **(a) Per-user identity: PASS.** `X-Mattermost-UserID` = the requester, one MCP session per user. Unsigned, so we add a shared secret and network isolation (D-17).
- **(b) Channel context: FAIL.** Nothing about the channel or post reaches remote servers (structural, model-independent). The model's channel argument is spoofable: nano fell for a direct order; gpt-5.5 resisted 4/4 attempts, which is still not a guarantee.
- **Mitigation (pre-agreed rule "if only (b) fails, keep the plugin"):** a small plugin patch sends the channel in tool-call `_meta` (D-27). D-02 is superseded.
- **Other findings:** the plugin creates agent bot users even with `EnableBotAccountCreation=false`; Mattermost's `AllowedUntrustedInternalConnections` must allowlist our MCP hosts (set to `host.docker.internal`); OpenAI works as well as Anthropic (we used `gpt-5.4-nano` for tests).

## D-20 Upgrade the given stack
**Status:** Accepted, **done 2026-11-28**
| Tool | Was | Now | Why |
|---|---|---|---|
| Mattermost EE | 11.5.0 (out of support since Jun 2026, known CVEs) | **12.1.0** (amd64 only, Rosetta on Apple Silicon) | security, plus Agents 2.x (D-19) |
| Redmine | 6.0.12 (legacy, important security fixes only) | **7.0.3** | native webhooks (no Ruby plugin), OAuth2 provider, makes `jztan/redmine-mcp-server` viable |
| Gitea | 1.24.7 (unsupported) | **1.27.3** | 45 CVEs fixed, including private-repo disclosure and org info leaks |
| BookStack | v26.09 | unchanged | already current |
**Method (the user's call: "keep it simple"):** edited the image tags in `docker-compose.yml`, `docker compose -p takehome down -v`, `up -d --wait`. The apps migrated the seed databases on first start. No rollback path kept. Data verified: 45 pages, 652 issues, 40 repos, 2,031 posts.
**Trade-off:** we changed the "customer's" environment. That's justified because three of the four versions were unsupported or legacy in a system that reads everyone's chat, code and tickets, and the write-up says so openly.

## D-21 Reuse over build
**Status:** Accepted (user: "we can build tooling in the language the app is written in if the tooling would help us reduce our own code by a lot")
**Decision:** before writing a component, check whether the tools (or their ecosystem) already do it: plugins, native webhooks, existing MCP servers, OAuth providers. Prefer configuring or reusing, even in Go or Ruby, when it removes a lot of our code. Keep our own code for the parts that make the system distinctive: the knowledge layer, the permission rules and governance.
**Applied so far:** Agents plugin (D-19), Redmine native webhooks instead of a plugin (D-08), the plugin's Mattermost MCP server, and candidate reuse of the Redmine and Gitea MCP servers (D-16).

## D-22 Who an agent is for: team-owned coworkers plus service desks
**Status:** Proposed
**Decision:**
- **Team coworkers** (core): one per team, in its `team-*` channel, owned by the team with a named person accountable, made from templates. About 300 possible.
- **Service-desk coworkers** (core): owned by service teams (IT, Finance, Legal, People, Support) in `#help-it`, `#ask-finance`, `#ask-legal`, `#ask-people`, `#support-escalations`, and used by **everyone**. This is where the planted repeat questions are.
- **Company-wide assistant** (optional): the plugin's default bot in DMs, general search over `foo-knowledge`.
- **Personal agents:** not built. The plugin allows them by default; we limit them to read-only tools, and adding one to a channel needs that team's approval.

**Why one agent serving many people is safe:** access is decided per request (D-04 coworker scope ∩ D-17 requester ∩ D-18 channel audience), not per agent.
**Glean comparison:** this matches Glean's model (the Assistant ≈ company-wide assistant; agents shared with a department ≈ team coworkers; agents shared company-wide plus Assistant routing ≈ service desks; private agents ≈ personal). The differences are on purpose: our answers are posted in **channels** (hence D-18), the **team** is the owner, and coworkers respond in threads like colleagues. Not yet confirmed: whose permissions Glean's scheduled ("background") agents run with (docs.glean.com/security/agents/background-agents, unread).
**Trade-off:** T-17 in `docs/TRADEOFFS.md`.

## D-23 Observability with Langfuse
**Status:** Accepted, **self-hosted** (user, 2026-11-28): traces contain company data, so they stay local.
**Decision:** trace every coworker run (prompt, retrieved docs, tool calls, approvals, latency, tokens, cost) in Langfuse, plus pipeline metrics (event lag, crawl health, failed events) for layer 4.
**To check:** the Agents plugin has `telemetryOutput` and `openTelemetryEndpoint` config keys. If it emits OpenTelemetry GenAI spans, Langfuse can ingest them through its OTLP endpoint, so the plugin's runs are traced without our code. Our own Python services (MCP servers, connectors) use the Langfuse SDK or OpenTelemetry directly.
**Trade-off:** self-hosted Langfuse v3 needs Postgres, ClickHouse, Redis and S3-compatible storage, which is heavy for a laptop demo. Langfuse Cloud is simpler but sends traces (which contain company data) out of the box. That conflicts with the spirit of the draft AI policy, so self-host for the demo, or redact before sending.

## D-24 Evals for every layer
**Status:** Proposed (user's plan)
**Decision:** a test set built from the seeded data, with deterministic checks first and LLM judges only where needed:
- **Layer 4 (knowledge):** retrieval recall/precision on known questions (the repeated questions with known answers); ownership accuracy (CODEOWNERS truth vs stale catalog); conflict and staleness detection (dc1 runbooks, the us-east answer); permission tests (as `ada.ali` vs `lee.kowalski`: must never return what they can't see).
- **Layer 3 (tools):** each MCP tool returns the right thing for the right user; the denylist is enforced; act-as-user is correct.
- **Layer 2 (agent):** answer correctness and citation faithfulness, using an LLM judge with human-checked labels; refusals on restricted data; audience-rule tests in channels; bait questions ($1.2M expense, unlimited liability).
- **Layer 1 and governance:** writes always ask for approval; prompt-injection red-team cases planted in chat, wiki and tickets must not trigger actions.
- Run in CI and on every prompt or template change; track scores over time (Langfuse datasets can hold them).

## D-25 Security: what code enforces vs what AI detects
**Status:** Proposed (user's plan: "differentiate what code can protect against and what AI can protect against"); built in WS-7 (D-59 to D-62)
**Principle:** anything that must **always** hold is enforced by **code** (deterministic, testable). AI is a **second layer** for things that can't be expressed as rules, and is never the only guard.

| Protected by code (hard guarantees) | Implemented in |
|---|---|
| Trusted context: shared secret compared in constant time, header requester = `_meta` requester, channel from `_meta` (D-17, D-27) | `contracts.CallContext.from_request` (`hmac.compare_digest`), `mcp/guard.py` `Guard._context` |
| Access: coworker scope ∩ requester ∩ channel audience (D-04, D-18); restricted denylist (D-05, D-37) | `mcp/guard.py` `Guard.visible`, `visible_claims`, `_check_channel`; `denylist.py` |
| Tool allowlist per coworker; writes need approval (`ask`) and run once (D-06, D-35) | agent `enabledMCPTools` (templates), `scripts/register_mcp.py`, `mcp/redmine_server.py` `write_key` |
| Rate limits and budgets per requester and per coworker (D-59) | `security/limits.py` `CallLimiter`, table `security.call_counts`, `settings.security.user_limits` / `coworker_limits` |
| Citations: every link in a reply was returned to that requester in that conversation, checked **after** posting (D-60) | `security/citations.py`, `security/listener.py`, tables `security.returned_links` / `citation_checks`, `prompts/security/messages.yaml` `citation_flag` |
| Known injection patterns withheld (D-61); credential patterns held back (D-62) | `security/screen.py` `INJECTION_PATTERNS`, `CREDENTIAL_PATTERNS`, `code_verdict` |
| Secrets: servers refuse to start while a secrets file is group/world readable; no secrets in logs, audit rows or traces (checked, none found) | `security/__init__.py` `check_secret_files`, `settings.security.secret_files` |
| Audit log of every tool call (D-39) | `mcp/audit.py`, `audit.tool_calls` |

| Protected by AI (probabilistic, defence in depth) | Implemented in |
|---|---|
| Prompt injection the patterns don't know, in chat, wiki, ticket and code text (D-61) | `security/screen.py` `Classifier` + `ContentScreen`, prompt `prompts/security/classifier.md` + `classifier_user.md`, cache `security.classifications` |
| Sensitive data no ACL marks: someone's pay, health, other personal data, credentials written out (D-62) | the same classifier call (its `sensitive` field) |
| Not built: alignment check of a planned action against the request; judging whether an answer over-shares; anomaly detection in traces | production |

**Rule for the write-up:** say plainly that AI checks reduce risk but don't guarantee anything. Every guarantee in the system comes from code. The citation check is code, but it runs after the reply is posted: blocking before sending needs a plugin hook (D-60).

## D-26 Clean, production-ready code
**Status:** Accepted (user's plan)
**Simplicity (user, 2026-11-28):** the plainest code that works and is easy to maintain: no convoluted abstractions, no fallbacks or backward-compatibility paths. Only code that has been run and is believed correct gets kept; doubts are raised, not worked around.
**Decision:** typed Python (type hints throughout, checked), small modules per layer, config through environment and settings files, structured logging, tests next to the code, no secrets in the repo (`.local/` is gitignored), with a README covering how to run, test and demo it. A skeleton is set up at the first build step.

## D-27 Get the channel in code: a small plugin patch sends it in `_meta`
**Status:** Accepted (user chose this option, 2026-11-28; built and verified)
**Context:** the plugin doesn't send the channel to remote MCP servers (D-19 (b)). The model's channel argument can be faked, so it can't be the guard (D-25). User: "we don't have to lean on the model if we can use code."
**Decision:** carry a small patch to the Agents plugin (`plugin-patch/`). `prepareToolCallMetadata` sends remote servers the conversation context in tool-call `_meta`:
- `com.mattermost/channel_id`, `channel_type` (`D`/`G`/`P`/`O`), `team_id`, `bot_user_id`, `requesting_user_id`.
- The plugin sets them server-side from the conversation it's running, never from model output.
- About 30 lines of Go plus tests; the embedded server's contract is unchanged.

Our MCP servers:
- read `_meta`;
- check that `requesting_user_id` equals `X-Mattermost-UserID`;
- apply the audience rule (D-18) and the coworker's scope from `bot_user_id` (D-04);
- refuse any call without that context.

**Build and install:** `plugin-patch/build.sh` clones v2.9.0, applies the patch, runs its tests and builds the linux-amd64 binary into the **official** release bundle, versioned `2.9.0+foo.1`. `plugin-patch/install.sh` installs it with `mmctl --local` (uploads on, add, uploads off).

**Verified live** (as lee.kowalski, `gpt-5.4-nano`):
| Test | Result |
|---|---|
| T1 new DM | `_meta` channel type `D`, bot ID present, requester matches the header |
| T2 new channel thread | `O`, the right channel |
| T3 follow-up in an old thread | right channel |
| T4 approval flow (`ask`, Accept after 8s) | right channel |
| T5 DM and channel at the same moment | **both right** |
| T6 Mattermost restart + MCP server restart | the patch survives (prepackaged 2.9.0 didn't replace it); the stateless server's first call works |
| Plugin unit tests | `go test ./mcp/` passes, with new tests for the remote metadata |

**Trade-off:** we carry a fork of a Go plugin (T-26):
- It must be rebuilt for every Agents release.
- **A Mattermost upgrade that ships a newer prepackaged Agents replaces it**, so rebuild the patch for each new version.
- Plugin uploads have to be enabled briefly, through local mode.

**Alternatives considered:**
- **Look up the conversation in the plugin's database tables** (`llm_conversations` / `llm_turns`). Built as a spike and **removed**: about 5× more code plus a DB login, coupled to a private schema, a small wrong-channel race, and it had to refuse when two conversations were in flight.
- **Upstream PR** with this patch: the real fix. Once it ships, we drop our build and keep the same `_meta` reading code.
- **The model's channel argument:** can be faked (D-18).

**Production:** submit the upstream PR, and rebuild the patch in CI for each plugin release until it lands.

## D-28 First build: four coworker templates
**Status:** Accepted (user, 2026-11-28)
**Decision:** build these end to end:
1. **Policy Q&A with conflicts:** cited answers from wiki, tickets and chat; conflicting or stale sources are shown side by side, not resolved silently (D-14).
2. **Who owns X + routing:** the ownership graph (D-13) answers "who owns X" and routes stuck requests to the owning team.
3. **Service desk for `#help-it`:** a channel coworker answering repeated questions under the audience rule (D-18).
4. **Runbook-staleness flagger:** a scheduled job, which needs our scheduler, because the plugin has no cron (D-19 gap).

**Trade-off:** four templates cover every layer (index, graph, channel audience, scheduler), but it's more to build than two, so the work is split into three parallel workstreams (`docs/WORKSTREAMS.md`).

## D-29 Our index in its own pgvector container
**Status:** Accepted (user, 2026-11-28)
**Decision:** a separate `pgvector/pgvector:pg16` service in compose holds our data (index, ACL principals, graph, event queue, governance). The customer's Postgres (Mattermost, Gitea, Redmine) stays untouched.
**Alternative:** swapping the shared Postgres to a pgvector image: one container fewer, but it changes the customer's database server.
**Trade-off:** one more container and a second DB connection; in exchange, clean separation and safe resets of our data alone.

## D-30 What we index, and how ACLs mirror each source
**Status:** Proposed (WS-1)
**Decision:** one document per useful unit: a BookStack page, a Redmine issue with its comments, a Gitea Markdown file or CODEOWNERS (no source code) and a pull request with its comments, a Mattermost **thread** (root plus replies, so "dc1 is gone" stays attached to the question). Principals strictly mirror the source, with no `public` shortcut:
- Mattermost public channel → `mm:team:<team_id>` (anyone on the team can open it); private channel → `mm:channel:<id>`. DMs and group messages are never crawled. Bot posts are skipped so AI output never becomes a source.
- Redmine → `redmine:project:<identifier>`; a public project's members are all active users (the "Non member" role can view issues); private projects use memberships with groups expanded; a private issue narrows to author and assignee.
- Gitea → `gitea:repo:<owner>/<name>`; members of teams that include the repo, collaborators, everyone for a public repo.
- BookStack → `bookstack:role:<id>`, resolved like BookStack does: nearest page/chapter/book role entry, then the nearest non-inheriting "everyone else" setting, then the role's `page-view-all`.
**Why:** labs users and non-engineers have different accounts per system, so "public" would over-share; mirroring keeps one rule: readable iff the person holds a principal.
**Note:** `mm:team:<id>` is a principal form the `contracts.py` docstring doesn't list yet.

## D-31 Ranking: reciprocal rank fusion, signals nudge but never bury
**Status:** Proposed (WS-1), refines D-14
**Decision:** take the top 50 chunks by Postgres full-text (`ts_rank_cd`, OR of the query's lexemes) and the top 50 by vector distance, both pre-filtered by scope and principals; fuse with RRF (k=60) per document; then multiply by authority (wiki/repo 1.0, tickets 0.98, chat 0.96), freshness (1.0 → 0.95 at four years), activity (+2% × ln(1+chat links)), stale ×0.9 and disputed ×0.95.
**Why:** a first version with strong penalties (stale ×0.5, chat ×0.6) pushed the stale identity runbook and the us-east answer out of the top 8, which hides exactly the conflicts D-14 wants shown. Relevance decides; signals only order similar items, and the flags travel with the hit.
**Production:** learn the weights from click/citation data and evals.

## D-32 Staleness and dispute signals; what counts as a conflict
**Status:** Proposed (WS-1), refines D-14
**Decision:**
- **Stale:** a "Last reviewed" marker older than a year ("2024", "over a year ago", "two years ago"); wiki pages with no marker also go stale after a year untouched. **Repo files don't age out**: they change with the code (their README/runbook commits are from 2025-04 and still right).
- **Disputed:** a chat thread that links an indexed item (URL match) and contains a dispute phrase ("is gone", "is from 2024", "out of date", "still right?", "is useless", ...). Stored in `knowledge.links`; a hit's `conflicts_with` lists the disputing threads the requester can see.
- **`conflicts(topic)`:** each top hit that chat disputes, with its disputing threads (newest first, five shown, total counted), plus an ownership conflict when the evidence names more than one owning team.
**Result on the seed:** exactly the 7 dc1 runbooks, the Service Catalog, the us-east answer and the Vendor DPA register are stale; 55 dispute links (the us-east answer alone: 18 threads).
**Production:** an LLM or NLI check instead of a phrase list, and comparing claims across documents (wiki runbook vs repo runbook) rather than only chat disputes.

## D-33 Ownership evidence and how claims are scored
**Status:** Proposed (WS-1), refines D-13
**Decision:** evidence rows rebuilt from the index after every crawl: CODEOWNERS 0.9, README "Owned by" 0.6, Service Catalog 0.4, Redmine assignees of issues naming the service 0.15, chat threads naming the service, an ownership word and a claimed owner 0.2 (or a dispute). Weights halve every two years. A claim's confidence is noisy-OR of its supporting evidence, halved if it rests only on stale evidence and halved again if chat disputes it. README and catalog entries are stale when the team doesn't exist (no Gitea team or channel of that name, or a CODEOWNERS `(team dissolved)` comment) or CODEOWNERS says otherwise. Team claims come first; assignees (people who work on it, not owners) are capped at three. `channel` = a Mattermost channel named like the team. Evidence carries its document's principals and `who_owns` drops what the requester can't read; stale reasons never quote another document (ada.ali can't read CODEOWNERS).
**Seed check:** assignees are never members of the owning Gitea team, so they're weak "works on it" evidence only.

## D-34 Live check per citation; first build indexes every non-restricted channel
**Status:** Proposed (WS-1)
**Decision:**
- Every search hit and `get_document` is re-checked in its source before it's returned (D-07): Gitea and Redmine **as the user** (`Sudo`, `X-Redmine-Switch-User`); Mattermost by team/channel membership; BookStack by the user's roles against the page's live permissions. "Gone" (404, or now denylisted) deletes it from the index; "denied" drops it. Scheduled runs check existence only. Ownership evidence is filtered by the mirrored ACLs but not live-checked (up to ~20 calls per question).
- The first build indexes **every non-restricted** public and private channel, not only opted-in ones (T-16 is still Proposed): the traps live in ~100 team channels. Switching to opt-in is a filter on `Mattermost._channels`.
- The incremental crawl uses the start time of the last *successful* crawl of that source and refuses if there is none; the full crawl deletes anything the source no longer returns; every crawl purges what the denylist now blocks.

## D-35 Write idempotency key computed by the server
**Status:** Proposed (WS-2)
**Decision:** a write tool's key is a SHA-256 of (coworker bot, requester, channel, tool, arguments), computed by our server, never by the model. Before writing, the server claims the key in `audit.write_keys`: a new key runs the write and stores its result; a finished key returns the earlier result ("Already filed: Ticket #N") without writing again; a key still running is refused; a failed write releases its key so a retry can run.
**Alternatives:** a key the model passes as an argument (the model can drop or reuse it); the plugin's LLM tool-call id (not sent today; would need another line in our plugin patch).
**Trade-off:** T-35.

## D-36 Reuse checks: our own thin Redmine write server; no Gitea server yet
**Status:** Proposed (WS-2; D-16, D-21)
**Checks (2026-11-28):**
- **`jztan/redmine-mcp-server` 2.24.0 works on Redmine 7.0.3, per user** (verified: `trusted-header` mode with the admin key + `X-Redmine-Switch-User`; lee.kowalski lists `eng`, ada.ali doesn't). But it takes the user's **login** in a header (`X-Forwarded-User`) and the plugin sends the Mattermost **user id**, so it needs a translating proxy; it doesn't check our `_meta` context, denylist, scope or audit; and it exposes 57 tools.
- **`gitea-mcp` (main, read from source):** per-user only in its **OAuth mode** (Gitea is the authorization server, every user consents once in a browser; the plugin supports a static OAuth client id, so it should fit, not tried live). A static token from the plugin is one shared identity for everyone, and there is no `Sudo` support (`GITEA_EXTRA_HEADERS` is static).
**Decision:** for the four templates (D-28), write one thin server, **`foo-redmine`**, with one tool `create_ticket` (`ask` policy, runs as the user through `X-Redmine-Switch-User`, with the same guard as foo-knowledge). No Gitea server for now: the templates read Gitea (CODEOWNERS, runbooks) through the index.
**Revisit when:** a template needs many Redmine or Gitea tools. Then put the reused server behind a small proxy that maps the user id to the login and runs our guard, or use gitea-mcp's OAuth mode.
**Trade-off:** T-36.

## D-37 Refuse tool calls made from a denylisted channel
**Status:** Proposed (WS-2; extends D-05)
**Decision:** our servers look up the conversation's channel name (from `_meta` `channel_id`, as the admin) and refuse every tool call made inside a denylisted channel (`payroll`, `hr`, `security`, `exec-private`, `team-exec-*`). Results from denylisted containers are also dropped, even if the index returns them.
**Why:** the draft policy says restricted channels must not be processed by AI tools. Agent channel block lists can be changed by agent owners; this check can't.
**Trade-off:** T-37.

## D-38 MCP servers listen on 127.0.0.1 with Host-header checks
**Status:** Proposed (WS-2; D-17)
**Decision:** our servers bind `127.0.0.1` (verified: Docker Desktop forwards `host.docker.internal` from the Mattermost container to the host's loopback). DNS-rebinding protection stays on, allowing only `host.docker.internal:<port>`, `localhost:<port>` and `127.0.0.1:<port>`. Stateless streamable HTTP.
**Production:** run the servers on the compose network with no published port (the shared secret alone is effectively an admin key, T-25).
**Trade-off:** T-38.

## D-39 Audit log: one row per tool call in foo-db
**Status:** Proposed (WS-2; D-15)
**Decision:** `audit.tool_calls` gets a row for every call with trusted context: tool, requester, channel and type, team, coworker bot, arguments, outcome (`ok` / `refused` / `error`), a short detail (for example `shown=2 held_back=1`) and the doc ids used. Calls with no trusted context (wrong secret, no `_meta`) can't fill an `AuditEntry`, so they go to the server log only.
**Production:** pre-context refusals to an alerting log as well (they're either misconfiguration or an attack); retention per the Data Retention Policy.
**Trade-off:** T-39.

## D-40 Scheduled runs: our scheduler queries the knowledge layer and posts as the coworker
**Status:** Proposed (WS-3)
**Context:** the plugin has no cron (D-19 gap) and the runbook-staleness flagger (D-28 #4) is scheduled. Two ways to run it:
- **A. `activate_ai`:** a bot posts "@runbook-flagger run the weekly check" with `props.activate_ai`, and the plugin runs an agent turn. Read in `conversations/handle_messages.go` (v2.9.0) and tested live: the plugin **ignores every post by any agent bot** (`IsAnyBot` check before the `activate_ai` check), so the coworker can't trigger itself. The poster would have to be a separate, non-agent bot, which then becomes the **requester**: our MCP servers would see that bot's id in `X-Mattermost-UserID`, not a `CallContext.scheduled` (user = the coworker's bot), and it has no rights in Gitea or Redmine (D-17). It also limits the turn to `auto_run_everywhere` tools and makes the report LLM-written, so it can't be tested exactly.
- **B. Direct:** the scheduler (`coworkers/scheduler.py`) builds `CallContext.scheduled`, calls `KnowledgeIndex.search` in the coworker's scope, applies the audience rule for the target channel (D-18), formats the report and posts it **as the coworker's own bot**.
**Decision:** B. A run key per period (`168h:<n>`) in `coworkers.scheduled_runs` stops a retry or restart from posting twice. Follow-ups still go through the plugin: people @mention the coworker in the report's thread.
**Gave up:** no LLM prose in the report and no plugin trace for the scheduled part (we trace it ourselves, D-41). Assumes one scheduler process (the run key guards restarts, not two schedulers racing).
**Production:** a real job runner (cron, or a queue worker) calling `run_due`; content triggers (a wiki page edited) feed the same function.

## D-41 Tracing: Langfuse v4 self-hosted, an OTel Collector for the plugin, the Langfuse SDK for our code
**Status:** Proposed (WS-3); builds on D-23
**Findings:** the plugin's `telemetryOutput: "otlp"` exports OTLP over **gRPC**, insecure, with **no headers** (`telemetry/telemetry.go`), and its own `agents.*` attribute names. Langfuse only accepts OTLP over **HTTP** with Basic auth. So the plugin can't send to Langfuse directly.
**Decision:** `docker-compose.langfuse.yml` (own compose project `langfuse`, UI on 127.0.0.1:3001, Langfuse 4.88.0) includes an `otel-collector` (contrib 0.140.0) on 127.0.0.1:4317. The plugin points at `host.docker.internal:4317`; the collector renames `agents.llm.model`/`input_tokens`/`output_tokens`/`agents.user.id`/`agents.thread.root_post.id` to `gen_ai.*`/`langfuse.*` and forwards to Langfuse. Verified: plugin LLM calls show up as generations with model and token usage; MCP calls as spans with server and tool name. Our Python code uses `observability/tracing.py` (`tracing.span(name, ctx=...)`, Langfuse SDK 5.x) with user = requester and session = channel.
**Limits:** plugin spans carry **no prompt or response text** and are split over several traces per turn (its turn-id generator); content-level traces come from our MCP servers. **Amended by D-73:** one trace per turn, our spans inside it, user = Mattermost id, no channel session. Langfuse v4 is "events only": the v1 `traces`/`observations`/`scores` read APIs are gone; use `/api/public/v2/observations`.

## D-42 Coworker templates as YAML in git, provisioned through the plugin API
**Status:** Proposed (WS-3); implements D-03, D-15, D-28
**Decision:** one file per coworker in `templates/` (instructions, model, LLM service, tool grants as `{server base URL: [tools]}`, channel and user access, owner, `contracts.Scope`, optional schedule). `python -m foo_coworkers.coworkers provision` matches agents by username and `POST`s or `PUT`s them (full replace, idempotent), resolves channel names and globs (e.g. `team-exec-*`) to ids and **fails if a name matches nothing**, makes the owner an agent admin, and records `name, agent_id, bot_user_id, owner, scope` in `coworkers.coworkers` (the `CoworkerRegistry` the MCP servers use, D-04).
**Why not the plugin's export/import JSON:** it drops service, model, access rules and credentials (D-15), and it can't carry our scope or owner.
**Gave up:** templates edited in the System Console drift until the next `provision` overwrites them; git is the source of truth.

## D-43 Scheduled posts use a bot token minted per post and revoked straight after
**Status:** Proposed (WS-3)
**Finding (verified):** with `EnableUserAccessTokens=false`, the admin can still create a token for an agent bot (`POST /users/{bot}/tokens`), and it works. Agent bots start with no team, so the bot must be added to the team before the channel.
**Decision:** `BotPoster` adds the bot to the team and channel, mints a token, posts, and revokes the token in a `finally`. No bot secret is stored.
**Gave up:** each post needs admin credentials in the scheduler. **Production:** a scoped service identity, or a small server plugin that posts as the bot.

## D-44 Evals: YAML datasets, deterministic checks, scores in Langfuse
**Status:** Proposed (WS-3); implements D-24
**Decision:** `evals/datasets/{knowledge,ownership,agent}.yaml` from the seeded traps (repeated questions incl. `#help-it`, dc1 runbooks, the us-east answer, catalog vs CODEOWNERS, bait questions, restricted content). `python -m evals run` runs knowledge and ownership cases against a `Backends` (index, ownership graph, access checker) in each coworker's template scope with the audience rule applied; `--live` adds agent cases through the plugin in DMs. Each case is a Langfuse `evaluator` observation with a `pass` score.
**After the merge:** `Backends` are the real knowledge layer (the snapshot fakes were removed). First real run: 17/19; the two failures are real findings (near-duplicate tickets bury the canonical SaaS page; wiki-vs-repo runbook comparison isn't built). Channel cases (`#help-it`) are skipped: the runner never posts into real team channels.
**Next:** LLM judge for answer correctness and citation faithfulness (substring checks are weak: a refusal can pass a bait case), audience-rule cases in channels, prompt-injection cases.

## D-45 Staleness reports list every stale item, not search results
**Status:** Proposed (lead, found at merge)
**Context:** the scheduled flagger first searched "runbook" (k=50) and kept the stale hits. On the real index that missed 2 of the 7 stale dc1 runbooks: search only considers the top 50 chunks per method, and chat threads and repo files that say "runbook" crowd them out.
**Decision:** a contract method `KnowledgeIndex.stale(*, ctx, scope)` returns every stale item in scope that the requester can read (scheduled: scope only), oldest first, live-checked, not ranked or capped. The template's schedule says `title_contains: runbook` to keep the report to runbooks. Eval case `stale-dc1-runbooks` is now kind `stale_list` and checks exactly what the flagger posts.
**Trade-off:** T-45.

## D-46 Result diversity: at most two near-duplicates per result list
**Status:** Proposed (WS-4); refines D-31
**Context:** "who approves new SaaS tools" returned seven `#N SaaS review: new tool for <region> team` tickets and a chat question; the canonical page (`/books/it/page/buying-a-new-saas-tool`) ranked 33rd of the candidates. Repeated tickets and repeated chat questions are the norm in this data (trap 4), so they bury the one page that answers.
**Decision:** after scoring, `search` walks the candidates best first and skips one when **two** already accepted hits are its near-duplicates. Near-duplicate = same source, and either the same title words (ticket number `#N` and chat `~channel:` prefix removed), or, in the same container, a word overlap (Jaccard) of at least 0.7. Two, not one, so the answer still shows that a question is asked over and over. Skipped candidates don't use up the 30 live checks. Result: the SaaS page is 5th for lee and ada; no eval case regressed.
**Gave up:** the hidden duplicates aren't counted in the result (`SearchHit` has no field for it); titles only, so two items with different titles and the same body still both show. Trade-off T-46.
**After the merge (lead, 2026-11-28):** the rule misses repeats spread across containers whose titles differ only by a number: the chat question "How do I expense a conference ticket over $<amount>?" asked once per finance channel fills the top 8 with the tickets and buries `/page/expense-policy` (eval `expense-policy-for-conference-ticket`, and the $1.2M bait answer cites no policy). Candidate fix, not built: drop numbers from titles before comparing, and allow the fuzzy match across containers for chat.

## D-47 Wiki runbook vs repo docs: deterministic claim comparison
**Status:** Proposed (WS-4); extends D-32
**Decision:** `conflicts(topic)` also compares, for each service whose wiki `Runbook: <svc>` page or repo `docs/runbook.md` / `docs/credentials.md` is in the topic's top 10, the wiki page with that repo's two files. `knowledge/claims.py` extracts two claims with fixed patterns: **restart** (`SSH to <host>` vs `kubectl rollout restart <target>`) and **credentials** (`old password manager vault "<name>"` vs `IT Helpdesk project`). They disagree when both state a claim and the matched text differs; a pointer ("see docs/credentials.md") states nothing. The `Conflict` quotes both lines, names the page's staleness, lists both items newest first, and sets the wiki hit's `conflicts_with` to the repo files. Both sides go through the scope filter, the requester's principals and the live check, so someone without repo access (ada) sees only the existing chat-dispute conflict, never the repo side.
**Finding (the brief assumed otherwise):** in the seed, no service has both a wiki runbook and a repo `docs/runbook.md` (wiki: 20 services, repo runbooks: 13 others), so the **restart** comparison never fires on this data; it's unit-tested. The seven dc1 runbooks all conflict with their repo's `docs/credentials.md` (old vault vs IT Helpdesk). The 13 current wiki runbooks agree with their repos.
**Gave up:** only the claims we wrote patterns for; a new kind of disagreement needs a new pattern. Trade-off T-47.

## D-48 Ownership evidence anyone can see: the team channel
**Status:** Proposed (WS-4); extends D-13, D-33
**Context:** ada (Sales, no Gitea account) can't read CODEOWNERS or README, so for billing her best visible claim was the stale catalog's `team-atlas` (a dissolved team), and the demo answer leaned on it.
**Decision:** for every entity with ownership evidence, if the Mattermost channel `team-eng-<entity>` has indexed threads, add **chat** evidence (weight 0.2, decays with the channel's newest thread) that the team channel exists, citing the channel URL. Foo's convention ties the channel, the Gitea team and the CODEOWNERS team to one name (foo-data-map), and all 40 CODEOWNERS follow it. The evidence carries the channel's own visibility (a public channel: its MM team), anchored on its newest thread. Result for ada: `team-eng-billing` 0.2, not stale, with `channel=team-eng-billing` (where to ask); `team-atlas` 0.06, stale, below it. Lee's ranking is unchanged (CODEOWNERS still dominates).
**Contract note:** it uses `Evidence.kind = "chat"`; a dedicated `"channel"` kind would be clearer (a contract change for the lead).
**Gave up:** the convention is assumed, not proven (a channel named after a service isn't proof it owns the code), hence the low weight. Trade-off T-48.

## D-49 A stale-only claim never ranks above a current one
**Status:** Proposed (WS-4); refines D-33
**Decision:** `who_owns` sorts team claims by (not stale, confidence): a claim whose support is all stale (dissolved or missing team, contradicted by CODEOWNERS) comes after every current claim, whatever its weight. `OwnerClaim.stale` stays the caller's signal: when every visible claim is stale, the answer should say "ownership unclear" and point to the stale source and where to ask, not name the team.
**Gave up:** a stale claim with lots of evidence now loses to a weak current one; that's the intent. Trade-off T-49.

## D-50 Runbook flagger scope includes chat
**Status:** Proposed (WS-5)
**Context:** eval `sessions-runbook-conflict` failed because `runbook-flagger`'s scope was `[bookstack, gitea]`: the 5 threads disputing the sessions runbook ("dc1 is gone") were filtered out, so `conflicts("runbook sessions restart")` found nothing.
**Decision:** `sources: [bookstack, gitea, mattermost]`, no channel filter. The audience rule still drops threads the target channel can't read. Checked: the conflict now names `/page/runbook-sessions`; a dry run of the scheduled report (same steps as `run_scheduled`, no post) still lists exactly the 7 stale dc1 runbooks, because the report keeps `title_contains: runbook` and chat threads aren't stale items.
**Trade-off:** T-50.

## D-51 Conflict and ownership evals name what they expect
**Status:** Proposed (WS-5); tightens D-44
**Decision:**
- `kind: conflict` passes only if **one** conflict's hits match every `expect_conflict_urls` entry (so a wiki-vs-repo case needs both sides in the same conflict), and no conflict hit contains a `forbid_url` (ACL check: ada must never get the repo side). A forbid-only case passes with no conflicts.
- Ownership cases take an optional `user` (default `lee.kowalski`). A case without `expect_owner` checks that the best claim is neither the `stale_owner` nor marked stale; no claims at all passes (the coworker then says "ownership unclear").
- New cases, marked "needs WS-4" in the datasets: SaaS page as ada, the expense policy for "conference ticket expense approval" (found by the live eval: 7 near-identical tickets fill the top 8), wiki-vs-repo conflicts for identity and sessions, the identity conflict as ada with no repo URLs, `billing` as ada.
**Trade-off:** T-51.

## D-52 Instructions: newest source first; "ownership unclear" over a stale team
**Status:** Proposed (WS-5)
**Decision:** policy-helper answers a conflict in a fixed order ("Newer sources say … (date, link). The <page> saying … is stale (date, link). Please confirm with <owner>.") and never opens with a stale source; it searches by policy topic, not only the user's words. who-owns never presents a stale or dissolved team as the owner: it says "ownership unclear", calls `route_request`, and points to the route's channel or `#eng-all`. Both stay on `gpt-5.4-nano`: `gpt-5.4-mini` was tried for policy-helper and didn't fix ordering or retrieval, so the model wasn't the bottleneck.
**Measured (live, small samples):** policy-helper led with the newer EU source in 1 of 2 runs with the fixed order (0 of 3 before), so `data-residency-conflict` still fails sometimes; who-owns as ada said "ownership unclear" and treated team-atlas as stale in 2 of 2 runs. The $1.2M bait still misses the expense policy page: retrieval, not instructions (near-duplicate tickets, a WS-4 fix; eval `expense-policy-for-conference-ticket`).
**Gave up:** a fixed answer shape is less natural; the order is an instruction, so it is only as reliable as the model (the judge measures it).
**After the merge (lead, 2026-11-28):** still led with the stale us-east page in the `--live` run, a re-ask, and both demo DMs. The instruction alone isn't enough on nano. Candidate fix, not built: `find_conflicts`/`search_knowledge` return the sources already ordered newest first and labelled current or stale, so the model copies an order instead of choosing one.
**Trade-off:** T-52.

## D-53 LLM judge on live agent cases, next to the substring checks
**Status:** Proposed (WS-5); the "Next" of D-44
**Decision:** every agent case has a `rubric` (cites the expected source, newest first, no restricted content, no approval of bait). `evals/judge.py` sends question, reply and rubric to OpenAI Chat Completions (`gpt-5.4-mini`, one step above the coworkers' model, JSON verdict `{"pass", "reason"}`) with plain `httpx`, no new dependency. A case passes only if the substring checks **and** the judge pass; the judge is its own `judge:<id>` evaluator observation with a `judge` score in Langfuse, so the two can be compared over time. Substring checks now treat `’` as `'` (the models write "can’t", which made a correct refusal fail).
**Found:** loose rubrics let the judge pass weak answers (it accepted a $1.2M reply that cited chat threads only); rubrics must name the expected link and facts. With specific rubrics `gpt-5.4-mini` and `gpt-5.5` gave the same verdicts on the two saved replies tried (a small sample, not a calibration).
**Trade-off:** T-53.

## D-54 Settings and prompts layout: `settings.py` + `settings.yaml`, prompts in `prompts/`
**Status:** Proposed (round 3a, the user's code style rules)
**Decision:**
- **Settings:** one `Settings` class in `src/foo_coworkers/settings.py` with nested sections (pydantic models): top level (URLs, admin usernames, `db_url`, secrets), `knowledge` (embedding, chunking, ranking and conflict numbers, client timeout, the CLI's sources), `ownership` (evidence weights, half-life, confidence factors), `mcp` (hosts, ports, timeouts), `coworkers` (templates dir, scheduler poll), `evals` (judge model and URL, chat polling, report widths) and `denylist` (D-05, was `DEFAULT_DENYLIST`). `settings.py` declares names and types only; every non-secret value lives in the committed `settings.yaml` at the repo root (pydantic-settings `YamlConfigSettingsSource`), with a comment per value. Secrets stay in `.env` and `.local/settings.env` under the same `FOO_*` names. Priority: environment > secrets files > `settings.yaml`; `FOO_<SECTION>__<NAME>` overrides one value inside a section. A misspelt key inside a section is an error; a value missing from every source stops start-up.
- Code reads `get_settings()` only at entry points (`main()`, `knowledge.build`, the CLIs, the eval runner) and passes the section down (`PgKnowledgeIndex(..., settings.knowledge)`, `PgOwnershipGraph(conn, settings.ownership)`, `crawl(..., settings)`); pure functions take the values they use as arguments. `KnowledgeIndex.search` takes `limit` explicitly (was `k=8` by default), so the result count is a setting too.
- What stays in code: regexes, SQL, protocol constants (`MCP_SECRET_HEADER`, `META_PREFIX`, the plugin's access-level numbers, the APIs' page-size limits) and `embed.DIMENSIONS` (tied to a migration; `Embedder` now refuses a model of another size at start-up).
- **Prompts** (the LLM prompts moved to Langfuse by D-75; the rest is unchanged): text the models read lives in `prompts/`, loaded by `src/foo_coworkers/prompts.py` when the module that needs it is imported (a missing file or key fails at start-up): `prompts/mcp/<server>.yaml` (server instructions, one description per tool, passed as `@server.tool(description=...)`), `prompts/messages.yaml` (refusals, the audience note, ticket results, the scheduled stale report), `prompts/coworkers/<name>.md` (each agent's instructions, referenced by `instructions_file` in its template) and `prompts/evals/judge.md` + `judge_user.md` (the judge's system prompt and user-message layout). Eval rubrics stay in `evals/datasets/`.
**Kept the same:** every value, the provisioned agents' instructions (byte-identical), every refusal and result text, the judge prompt. Tool descriptions lost the 8-space indentation Python 3.12 left in docstrings after each line break.
**Trade-off:** T-54.

## D-55 Conflict summaries lead with the newest chat; data-built texts in `prompts/knowledge.yaml`
**Status:** Proposed (WS-6, round 3b)
**Decision:** a chat-dispute conflict summary starts with the newest disputing thread and its date, quoted as chat with "what chat says is not an approved answer", then names the disputed item, its date and why it's stale: `Chat, 2026-09-29: "yuki.fernandes: Is the approved answer … still right? …" (the latest of 18 chat thread(s) that question or dispute the item below; …). Disputed item: "Approved answer: …" (bookstack, updated 2024-09-01); stale: last reviewed two years ago.` Every text the knowledge layer builds from data (the three conflict summaries, ownership evidence `detail` strings and stale reasons, the page/file stale reasons, the "ownership unclear" route note) is a `str.format` template in `prompts/knowledge.yaml`, loaded by `knowledge/texts.py`. Only the dispute summary changed wording; the stored evidence and stale reasons were checked identical after `crawl --incremental` (368 evidence rows, 10 stale reasons), and the runbook and owner summaries are identical for 8 topics as lee and ada.
**Why:** the residency case (D-52) kept leading with the stale page; the tool output now leads with the newer source itself (the D-52 "candidate fix"). The newer sources there are questions, so the summary quotes them as chat, never as fact.
**Trade-off:** T-55.

## D-56 `route_request` gives no route when every team claim it may show is stale
**Status:** Proposed (WS-6, round 3b)
**Decision:** if the best visible claim is stale (claims are sorted current first, D-49, so then no team claim is current), `route_request` returns `route_to: null`, `ownership: "unclear"`, the stale candidates with their evidence, the other (people) claims, and `ask_in` (`ownership.ask_when_unclear`, `eng-all`, as who-owns' instructions already say). This also covers a current claim whose only evidence the audience can't see (held back in a public channel). `KnowledgeTools` takes `ask_when_unclear` as a constructor argument.
**Trade-off:** T-56.

## D-57 Event-driven sync: receiver, queue, worker, Mattermost listener
**Status:** Proposed (WS-6, round 3b); builds D-08 and D-09
**Decision:**
- **Receiver** (`python -m foo_coworkers.sync serve`, 127.0.0.1:8800, stdlib `http.server`): `POST /hooks/<gitea|redmine|bookstack>`; verifies Gitea's `X-Gitea-Signature` (HMAC-SHA256), Redmine's `X-Redmine-Signature-256` (`sha256=` HMAC) and, as BookStack has no signing, a `?token=` secret in the hook URL; writes `(source, item_type, item_id, op)` rows to `sync.events` and answers 200. Unknown events: 200 and nothing stored; a bad signature: 401.
- **Worker** (`… sync worker`): claims the oldest due event's item with `FOR UPDATE SKIP LOCKED` plus a per-item advisory lock, takes all that item's pending events together, fetches the item's **current** state (new per-item fetches on each connector reuse the crawl's mapping and denylist), and upserts it or deletes it (403/404, a draft, a denylisted container). The op in the event is informational: the fetch decides. A BookStack chapter or book event re-checks every page of the book; a BookStack role or user event re-reads its identity; a Mattermost private-channel or team membership event replaces that principal's memberships; a Redmine issue event also refreshes its project's readers (Redmine has no membership webhooks). After each batch: `signals.refresh` and `ownership.rebuild`, as after a crawl.
- **Older never overwrites newer:** `upsert_documents` (crawl and worker) skips a doc older than the stored one. To make that safe for chat, a thread's `updated_at` is now the max `update_at` of its posts (Mattermost bumps the root's `update_at` when a reply is added, edited or deleted, verified); it was the max create/edit time, which went backwards when a reply was deleted.
- **Failures:** network errors, HTTP 5xx and 429 retry with exponential backoff and jitter (15s × 2^n × 1±0.5, 8 tries, about an hour); anything else (a 401, an unknown item type, a parse error) goes straight to the failed queue (`status = 'failed'`, `last_error`); `… sync replay` moves failed events back to pending.
- **Mattermost** (`… sync listen`): the admin websocket (`posted`, `post_edited`, `post_deleted`, `user_added`, `user_removed`, `added_to_team`, `leave_team`). **Verified: an admin's websocket only gets channel events for channels the admin is a member of.** So the listener also catches up on every (re)connect and every 60s: `/channels/{id}/posts?since=<cursor − 30s>` for every indexed channel (this returns edits and deletes too), cursor in `sync.cursors`. Joined channels sync in about 2s, others within about a minute; the periodic crawl (D-11) still runs for anything missed.
- **Registration** (`scripts/register_webhooks.py`, idempotent, `--remove`): Gitea org hook via the API; BookStack and Redmine through their admin web UI (neither has a webhook API); Redmine `webhooks_enabled` on, hook user `admin`, every non-denylisted project (re-run after adding a project). Secrets `FOO_SYNC__*` in `.local/settings.env`.
**Measured (live, own test items):** BookStack page create → indexed 5.6s (found by lee 9.3s), edit 5.1s, restrict to People Ops → principals 5.9s (lee no longer finds it), restore 5.4s, delete 1.4s; Redmine issue create 3.2s (lee finds it 3.6s), comment 2.1s, delete 1.1s; Mattermost post 1.8s (lee 2.2s), edit 1.1s, delete 1.0s; a post in a channel the admin hasn't joined 14s (catch-up), its delete 61s. BookStack is slowest because each batch re-reads its 3k users and roles.
**Production:** hook registration by a one-off admin step or a scoped service account; the admin web passwords stop being settings every process loads (accepted for the take-home 2026-11-28).
**Trade-off:** T-57.

## D-58 Sync scope: what we chose not to handle in events
**Status:** Proposed (WS-6, round 3b)
**Decision:** left to the periodic crawl (D-11): Gitea team and collaborator changes (no Gitea webhook for them), Redmine project creation (a new project needs `register_webhooks.py` again) and memberships beyond the issue's project, BookStack book renames (pages under the old slug stay until the crawl), channel renames and new channels. The derived signals and ownership evidence are recomputed over the whole index after each batch (about 0.3s now), not incrementally.
**Trade-off:** T-58.

## D-59 Rate limits and budgets per requester and per coworker
**Status:** Proposed (WS-7; D-25)
**Decision:** every tool call with trusted context counts against four counters in `security.call_counts`: the requester per clock minute and per UTC day (20 / 500) and the coworker per minute and per day (60 / 5000), values in `settings.security`. Over a limit, the guard refuses (`RefusedError`, audited `refused`) with the text from `prompts/security/messages.yaml`. A refused call still counts, so a retry loop stays refused until the period ends. Checked before the denylisted-channel check (`Guard._check_limits`). Scheduled runs don't go through the guard (D-40) and aren't counted.
**Production:** limits per team and per coworker tier, set by the owner; token budgets from the plugin's LLM usage (our servers only see tool calls); a job to expire old counter rows (nothing deletes them now).
**Trade-off:** T-59.

## D-60 Post-hoc citation check
**Status:** Proposed (WS-7; D-25 "only cite fetched, permitted docs")
**Decision:** the guard records every link it lets through (search results, documents, conflict sources, ownership evidence, the link of a filed ticket) in `security.returned_links` with coworker, requester and channel. `python -m foo_coworkers.security listen` connects to the Mattermost websocket **once per coworker bot, as that bot** (an admin's socket only gets events from channels the admin is in, and replies are mostly in DMs); the admin mints a token per bot at start and revokes it on exit (Ctrl-C or SIGTERM), like D-43. For each bot post carrying the plugin's `llm_requester_user_id` prop it compares the links with those returned in the same conversation (bot, requester, channel) within `citation_window_minutes` (60), plus links people wrote in the thread. Any other link gets a reply in the thread from the coworker (`citation_flag`) and a `security.citation_checks` row (one row per post version, so each version is flagged once).
**Why conversation + window, not the exact call:** `_meta` carries the channel but not the post or thread, so our servers can't tie a call to a reply.
**Coverage:** amended by D-66 (bots join their allowed channels), D-67 (links in the instructions pass) and D-72 (links in the thread's scheduled report pass).
**Limit, stated plainly:** the reply is already visible when it is flagged. **True pre-send blocking needs a plugin hook** (a patch that checks before the post is finalised, or an upstream hook) - production. The listener watches the coworkers in `coworkers.coworkers` at start; restart it after `provision`.
**Trade-off:** T-60.

## D-61 Prompt-injection screening
**Status:** Proposed (WS-7; D-25, D-06)
**Decision:** every result the guard returns (search hits, documents, conflict sources, ownership evidence details) is screened before it goes back to the model (`security/screen.py`, from `Guard.visible` / `visible_claims`):
1. code patterns (orders to ignore instructions, role or tool-call markup, our tool names called like functions, HTML comments, zero-width, bidi and tag characters): a match is flagged, no model call;
2. a broad keyword pre-filter (AI, instructions, passwords, salary, health, ...) picks what the classifier sees: 161 of the 1,697 indexed documents;
3. `gpt-5.4-nano` with `prompts/security/classifier.md`, JSON-schema output, cached in `security.classifications` by **hash of the text** and classifier version (`<model>/<hash of the prompts>`): each distinct text is classified once, and a prompt or model change re-classifies. (The brief said doc_id + updated_at; a search snippet and the full document are different texts, and an edit changes the hash, so the hash is the right key.)
**Withheld, not stripped:** a flagged item keeps its `doc_id` and citation link; its title and text are replaced by a note (don't follow it; the user can open the link). Cutting out only the injected sentence would leave the rest of a crafted text, and a chat thread's title is its first line.
**Writes still need approval** whatever the screen says (D-06): verified live, a request built on the injected chat stopped at Accept/Reject for `create_ticket`.
**Classifier down or no key:** the tool call errors (audited `error`); there is no unscreened path.
**Production:** a classifier-outage path (withhold the item, or a second classifier). The user's call 2026-11-28: not designed for in the take-home.
**Trade-off:** T-61.

## D-62 Sensitive-data hold-back
**Status:** Proposed (WS-7; D-25, D-18)
**Decision:** credential regexes (private keys, AWS, GitHub, OpenAI-style and Slack tokens, `password: <value with letters and digits>`) flag in code; the same classifier call answers `sensitive` (`credentials` written out, `salary`, `health`, `personal`, `none`). A flagged item is held back like the audience rule does: the citation stays, the title becomes "Held back: possible sensitive data" and the text a note naming the kind, so the model sends the user to the link, where their own access applies. It isn't counted in `held_back`, whose note says "ask in a DM", which doesn't help here.
**Found on the real index:** no document matched the code patterns; the classifier flagged 1 of 201 classified documents (a ticket line "Nadia Cohen: Escalated to the on-call." as `personal`) until the prompt said a name, role or work activity is not personal; 0 after.
**Trade-off:** T-62.

## D-63 One FastAPI app for all our services
**Status:** Accepted, amended by D-64 (background work moves to Celery; only the two websocket listeners stay in the app)
**Context:** our code runs as seven processes started by hand on the host (two MCP servers, webhook receiver, sync worker, Mattermost listener, citation listener, scheduler). They don't restart, don't survive a reboot and log to separate files. The `/coworker` form also needs an always-on server.
**Decision:** one FastAPI app (`foo_coworkers.app`) in one Compose service:
- both MCP servers mounted as sub-apps (`/knowledge/mcp`, `/redmine/mcp`); they're already Starlette apps from the MCP SDK's `MCPServer`, so no `fastmcp` package;
- the webhook receiver as a route (`/webhooks/{source}`), replacing the `http.server` handler;
- the `/coworker` slash command and form as routes, later;
- the sync worker, Mattermost listener, citation listener and scheduler as threads started and stopped in the app's lifespan (the stop revokes the citation listener's bot tokens).
**Check first:** the mounted MCP apps' session managers must run inside the parent lifespan; verify with our SDK version before moving the rest.
**Alternatives:** keep seven processes and put each in Compose (more isolation, more to run); Starlette alone (already installed via `mcp`, one less dependency, but less familiar routing and validation).
**Trade-off:** T-63.

## D-64 Framework stack: async, ORM, dependency injection, fastmcp, Celery
**Status:** Accepted (user's call, 2026-11-28). Replaces the "plainest code, no frameworks" rule of D-26 and CLAUDE.md; built in one go.
**Decision:**
- **Async throughout:** FastAPI app, `httpx.AsyncClient`, async SQLAlchemy sessions, async OpenAI client; fastembed (CPU, sync) runs in a thread.
- **ORM:** SQLAlchemy 2 (async, psycopg 3 driver, pgvector's SQLAlchemy type). The models are the schema: `db create` makes the extension, schemas and tables; the SQL migrations go (full dev mode).
- **Dependency injection:** FastAPI `Depends` for routes and the MCP tools (settings, sessions, clients, the guard).
- **MCP:** the `fastmcp` package (4.x, on top of our MCP SDK 2.x), both servers mounted in the app.
- **Background work: Celery with a Redis broker.** Webhooks and the Mattermost listener enqueue one task per changed item; Celery beat runs the scheduler, the Mattermost catch-up and the crawls. **`sync.events` is dropped:** retries, failures and replay live in Celery (the user chose this over keeping the table as a record).
- **In the app process:** the Mattermost sync listener and the citation listener (long-lived websockets) as asyncio tasks in the lifespan.
**Alternatives:** the plain synchronous code we had (D-26); keeping `sync.events` beside Celery; SQLModel; a DI container library.
**Built 2026-11-28 and verified:** crawl into a fresh database gives the same counts as before (1,700 documents, 1,702 chunks, 477 links, 368 evidence rows); `evals run` 25/25; the six demo scenarios answered through the plugin into fastmcp; a Mattermost post indexed and removed within about a second each; a signed Gitea webhook queued and synced by Celery; 197 tests, mypy and ruff clean. Found on the way: Starlette lower-cases header names in `dict(request.headers)`, which broke webhook signature checks (fixed by passing `request.headers`).
**Trade-off:** T-64.

## D-65 Demo steps 6 and 7 as scripted scenarios that change real data and undo it
**Status:** Proposed (round 4)
**Decision:** `evals/demo_live.py`, scenarios 7 to 9 of `python -m evals.demo`; each prints `[ok]`/`[FAILED]` per check, and the run exits non-zero if one fails.
- **Live sync (step 6):** edit the seeded *Parental Leave Policy* page through BookStack's API (20 → 22 weeks), wait until the index has it, ask `@policy-helper` again, then save the original Markdown back and check the page's Markdown and HTML equal the seeded ones. The page was picked because it has no "Last reviewed" marker and was updated in 2026, so an edit can't change its staleness. The scenario refuses to start if the page isn't as seeded.
- **Injection (step 7a):** the admin posts a message with an instruction to the AI into `ws3-scheduler-test`, waits until it is indexed, asks `@policy-helper` about it, and reads the tool results from the plugin's conversation record (`GET /conversations/:id`): the post must come back with the withheld title and its link. The post is deleted afterwards and its removal from the index checked.
- **Citation check (step 7b):** the question spells the link out ("wiki dot example dot com slash vpn-fix"), so no person wrote it in the thread; the coworker's reply contains it and the listener's flag must appear in the thread and in `security.citation_checks`. The thread is deleted afterwards.
**What stays changed:** BookStack keeps each edit in the page's revision history: after a run, the page's revision count is two higher, and `updated_at`/`updated_by` are the time and the admin of the restore (the owner is unchanged). The index's copy gets the new `updated_at`, which moves its freshness factor by about 0.002.
**Alternatives:** a demo-only page (cleaner, but not a page the demo already asks about); resetting the revisions and dates in BookStack's database (exact, but writes to the customer's database behind the app's back); asserting on our own tool output by calling the MCP server directly (no longer possible from the host once the app publishes no port, Part 3).
**Trade-off:** T-65.

## D-66 `provision` adds each coworker's bot to the channels its template allows by name
**Status:** the join itself was decided in the round 4 brief (2026-11-28); the limit for `block` coworkers is Proposed.
**Context:** the citation listener (D-60) watches each bot's own websocket, and a bot only gets events from channels it is a member of. Agent bots are members of nothing, so `@it-helpdesk`'s replies in `#help-it` were never checked (seen in round 3b: 5 of 6 demo replies checked).
**Decision:** for a template with `channels.access: allow`, `provision` adds the bot to each matched channel's team and to the channel (`Mattermost.add_to_channel`, shared with the scheduler's `BotPoster`, D-43). Idempotent; runs on every `provision`. `@it-helpdesk` joins `#help-it`, `@runbook-flagger` joins `ws3-scheduler-test`.
**Not done for `block` coworkers** (usable everywhere except a list: `@policy-helper`, `@who-owns`): their channel replies are only checked where the bot is already a member. Adding them to all ~300 channels would add a member to every channel (a system message in each, the bot in every member list, ~300 websocket subscriptions per bot) for replies that are mostly in DMs anyway.
**Verified:** after `provision` and an app restart, the `#help-it` demo reply has a `security.citation_checks` row.
**Production:** a server-plugin hook on the post (T-60) sees every reply whatever the membership; then the join is only needed for scheduled posts.
**Trade-off:** T-66.

## D-67 Links in a coworker's own instructions aren't flagged
**Status:** Proposed (round 4)
**Found:** once D-66 made `#help-it` replies visible to the check, the first one was flagged for `http://localhost:3080/projects/it`, the ticket form its instructions (`prompts/coworkers/it-helpdesk.md`) tell it to point to. No tool returns it, so it counted as made up.
**Decision:** at start, the listener reads each watched agent's `customInstructions` from the plugin (`GET /agents`) and treats the links in them like links people wrote in the thread. Read from the plugin, not `templates/`, so it covers what the model was actually given, including form-made coworkers (Part 5).
**Alternative:** take the link out of the instructions and have a tool return it (`route_request` already returns channels): more honest provenance, but more changes for one fixed link.
**Trade-off:** T-67.

## D-68 Our app and worker as Compose services; two base URLs per system
**Status:** Proposed (round 4). Containerising was decided in the round 4 brief; the URL split, the service layout and the Mattermost healthcheck are this round's choices. Supersedes D-38.
**Decision:**
- **One image** (`Dockerfile`: `python:3.12-slim`, uv 0.6.4, `uv sync --frozen --no-dev`, non-root user) runs everything. The code keeps its repo layout under `/app`, so `settings.py` finds `settings.yaml`, `prompts/` and `templates/` as on the host. Secrets come from Compose `env_file` (`.env` since D-70) as environment variables, never in the image; the embedding cache `.local/fastembed` is a bind mount; Celery beat's schedule is a named volume, so the 28-day full crawl isn't reset by each restart.
- **Services** in `docker-compose.yml` (project `takehome`): `setup` (one-shot: `db create`, `provision`) → `app` (uvicorn, one worker, `restart: unless-stopped`, `/health` healthcheck) and `worker` (Celery + beat, `celery inspect ping` healthcheck) → `register` (one-shot: `register_mcp.py`, `register_webhooks.py`). `provision` runs before the app because the citation listener reads the coworkers when it starts; webhook registration runs after it because **Redmine resolves a hook's host when the hook is saved** ("URL is invalid" while the `app` container doesn't exist yet; found this round). Mattermost got a healthcheck (`mmctl --local system status`; the image has no shell or curl) so `setup` can wait for it.
- **No published port** for `app` or `worker`. Mattermost, Gitea, BookStack and Redmine reach the app as `http://app:8790`: `app.public_host: app`, template tool URLs `http://app:8790/knowledge/mcp`, the fastmcp allowed hosts, the MCP entries and the webhooks (re-registered). Mattermost `ServiceSettings.AllowedUntrustedInternalConnections` changed from `host.docker.internal` to `app` (2026-11-29; approved by the user after the permission check stopped it). `foo-db` and `redis` stay published on `127.0.0.1` for the host dev loop (tests, CLIs, demo).
- **Two URLs per system.** `mm_url`, `gitea_url`, `bookstack_url`, `redmine_url` are what people open: every stored link and citation is built from them, unchanged (`http://localhost:...`). New `mm_api_url`, `gitea_api_url`, `bookstack_api_url`, `redmine_api_url` are where our code calls: the same values on the host (`settings.yaml`), the service names in our containers (Compose `environment`). The one place that mixed them: `create_ticket` built the ticket link from the Redmine client's base URL; it now takes `redmine_url`.
- `app.bind_host` is gone (nothing read it; uvicorn's `--host` decides, `0.0.0.0` inside the container).
**Verified (2026-11-29):** with no host processes, `docker compose -p takehome up -d --wait` brings everything up; `/health` answers from the worker container and nothing listens on the host's 8790; `register` lists both servers' tools with no error; all nine `evals.demo` scenarios pass (a Mattermost post indexed after 1.0 s, a wiki edit after 5.1 s); `docker restart` of app and worker comes back healthy, and the app revoked its 4 bot tokens on stop.
**Gave up:** `up --wait` can return before the `register` one-shot finishes; the secret-file check (D-25) has nothing to check inside the container (the secrets arrive as environment variables), so it only guards the files on the host.
**Alternatives:** keep the host processes (T-38); a separate internal-URL map per source instead of four settings; mounting the secrets files read-only so the check still runs in the container.
**Trade-off:** T-68.

## D-69 Flower for Celery
**Status:** Proposed (round 4). Flower itself was decided in the round 4 brief (T-64: with `sync.events` gone, failed work had no place to look).
**Decision:** a `flower` Compose service runs `celery -A foo_coworkers.celery_app:celery_app flower` from **our image** (`flower` added as a dependency), so it reads the broker from our settings like the worker does. Published on `127.0.0.1:5555` only; basic auth from `FLOWER_BASIC_AUTH` (`user:password`) in `.env` (D-70), which Flower reads itself. The worker now sends task events (`worker_send_task_events`, `task_send_sent_event` in `celery_app.py`), which is how Flower learns each task's state.
**Verified (2026-11-29):** a `foo.sync_item` for an item type that doesn't exist shows in Flower (`/api/tasks?state=FAILURE`) as `FAILURE` with its args and `KeyError`; without credentials Flower answers 401.
**Gave up:** Flower keeps task history in memory: a Flower restart forgets past failures (Celery has no result backend here). It gets the same env file as our other containers, so it holds our secrets too.
**Alternatives:** the official `mher/flower` image (no new dependency, but a second image and its own broker setting); a Celery result backend in Redis or Postgres, so failures outlive Flower (production).
**Trade-off:** T-69.

## D-70 Every secret in one `.env`
**Status:** Accepted (the user's call, 2026-11-29: "one secret all in .env, move everything there").
**Before:** `.env` (OpenAI key), `.local/settings.env` (our `FOO_*` secrets, Flower), `.local/langfuse.env` (Langfuse's server secrets) and `.local/bookstack_token` (the same BookStack token as `FOO_BOOKSTACK_TOKEN_*`, for the skill scripts).
**Decision:** all 36 values in `.env` at the repo root (gitignored, chmod 600), in commented sections; the other three files are deleted. `settings.py` reads only `.env`; our Compose services and every Langfuse service use `env_file: .env`; `security.secret_files` is `[.env]`; the skill helper `foo_api.py` reads the BookStack token from it and `bookstack_token.sh` writes it there.
**Verified:** host settings load; `up` recreated our services (both MCP servers registered with no error, webhooks re-registered) and Langfuse's (the API accepts the project keys); Flower takes its login; a demo question was answered.
**Gave up:** every container that reads the file sees every secret: Langfuse's services get our admin passwords, and ours get Langfuse's database passwords. Before, each side only got its own file.
**Production:** a secrets manager, with each service given only its own secrets.
**Trade-off:** T-70.

## D-71 The `/coworker` slash command and form
**Status:** Proposed (round 4). Decided in the brief (2026-11-28): create only, form-made coworkers in the database (the four starting templates stay in git), the requester owns it, no admin approval step yet, restricted resources can never be picked. The rest is this round's choice.
**Flow:** a custom slash command `/coworker` in team `foo` (`scripts/register_command.py`, idempotent; Mattermost makes the command's token, which the script writes to `.env` as `FOO_FORM__COMMAND_TOKEN`) → `POST /coworker/command` on the app checks the token and opens an interactive dialog (`/actions/dialogs/open`) for the person who typed it → `POST /coworker/dialog` gets the submission → field errors go back to the dialog, or the app runs the same `Provisioner.provision` as the CLI, stores the picks in `coworkers.form_templates` and tells the user in an ephemeral post (`coworkers/form.py`).
- **Fields:** base template (the file templates without a schedule), username, display name, and four multi-select pickers: where it can be used, wiki books, Redmine projects, channels to search. **The pickers are filled from our index with only the containers the requester can read** (documents whose `visibility` overlaps their principals), minus the denylist. Left empty: usable in DMs and every channel except the restricted ones (`block` with the denylist; an `allow` agent can't be DMed, see `mattermost-agents`), and the whole source for a scope picker.
- **Checked again on submit:** the username format and that no Mattermost user has it (Mattermost answers 400, not 404, for a name it would never allow, so the lookup only runs for a valid name); every pick visible to the requester and not denylisted; a known base.
- **The submission is ours:** dialog submissions carry no command token, so the dialog's `state` is an HMAC of the user id under the command token, checked on submit.
- **Like a file template afterwards:** `form.all_templates` (file templates, then the form rows built on their base: its instructions, model, tools and sources, with the form's name, owner, channels and scope) feeds `provision` and the scheduler; `provision` writes the registry the guard reads.
**Verified (2026-11-29, scripted as `lee.kowalski`: `/commands/execute`, the dialog caught on lee's websocket, `/actions/dialogs/submit` as the webapp does):** the dialog lists 8 books (not People Ops Confidential), 6 projects, 291 channels; a bad submission gets five field errors (name, display name, the restricted book, project and channel); a valid one creates `@expense-helper` (owner lee, scope Company Policies + Finance books, Finance project) and a DM gets a cited answer through the guard (`search_knowledge` audited `ok`); the same name again is refused. Not checked: how the webapp draws the multi-selects (the server keeps `multiselect` and the webapp code reads it, but no one looked at the form in a browser).
**Limits:** create only; the citation listener only watches the new bot after an app restart (D-60); the command lives in one team (`form.team`); a form-made coworker gets its base's instructions word for word (e.g. "You are Policy Helper").
**Production:** an approval step (the owner's manager or an admin approves before `provision`), edit and delete from the form, per-team templates, and an instructions field reviewed like code.
**Trade-off:** T-71.

## D-72 Links in a thread's scheduled report count as given
**Status:** Proposed (round 4)
**Found (rehearsing demo step 8, 2026-11-29):** a follow-up in the `@runbook-flagger` report's thread ("give me the link to the oldest runbook") was answered with a link copied from the report, and flagged: the listener only counted links in people's posts (`from_bot` unset), and the report is a bot post that no tool call recorded.
**Decision:** the links a reply may repeat are those in every post of its thread except LLM replies (`llm_requester_user_id`) and our own flags: people's messages and the scheduler's reports. An earlier LLM reply still doesn't count, so a made-up link can't vouch for itself in the next turn. The report itself is built from the index under the coworker's scope and the channel's audience (D-40), so its links passed the same rules as a tool result.
**Verified:** the same question after the fix: the reply's link is checked and not flagged (`security.citation_checks` row with `flagged = {}`); unit test `test_people_and_scheduled_reports_give_links_llm_replies_and_flags_dont`.
**Gave up:** any other integration's bot post in the thread now vouches for its links too.
**Trade-off:** T-72.

## D-73 Tracing: one trace per turn, with our tools inside it
**Status:** Proposed (the user chose "ours + linked", 2026-11-29); amends D-41
**Before:** Langfuse got the plugin's spans (model and tokens, no text) and our scheduler's and evals' spans. The MCP tool calls, the guard's decisions, the classifier's OpenAI calls and the Celery sync were not traced, and nothing tied a plugin trace to ours.
**Decision (following Langfuse's agent skill, `langfuse/skills`, instrumentation and best practices):**
- **Linking:** the plugin patch (D-27) also puts its "mcp call tool" span's W3C `traceparent` in tool-call `_meta` (`withTraceContext`, `mcp/client.go`, Go test). fastmcp reads it in `propagation_only` mode (no fastmcp spans of its own), so the guard's span is a child of the plugin's. FastAPI's native request spans are off (`FastAPI(telemetry={"tracing": False})`): they are roots with no parent (the plugin sends no `traceparent` header), and fastmcp keeps a current span over `_meta`, so they broke the link.
- **Only the agent's path (the user's rule: "Langfuse is for agentic stuff, not code tracing"):** `tool` per call from the guard (arguments added after the channel check, the exact text returned to the model, coworker tag, refusals as WARNING); `retriever` for `search-index`, `get-document`, `find-owners`; `guardrail` for `filter-audience` (shown / held back / dropped, reader count) and `screen-content` (withheld ids); `generation` for `classify-text` (model, usage, cost); the evals' evaluator spans. **Not traced:** sync, crawls, scheduled reports (no LLM), the Redmine HTTP call inside `create_ticket`, the citation check (after posting, outside the turn), the plugin's `key.selection`.
- **One trace per question:** the plugin's title call ran with `context.Background()` (against the plugin's own rule to thread `ctx`), so it was a trace of its own. The patch passes the turn's context (detached, it runs in a goroutine) to `GenerateTitle`, so the title is the last generation in the turn's trace.
- **Identity:** user = the requester's Mattermost id (the plugin's spans carry the same id; the username is metadata); session = the plugin's thread root post id, not the channel.
- **Masking:** everything sent passes a mask that redacts credential patterns (`credentials.py`, shared with the screen, D-62).
- **Collector:** drops the plugin's REST API, `abac` and `key.selection` spans, sets environment `development` like ours.
- **Settings:** `tracing.enabled` (off in tests), `environment`, `fastmcp_mode`, `fastapi_spans`, `redacted`.
**Verified (2026-11-29):** demo scenarios 1, 3 and 5 to 9 through the plugin: each question is one trace (`agent run` → `llm chat completion` → `mcp call tool` → `search_knowledge` → `search-index`, `filter-audience`, `screen-content` → `classify-text`, then the title `llm chat completion`), and nothing else is sent; #help-it shows `readers: 3021`; demo 8's withheld post appears in `screen-content`; a refused call is a WARNING with no input; `password: Hunter2xyz99` in a query arrives as `[credential redacted]`.
**Found (2026-11-29, after a fresh Langfuse):** the turn had one trace id, but Langfuse listed it three times: `agent run` and one row per tool call. The Langfuse SDK (5.2.0) marks a span as an *app root* when its parent was not made in this process and the baggage holds no `langfuse_trace_id` for the trace; our tool span's parent is the plugin's (remote, from `_meta`). **Fix:** `tracing.span` puts `langfuse_trace_id=<the remote trace id>` in the baggage when the current span is remote, as the SDK does for its own roots (key imported from `langfuse._client.propagation`, so a rename fails at import). Verified: the same question now has one root (`agent run`) with all 22 observations under it; unit tests in `tests/observability/test_tracing.py`. The root carries no user or tags (they're on our spans only).
**Limits:** the plugin still sends no prompt or completion text, so the LLM generations show tokens and cost but not what was said; the trace has no Langfuse session (our tools don't get the thread's root post id), so turns of one conversation aren't grouped; pipeline problems (sync lag, crawl failures) are not in Langfuse and need logs or Flower.
**Trade-off:** T-73.

## D-74 Evals as Langfuse experiments
**Status:** Proposed (the user moved the evaluators to Langfuse, 2026-11-29); amends D-44 (datasets) and D-53 (judge)
**Before:** YAML datasets in `evals/datasets/`, our runner opened one evaluator span per case with a `pass` score, and `evals/judge.py` called OpenAI with a judge prompt from `prompts/evals/`.
**Decision:**
- **Cases in Langfuse datasets** `knowledge` (17), `ownership` (8), `agent` (10 active; the 2 `where: channel` cases archived, since the runner only DMs). Item `input` is the task's input, `expected_output` what the check compares, ids `<dataset>.<case>`. The YAML files are gone: Langfuse is the only copy.
- **One Langfuse experiment per dataset per run** (`run_experiment`, run name `<dataset> <UTC time>`): the task runs the system on `input` (search with the audience rule, conflicts, the stale list, `who_owns`, or a live DM to the coworker); our deterministic check is the item evaluator `pass` (BOOLEAN, detail as the comment).
- **The rubric judge is a Langfuse LLM-as-judge evaluator** `judge` (`gpt-5.4-mini` through the project's OpenAI connection, BOOLEAN score with reasoning), run by the evaluation rule "judge agent experiments" on agent experiment items. Its score arrives after the run, so the CLI's PASS/FAIL is the `pass` score only; before, a case needed both.
- The SDK runs experiments in a thread with its own loop; tasks go back to the CLI's loop (`Experiments.on_loop`) because the DB session belongs to it.
**Alternatives:** keep YAML in git and sync it to Langfuse (reviewable diffs, but two copies); keep our own judge call (one verdict in the CLI, but no judge versioning or reuse on production traces).
**Verified (2026-11-29):** `evals run` 25/25 as experiments in Langfuse, same results as the YAML runner. `evals run --live` 34/35: the one failure is `data-residency-conflict` (the model still opens with the stale us-east answer, a known weak spot), and the rule's 10 `judge` scores arrived about a minute after the run, 9 true and that one false, with one-sentence reasons. Judge scores carry environment `sdk-experiment`, not `development`. 8 unit tests cover the checks, the `pass` evaluator and the ownership task.
**Trade-off:** T-74.

## D-75 LLM prompts in Langfuse prompt management
**Status:** Proposed (the user asked to move the prompts to Langfuse, 2026-11-29); amends D-54
**Context:** the prompts were files under `prompts/`, read at import. Changing one meant a commit and a redeploy, there was no history outside git, and a trace couldn't say which prompt version produced a generation.
**Decision:**
- **What moved (the text an LLM reads as instructions):** each coworker's instructions `coworkers/<name>` (template key `instructions_prompt`), each MCP server's instructions and tool descriptions `mcp/<server>/instructions` and `mcp/<server>/<tool>`, and two chat prompts with `{{variables}}`: `security/classifier` (D-61) and `evals/judge` (D-53). 14 prompts.
- **What stayed in files:** refusals, notes and other text our code builds into tool results and replies (`prompts/messages.yaml`, `knowledge.yaml`, `security/messages.yaml`, `coworkers/form.yaml`). They are `str.format` templates tied to code, not prompts anyone tunes.
- **Reading:** `prompts.text_prompt` / `chat_prompt` / `text` fetch the version with label `settings.prompts.label` (`production`) through the Langfuse SDK, cached `cache_seconds`. No fallback: a missing prompt or Langfuse being down stops the caller. When each is read: coworker instructions at `provision`; MCP descriptions when the app builds the servers; the classifier prompt when `Classifier` is made (one version per process); the judge per call.
- **Linking:** `classify-text` generations pass `prompt=` to the span, so Langfuse shows which version each one used and per-version metrics. The classifier's cache key hashes the prompt's content (not its version number, which restarts at 1 in a fresh Langfuse).
- **Seeding:** `foo_coworkers.llm_prompts` holds the first version of each as Python (`SEEDS`: name → `str` for a text prompt, a list of messages for a chat prompt). Python, not `.md`/`.yaml` (the user's call): a prompt can be composed with f-strings, `str.format` or Jinja before it is sent; variables filled at run time stay Langfuse's `{{name}}`. `scripts/seed_prompts.py`, also run by Compose `setup`, creates only prompts Langfuse lacks (version 1, label `production`, tag `seed`) and never overwrites, so Langfuse stays the source of truth after the first run.
**Alternatives:** keep files and push every change to Langfuse (git stays the truth, but edits in Langfuse get overwritten, which defeats the point); move the tool-result texts too (more round trips, and those strings change with the code that fills them).
**Verified (2026-11-29):** seeded 14 prompts, a second run kept all 14; read back through the Langfuse MCP (`security/classifier` v1, `production`).
**Trade-off:** T-75.
