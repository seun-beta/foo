# Design decisions

Status: **Accepted** (agreed with the user) · **Proposed** (recommended, not yet confirmed) · **Superseded by D-NN**.
IDs are stable (skills, notes and `DESIGN.md` refer to them). Each decision's trade-off is in `docs/TRADEOFFS.md` (the T-NN listed in its row there). Verification details are in git history. Entries are grouped by layer; a new one takes the next free number (D-96), goes in its section and gets a row in both tables.

## At a glance

| Layer | What it is | Who builds it | Decisions |
|---|---|---|---|
| 1. Coworkers in Mattermost | one front door that hands off to team coworkers, approve/reject, `/coworker` with capabilities, pause | Agents plugin + our patch, templates, provisioner, form | D-03, D-15, D-19, D-42, D-71, D-77, D-78, D-84, D-85, D-90, D-93, D-94, D-95 |
| 2. Agent runtime | LLM tool loop, traces | Agents plugin + our patch (channel and trace context in `_meta`, input and output on spans) | D-19, D-27, D-73, D-92 |
| 3. Tools | four MCP servers (knowledge, Redmine, Gitea, BookStack); every call through the guard | us | D-04, D-06, D-16 to D-18, D-35 to D-37, D-79 to D-82 |
| 4. Knowledge | connectors, hybrid index, ACLs, ownership, ranking, conflicts, sync | us (modelled on Glean) | D-07 to D-14, D-30 to D-34, D-45 to D-49, D-55 to D-58, D-88 |
| 5. Governance, security, ops | denylist, audit, limits, screening, citation check, tracing, evals | us | D-05, D-23 to D-25, D-39, D-59 to D-62, D-73 to D-75, D-87, D-89, D-91, D-92 |

| ID | Title | Status |
|---|---|---|
| D-01 | Python | Accepted |
| D-02 | Own Python bot service | Superseded by D-19 |
| D-03 | One bot per coworker | Proposed |
| D-04 | Requester's rights AND coworker's scope | Proposed |
| D-05 | Restricted resources: admin-owned denylist | Proposed |
| D-06 | Writes need approval | Proposed |
| D-07 | Index knowledge | Accepted |
| D-08 | Event sources per system | Accepted |
| D-09 | Event pipeline and failure handling | Proposed; queue replaced by Celery (D-64) |
| D-10 | Model on Glean | Accepted |
| D-11 | Glean-style sync | Accepted |
| D-12 | ACLs as group principals + memberships | Accepted |
| D-13 | Ownership evidence | Accepted |
| D-14 | Ranking + conflict display | Proposed |
| D-15 | Coworker governance | Proposed |
| D-16 | Tools as MCP servers | Proposed |
| D-17 | Tool calls run as the requesting user | Proposed |
| D-18 | Audience rule | Superseded by D-91 |
| D-19 | Build layers 1–2 on the Agents plugin | Accepted |
| D-20 | Upgrade the stack | Accepted, done |
| D-21 | Reuse over build | Accepted |
| D-22 | Team coworkers + service desks | Proposed |
| D-23 | Langfuse, self-hosted | Accepted |
| D-24 | Evals for every layer | Proposed |
| D-25 | Code enforces, AI detects | Proposed |
| D-26 | Clean, production-ready code | Accepted; stack rule replaced by D-64 |
| D-27 | Plugin patch sends the channel in `_meta` | Accepted |
| D-28 | Four coworker templates | Superseded by D-77 |
| D-29 | Our own database | Accepted; amended by D-76 |
| D-30 | What we index; ACLs mirror each source | Proposed |
| D-31 | RRF ranking; signals nudge, never bury | Proposed |
| D-32 | Staleness and chat-dispute signals | Proposed |
| D-33 | Ownership evidence scoring | Proposed |
| D-34 | Live check per result; index every non-restricted channel | Proposed |
| D-35 | Server-computed write key | Proposed |
| D-36 | Own thin Redmine write server; no Gitea server | Proposed; amended by D-80 |
| D-37 | Refuse calls from a denylisted channel | Proposed |
| D-38 | MCP servers on host loopback | Superseded by D-68 |
| D-39 | Audit row per tool call | Proposed |
| D-40 | Scheduler writes reports itself | Superseded by D-83 |
| D-41 | Langfuse + OTel collector for plugin spans | Proposed; amended by D-73, D-92 |
| D-42 | Templates as YAML in git, provisioned via API | Proposed |
| D-43 | Bot token minted per scheduled post | Superseded by D-83 |
| D-44 | Deterministic eval checks | Proposed; amended by D-74 |
| D-45 | Stale reports list every stale item | Superseded by D-83 |
| D-46 | At most two near-duplicates per result list | Proposed |
| D-47 | Wiki vs repo runbook claim comparison | Proposed |
| D-48 | Team channel as visible ownership evidence | Proposed |
| D-49 | Stale-only claims rank last | Proposed |
| D-50 | Runbook flagger scope includes chat | Superseded by D-83 |
| D-51 | Evals name the expected document and requester | Proposed |
| D-52 | Instructions: newest source first | Proposed |
| D-53 | LLM judge on live agent cases | Proposed; amended by D-74 |
| D-54 | `settings.yaml` + `prompts/` | Superseded by D-76 |
| D-55 | Conflict summaries lead with the newest chat | Proposed |
| D-56 | No route when every claim is stale | Proposed |
| D-57 | Event-driven sync | Proposed; queue replaced by Celery (D-64) |
| D-58 | Sync scope left to the crawl | Proposed |
| D-59 | Rate limits per requester and coworker | Proposed |
| D-60 | Post-hoc citation check | Proposed |
| D-61 | Prompt-injection screening | Proposed |
| D-62 | Sensitive-data hold-back | Proposed |
| D-63 | One FastAPI app | Accepted; amended by D-64 |
| D-64 | Async FastAPI, SQLAlchemy, `Depends`, fastmcp, Celery | Accepted |
| D-65 | Demo steps that change real data and undo it | Proposed |
| D-66 | Bots join the channels their template allows | Proposed |
| D-67 | Links in instructions count as given | Proposed |
| D-68 | Compose services, no published port; two URLs per system | Proposed |
| D-69 | Flower for Celery | Proposed |
| D-70 | Every secret in one `.env` | Accepted |
| D-71 | `/coworker` slash command and form | Proposed; amended by D-78, D-95 |
| D-72 | Links in a thread's scheduled report count as given | Superseded by D-83 |
| D-73 | One Langfuse trace per turn | Proposed; amended by D-92 |
| D-74 | Evals as Langfuse experiments | Proposed |
| D-75 | LLM prompts in Langfuse | Proposed |
| D-76 | Cleanup: one Postgres, settings in Python, setup CLI | Accepted |
| D-77 | Front-door `@assistant` + team coworkers; routing as a suggestion | Proposed; amended by D-90 |
| D-78 | Capabilities chosen in `/coworker`; writes off by default | Proposed |
| D-79 | One write contract: exact-change Accept, your rights, link, undo | Proposed |
| D-80 | Gitea tools: draft PRs and comments as the requester | Proposed |
| D-81 | Redmine `update_ticket` | Proposed |
| D-82 | BookStack page edits: rights checked by us, admin token | Proposed |
| D-83 | No scheduled coworkers | Proposed |
| D-84 | Owner pause | Proposed; amended by D-93 |
| D-85 | Starter agents and form-only base templates | Proposed |
| D-86 | LLM model in settings; a template may override it | Proposed |
| D-87 | Render links in replies; the citation check is the safety net | Proposed |
| D-88 | Chunks carry where an item lives; the search tool tells the model how to query | Proposed |
| D-89 | The rubric judge is Jev, not the coworkers' model family | Accepted |
| D-90 | The front door hands an action to the team coworker, in the same thread | Accepted; amended by D-94 |
| D-91 | In channels the requester decides what is shared (replaces the audience rule) | Accepted |
| D-92 | Plugin spans carry input and output | Proposed |
| D-93 | A paused coworker says it is paused | Accepted |
| D-94 | A thread reply right after a coworker's answer to you continues with it | Accepted |
| D-95 | `/coworker` from Blank with your own instructions, or a template plus yours | Accepted |

---

## Foundations

**D-01 Python.** Our code is Python; other languages are fine for tooling we reuse or configure (D-21).

**D-02 Own Python bot service.** *Superseded by D-19.* A standalone bot with its own agent loop and approval buttons; dropped once the installed Agents plugin turned out to do most of it.

**D-03 One bot per coworker.** Each coworker is its own bot user, so audit and permissions are per coworker. The plugin creates a bot per agent. Over: one shared bot with personas (muddled audit trail).

**D-04 Requester's rights AND coworker's scope.** An item is used only if it is inside the coworker's configured scope **and** the requester can open it in the source. Stops the confused deputy. Enforced by D-12, D-17, D-18. *Production:* a central policy engine.

**D-05 Admin-owned denylist.** Not in TASK.md, and not a requirement: it is **our** safe default. The seeded *Acceptable Use of AI Tools (DRAFT)* page (unapproved, no owner) is customer content, not a spec; it only gave us the channel names. On by default: `payroll`, `hr-cases`, `security-private`, `exec-private`, `team-exec-*`. Our recommended extras: `team-fin-payroll`, `team-people-employee-relations`, the *People Ops - Confidential* book, Redmine `security` and `people`. One list (`DENYLIST` in `settings.py`), applied at indexing, in every tool result and to calls from a denylisted channel (D-37); teams can't override it. Configurable because the policy has no owner yet: whoever owns it gets a switch, not a code change.

**D-06 Writes need approval.** Reads auto-run; writes need Accept from the requester (`ask`). Every coworker has a named owner and every call is audited. Untrusted content can never trigger a write by itself. The plugin sets approval per tool server-wide, not per coworker.

**D-10 Model on Glean.** Reuse Glean's patterns for connectors, identity, permissions, ownership, ranking, governance and MCP (`glean-reference` skill). We differ on purpose: coworkers are team-owned and answer in channels, so we need the audience rule (D-18). Glean is the reference, not something we buy.

**D-19 Build layers 1–2 on the Mattermost Agents plugin.** The installed plugin (2.9.0, Entry licence) gives self-service agents, per-agent instructions, model, access lists and MCP tool grants, Accept/Reject approval, per-user identity to MCP servers, and traces. A probe showed per-user identity reaches MCP servers (`X-Mattermost-UserID`, unsigned) but the channel doesn't; D-27 fixes that. We build: the knowledge layer, the MCP servers, templates, scheduler, denylist and governance. Gave up: control of the loop, per-coworker approval, scheduled triggers.

**D-20 Upgrade the stack.** Mattermost 11.5 → 12.1, Redmine 6.0 → 7.0.3, Gitea 1.24 → 1.27.3 (three of four were unsupported or legacy; Gitea alone fixed 45 CVEs). Gave us Agents 2.x and Redmine native webhooks. Done by changing image tags and re-seeding, with no rollback path (the user's "keep it simple"). *Production:* a change-managed upgrade with backups and rollback.

**D-21 Reuse over build.** Before writing a component, check whether the tools or their ecosystem already do it (plugins, native webhooks, MCP servers), even in Go or Ruby. Our code is for what's distinctive: knowledge, permission rules, governance. Applied: the Agents plugin, Redmine native webhooks, Langfuse, Flower; checked and rejected: the Redmine and Gitea MCP servers (D-36).

**D-22 Team coworkers + service desks.** Team coworkers (one per team channel, team-owned, from templates) and service-desk coworkers (IT, Finance, Legal, People, Support) used by everyone; that is where the repeated questions are. Personal agents not built. One agent serving many people is safe because access is decided per request (D-04, D-17, D-18).

**D-26 Clean code.** Typed Python, small modules per layer, settings in one place, tests, no secrets in the repo; only code that's been run and believed correct. The "no frameworks" part is replaced by D-64.

**D-28 Four coworker templates.** *Superseded by D-77.* `policy-helper` (Q&A that shows conflicts), `who-owns` (ownership and routing), `it-helpdesk` (service desk in `#help-it`, audience rule, files tickets with `create_ticket` after Accept), `runbook-flagger` (weekly stale-runbook report, needs our scheduler). Together they exercise every layer.

## Knowledge layer

**D-07 Index knowledge.** BookStack and Redmine search is keyword-only, and spotting stale or conflicting sources needs every source on a topic side by side. So: Postgres + pgvector, full-text + vector search, local embeddings (fastembed: offline, no data leaves the box). Every result is re-checked live before it's returned (D-34). Over: live search only (the user pushed back on it). *Production:* hosted embeddings; a dedicated vector store if scale needs it.

**D-08 Event sources per system.** Gitea: signed org webhooks (logged, resendable). BookStack: webhooks incl. `permissions_update`, one attempt, no retry, unsigned. Redmine 7: native webhooks (created/updated/deleted, signed), no retries, no delivery log, explicit project list. Mattermost: websocket plus a catch-up poll. On change re-index, on delete remove, on permission change update principals. Over: polling only (latency, misses deletes); CDC on the databases (couples us to internal schemas). *Production:* a Mattermost server-plugin hook for channels the bot isn't in.

**D-09 Event pipeline.** Events only say *what* changed; the worker fetches current state, so processing is idempotent and order-free, and older data never overwrites newer. The receiver only verifies and enqueues, so slow processing can't fail a single-attempt webhook. Temporary errors retry with backoff and jitter. Missed deliveries are caught by the incremental crawl. (The Postgres queue became Celery, D-64.) *Production:* alerts on event lag, failures and the last successful crawl per source.

**D-11 Glean-style sync.** Events are the fast path but never trusted alone: an incremental crawl (3 h) catches misses, a full crawl (28 d) deletes what the source no longer returns, and identity (users, groups, memberships) syncs with each crawl. A connector implements `identity()`, `documents(since)` and `check(doc_id, username)`. Missed deletes can live until the full crawl (as in Glean); the live check covers what's returned. *Production:* tune cadences per source; full crawls in quiet hours.

**D-12 ACLs as group principals.** Documents carry principals (`mm:channel:<id>`, `mm:team:<id>`, `gitea:repo:<o>/<r>`, `redmine:project:<id>`, `bookstack:role:<id>`), never user lists; `knowledge.memberships` maps people to principals, matched on username / `@foo.example` email. A team change updates one row, not thousands of chunks.

**D-13 Ownership evidence.** Ownership is weighted, decaying evidence with provenance (CODEOWNERS > README > Service Catalog, plus chat and assignees), not one source of truth, because the catalog and READMEs name dissolved teams. Stored in `knowledge.ownership_evidence`; answers `who_owns` and `route_request`. Details: D-33, D-48, D-49, D-56.

**D-14 Ranking and conflicts.** Hybrid relevance, then authority, freshness and activity; chat that links a doc and says it's wrong counts against the doc. When sources disagree, show the conflict with dates and owners instead of choosing silently. Details: D-31, D-32, D-47, D-55.

**D-29 Our own database.** Our index and state are separate from the customer's databases. *Amended by D-76:* now a `foo` database in the stack's one pgvector Postgres. *Production:* our own managed database, never inside the customer's.

**D-30 What we index; ACLs mirror each source exactly.** One document per useful unit: a BookStack page, a Redmine issue with comments, a Gitea Markdown file or CODEOWNERS (no code) and a PR with comments, a Mattermost **thread** (so "dc1 is gone" stays attached to its question). No DMs, no bot posts (AI output never becomes a source). Principals mirror each source's own rules, with no `public` shortcut, because people are missing from some systems (non-engineers have no Gitea).

**D-31 RRF ranking; signals nudge, never bury.** Top 50 by full-text and top 50 by vector, both pre-filtered by scope and principals, fused with RRF (k=60); then small multipliers for source authority, freshness, chat links, stale and disputed (weights in `settings.knowledge`). Strong penalties pushed stale-but-relevant items out of the top 8, hiding the very conflicts D-14 wants shown. *Production:* learn weights from evals and citations.

**D-32 Staleness and disputes.** Stale: a "Last reviewed" marker over a year old, or a wiki page untouched for a year; repo files don't age out (they change with the code). Disputed: a chat thread links the item and uses a dispute phrase ("is gone", "out of date", ...). On the seed: the 7 dc1 runbooks, the catalog, the us-east answer and the vendor DPA register are stale. *Production:* an NLI/LLM check instead of a phrase list.

**D-33 Ownership scoring.** Evidence weights (CODEOWNERS 0.9, README 0.6, catalog 0.4, chat 0.2, assignees 0.15) halve every two years; a claim is the noisy-OR of its evidence, halved if only stale evidence supports it and again if chat disputes it. README/catalog entries are stale when the team doesn't exist or CODEOWNERS disagrees. Evidence carries its document's principals; `who_owns` drops what the requester can't read.

**D-34 Live check per result; index every non-restricted channel.** Every search hit and `get_document` is re-checked in its source before it's returned (Gitea and Redmine as the user; Mattermost by membership; BookStack by roles). Gone → deleted from the index; denied → dropped. Ownership evidence is ACL-filtered, not live-checked. The first build indexes every non-restricted channel, not only opted-in ones, because the traps live in ~100 team channels; opt-in is a one-line filter.

**D-45 Stale reports list every stale item.** *Superseded by D-83.* The flagger uses `KnowledgeIndex.stale()` (every stale item in scope, oldest first), not search: search's top-50 cut missed 2 of the 7 dc1 runbooks.

**D-46 Result diversity.** A candidate is skipped once two near-duplicates (same title words, or ≥70% word overlap in one container) are already in the list. The canonical SaaS page went from 33rd to 5th. Known miss: repeats across channels whose titles differ by a number ("conference ticket over $<amount>") still bury the expense policy.

**D-47 Wiki vs repo runbooks.** `conflicts()` compares a service's wiki runbook with its repo `docs/runbook.md` / `docs/credentials.md` on two fixed claims (restart command, credential location). On the seed, the 7 dc1 runbooks conflict with `docs/credentials.md`. Both sides pass the ACL filter, so someone without repo access never sees the repo side.

**D-48 Team channel as visible ownership evidence.** People without repo access can't see CODEOWNERS, so the existence of a `team-eng-<service>` channel is weak chat evidence (0.2) they can open. Ada now gets `team-eng-billing`, with the dissolved `team-atlas` below it as stale.

**D-49 Stale-only claims rank last.** Team claims sort by (not stale, confidence): a dissolved team is never presented first, whatever its weight.

**D-55 Conflict summaries lead with the newest chat.** A dispute summary opens with the newest disputing thread, labelled as chat ("not an approved answer"), then the disputed item and why it's stale. The model copies an order rather than choosing one (D-52's open problem). Texts are constants in `knowledge/texts.py`.

**D-56 No route when every claim is stale.** `route_request` returns `route_to: null`, "ownership unclear", the stale candidates and where to ask (`#eng-all`), so a request can't be routed to a dissolved team whatever the model does.

**D-57 Event-driven sync.** `/hooks/{source}` verifies (Gitea and Redmine HMAC, BookStack a URL token) and enqueues one Celery task per item; the Mattermost listener does the same, plus a 60 s catch-up for channels the admin isn't in (an admin's websocket only sees its own channels). The task fetches current state and upserts or deletes, then rebuilds links and ownership under one lock. Measured: Mattermost ~1–2 s, Redmine ~2–3 s, BookStack ~5 s. Webhooks are registered by `setup webhooks` (BookStack and Redmine through their web UIs: no webhook API). *Production:* registration by a scoped service account.

**D-58 Sync scope.** Left to the crawl: Gitea team changes (no webhook), new Redmine projects, memberships beyond an issue's project, book and channel renames, new channels.

**D-88 Context in every chunk; query guidance in the tool.** Each connector writes a `context` line saying where an item lives, in the words people search with ("Wiki page · Engineering Handbook › Runbooks", "Redmine Bug ticket · project Engineering", "Repo file · foo/checkout", "Pull request · foo/checkout", "Chat thread · ~help-it (Help IT)"). It heads every chunk with the title, so it is embedded and keyword-indexed; a context change re-embeds. Fast-changing or poorly embedding fields (status, dates, owner) stay columns, and access lists never enter the text. Query rewriting is done by the model that already writes the query: the `search_knowledge` description says how items are stored and asks for keywords naming the subject, kind and place, and to search again with other words on a miss. No separate rewrite LLM call (no extra latency, cost, or text an injection can steer). Production: structured `source`/`container`/`status` filters on the tool; a rewrite or HyDE step only if evals show the agent's own queries fall short. Measured (9 `knowledge.place-*` cases, queries naming the kind or place, top 3; old index rebuilt from the previous commit in a scratch database): top-3 hits 7 → 8 of 9, mean reciprocal rank 0.67 → 0.76, results of the asked kind in the top 3 14 → 18 of 27; the 24 earlier cases unchanged. Worse: one (onboarding checklist, rank 1 → 3). Still failing: "legal guidance on marketing claims" (Legal Requests tickets also say "legal"). Nine cases: a direction, not proof.

## Tools, identity, security

**D-15 Coworker governance.** A coworker = template (instructions, tools, scope, channels, optional schedule) + a named owner. Every tool call is checked against its scope and audited; writes need approval; each turn is a trace. Scheduled triggers are ours (D-40). Not built: approval to publish a coworker to other teams.

**D-16 Tools as MCP servers.** Our tools are streamable-HTTP MCP servers (the plugin has no stdio): `foo-knowledge` (search, conflicts, documents, ownership, routing) and `foo-redmine` (`create_ticket`). Templates grant specific tools, never all. *Production:* an MCP gateway with an allowlist for third-party servers; OAuth 2.1 per user.

**D-17 Tool calls run as the requesting user.** The plugin sends `X-Mattermost-UserID` per request (one session per user per server). It's unsigned, so we trust it only with a shared-secret header and no published port. Our servers then act as that user: Gitea `Sudo`, Redmine `X-Redmine-Switch-User` (admin credentials), Mattermost membership, BookStack roles. Scheduled runs use the coworker's scope only. *Production:* MCP servers as OAuth resource servers with Mattermost as IdP; per-user OAuth to the sources, no admin impersonation.

**D-18 Audience rule.** *Superseded by D-91.* A channel reply is read by the whole channel, so content must pass scope ∩ requester ∩ audience. DM: the requester. Private channel or group: every current member (the channel principal). Public channel: anyone on the team. The channel comes from `_meta` (D-27), never from a model argument (a prompt made `gpt-5.4-nano` pass another channel's name). No channel in `_meta`, or a requester mismatch → refuse.

**D-25 Code enforces, AI detects.** Anything that must always hold is code: trusted context, scope ∩ requester ∩ audience, denylist, tool allowlist, approval and write keys, rate limits, citation check, known injection and credential patterns, audit, secret-file check. AI is a second layer for what rules can't express (novel injections, sensitive data no ACL marks) and never the only guard. The table is in `DESIGN.md` §5.

**D-27 Plugin patch sends the channel in `_meta`.** About 30 lines of Go (`plugin-patch/`, build `2.9.0+foo.1`) add `com.mattermost/channel_id`, `channel_type`, `team_id`, `bot_user_id`, `requesting_user_id` to every remote tool call, set from the conversation, never from model output. Verified in DMs, channels, threads, approvals, concurrent conversations and restarts. Over: reading the plugin's conversation tables (spiked: 5× the code, a DB login, a race) or trusting the model. *Production:* upstream PR; until then rebuild in CI per release.

**D-35 Server-computed write key.** SHA-256 of (bot, requester, channel, tool, arguments), claimed in `audit.write_keys` before writing: a repeat returns the earlier result ("Already filed: #N"), a failure releases the key. Over: a model-supplied key (it can drop or reuse it).

**D-36 Own thin Redmine server; no Gitea server.** `jztan/redmine-mcp-server` works per user but takes a login (the plugin sends an id), applies none of our guard, and exposes 57 tools; `gitea-mcp` is per-user only in OAuth mode. So one tool of ours, `create_ticket`, with the same guard; Gitea is read through the index. *Revisit:* when a template needs many tools, wrap a reused server in a proxy that runs our guard. *Amended by D-80:* Gitea now has a thin write server of ours too.

**D-37 Refuse calls from a denylisted channel.** Agent channel lists can be changed by agent owners; this check can't. Results from denylisted containers are dropped too.

**D-38 MCP servers on host loopback.** *Superseded by D-68.*

**D-39 Audit row per tool call.** `audit.tool_calls`: tool, requester, channel, coworker, arguments, outcome (ok/refused/error), detail, doc ids. Calls with no trusted context go to the log only. *Production:* alert on those; retention per the data retention policy.

**D-59 Rate limits.** Per requester (20/min, 500/day) and per coworker (60/min, 5000/day), counted in `security.call_counts`; over the limit the guard refuses (audited). *Production:* per-team limits and token budgets; expire old rows.

**D-91 The requester decides what a channel sees (user, 2026-12-01).** Replaces the audience rule (D-18). Tool results are what the person asking may read (the index and the live checks apply their rights) inside the coworker's scope, minus the denylist and the screen. In a channel the Agents plugin already holds every tool result for the requester's **Share / Keep private** before the bot replies; Keep private regenerates the reply without that content. Why: with the audience rule, repo work almost never worked in channels (even `#team-eng-checkout` has members without Gitea access), so a hand-off to `@devops` stopped at "ask me in a DM". Gave up: an automatic guarantee; a careless Share can put content in front of people who couldn't read it. Kept: the denylist, scope, screening (injection and sensitive data still withheld) and the citation check.

**D-60 Post-hoc citation check.** The guard records every link it returns (`security.returned_links`). A listener in the app watches each coworker bot's websocket and flags, in the thread, any link in a reply that wasn't returned in that conversation (bot, requester, channel) within 60 minutes or written by people in the thread. The reply is visible before the flag: blocking needs a plugin pre-post hook (production). Coverage amended by D-66, D-67, D-72.

**D-61 Prompt-injection screening.** Every result is screened before the model sees it: code patterns (ignore-instructions, role/tool markup, hidden characters) flag at once; a keyword pre-filter sends ~10% of documents to a `gpt-5.4-nano` classifier, cached by text hash and prompt version. A flagged item is **withheld whole**, its citation kept. Writes still need approval whatever the screen says. If the classifier is down, the call errors (no unscreened path). *Production:* an outage path; a red-team set to measure recall.

**D-62 Sensitive-data hold-back.** Credential regexes in code plus the same classifier call (`salary`, `health`, `personal`, `credentials`). Held back like the audience rule: citation stays, text replaced by a note, so the person opens the source with their own access.

**D-66 Bots join their allowed channels.** The citation listener only sees channels a bot is in, so `provision` adds each bot to the channels its template allows by name. Not done for coworkers usable everywhere (`policy-helper`, `who-owns`): joining ~300 channels isn't worth it for mostly-DM replies.

**D-67 Links in instructions count as given.** The listener reads each agent's instructions at start and allows their links (the it-helpdesk ticket form was being flagged).

**D-87 Render links in replies.** The Agents plugin's "Render AI-generated links" (`allowUnsafeLinks`) is off by default, and then the webapp shows every link in a bot reply as plain text: our cited answers had no clickable sources (user feedback). `setup coworkers` turns it on. The risk it guards against is exfiltration: injected text makes the model build a link that carries data to an attacker's host. Our mitigations: screening (D-61) and the citation check (D-60), which flags in the thread any link the tools didn't return. Production: patch the webapp to render only links to the company's own hosts (with the pre-post hook, T-60), so an unknown link is never clickable.

**D-72 Links in a thread's scheduled report count as given.** *Superseded by D-83.* A reply may repeat links from people's posts and from the scheduler's report in its thread, but not from earlier LLM replies (a made-up link can't vouch for itself).

**D-79 One write contract.** Every write tool, in every system, follows the same steps: (1) Accept card with the exact change in its arguments (ticket fields, wiki find → replace, PR files); (2) runs with the requester's rights, so a coworker can never do what the person couldn't; (3) the reply links the result as `[title](url)`; (4) undo stays in the source system (draft PRs a person merges, ticket journals, wiki revisions). Server-computed write key (D-35) on all of them.

**D-80 Gitea tools as the requester.** Our thin `foo-gitea` server (`/gitea/mcp`): `get_file`, `list_pull_requests`, `get_pull_request` (read, live, audience rule from the repo's ACL principals) and `open_pull_request` (one ChangeFiles call on a new `coworker/<bot>/<key>` branch, PR against the default branch, title `WIP:` = Gitea's draft) and `comment_on_pull_request` (`ask`). Admin Basic auth + `Sudo: <login>`, so Gitea's own permissions decide; no Gitea account → refused. Over the official `gitea-mcp`: per-user only via OAuth, none of our guard (same reasoning as D-36).

**D-81 Redmine `update_ticket`.** Notes, status (by name) and assignee (by login) on an issue, as the requester via `X-Redmine-Switch-User`; the issue is fetched as them first (proves they can see it, gives the project for scope and denylist). Redmine's roles decide; a 403/422 is returned as a refusal.

**D-82 BookStack page edits.** BookStack has no act-as-user header, so `foo-bookstack` (`/bookstack/mcp`) checks the requester's `update`/`create` right itself, with the same role rules the connector mirrors for view (nearest entity permission, then fallback, then `page-<action>-all`), and writes with the admin token. `update_page` is a find → replace that must match exactly once (the Accept card shows the change; it can't rewrite a page); `create_page` makes a page in a book or chapter. Gave up: the revision author is Admin (the requester is in our audit row and the reply), and our code, not BookStack, decides. *Production:* per-user tokens or OAuth.

## Coworkers and operations

**D-40 Scheduler writes reports itself.** *Superseded by D-83.* The plugin has no cron, and `activate_ai` can't make an agent trigger itself. So our scheduler queries the index as the coworker (scope + target channel's audience) and posts as its bot; a run key per period prevents double posts. Follow-ups in the thread go through the plugin. Gave up: no LLM prose in the report.

**D-42 Templates as YAML in git.** `templates/<name>.yaml` (instructions prompt, model, tools, channels, owner, scope, schedule). `provision` creates or updates agents through the plugin API (idempotent, fails if a channel name matches nothing) and records scope and owner in `coworkers.coworkers`, the registry the guard reads. Over: the plugin's export/import (drops model, access rules, our scope). Console edits are overwritten.

**D-43 Bot token per scheduled post.** *Superseded by D-83.* Admin mints a token for the bot, posts, revokes it in `finally`. No bot secret stored. *Production:* a scoped service identity or a server plugin.

**D-63 One FastAPI app.** Seven hand-started processes became one app: both MCP servers mounted, webhook and `/coworker` routes, the two websocket listeners in its lifespan. Background work moved to Celery (D-64).

**D-64 Framework stack.** The user's call: async throughout; SQLAlchemy 2 ORM (models are the schema, no migrations); `Depends` for routes and tools; fastmcp; Celery on Redis with beat for sync tasks, the Mattermost catch-up, the scheduler and crawls. The Postgres event queue is dropped: retries and failures live in Celery.

**D-68 Compose services; two URLs per system.** One image runs `setup` (prompts, db, coworkers) → `app` and `worker` → `register` (MCP servers, webhooks; after `app`, because Redmine resolves a hook's host when it's saved). No published port: everything reaches the app as `http://app:8790`. Each system has `*_url` (links people open, stored and cited) and `*_api_url` (where code calls). Supersedes D-38.

**D-69 Flower for Celery.** From our image, on 127.0.0.1:5555 with basic auth; shows failed and retried tasks. History is in memory only. *Production:* a result backend and alerts.

**D-70 Every secret in one `.env`.** The user's call. Gave up least privilege between containers. *Production:* a secrets manager, each service gets only its own.

**D-71 `/coworker` slash command.** A team creates a coworker from a base template in a Mattermost dialog: name, where it can be used, and pickers (books, projects, channels) filled with only what the requester can read, minus the denylist, re-checked on submit. Runs the same `provision`; form-made coworkers live in `coworkers.form_templates`. The dialog `state` is HMAC-signed (submissions carry no command token). Create only, no approval step yet. *Production:* approval, edit and delete, per-team templates.

**D-77 Front door + team coworkers.** One `@assistant` everywhere (except denylisted channels) answers, files and updates tickets and edits pages; teams run their own coworkers where they work. Each template has a `routing` line; `find_coworker` returns those usable in the channel, and the assistant **suggests** one ("@devops can open that PR here"). Over a hidden hand-off (the plugin can't pass a thread between bots): one extra message, but people always know which bot acts. Modelled on Glean's Assistant routing to agents. Requirements come from TASK.md, not from the seed data: the seeded content (draft policy, stale runbooks, ownership arguments) is demo and eval material.

**D-78 Capabilities in `/coworker`.** The form gains "What can it do?": one checkbox per capability (tickets, wiki edits, PRs), each with a picker filtered to what the creator can see; writes are off unless the base template's `capabilities` pre-tick them; a form coworker's tools are the ticked capabilities limited to its base template's tools. No YAML is written: the coworker is a `coworkers.form_templates` row. New base templates are YAML in git, added by a reviewed PR.

**D-83 No scheduled coworkers.** The user's call: nothing acts on its own; stale content is something people ask `@assistant` about (search results carry the staleness flag). The scheduler, its Celery task, `schedule:` and `CallContext.scheduled` are gone. *Production:* Glean-style independent agents (their own scoped identity, an allowlist of background writes, an inbox for blocked runs).

**D-84 Owner pause.** `/coworker pause|resume <name>` (owner or admin) sets `paused` on the registry row; the guard refuses every call from a paused coworker. Glean's emergency stop. *Amended by D-93:* it also says it is paused.

**D-85 Starter agents.** Files: `assistant`, `devops`, `it-helpdesk`, `incident-coordinator`, `support-escalation`, `pr-helper`; plus `service-desk` and `team-assistant` with `base_only: true` (not provisioned, only offered in `/coworker`). Department desks are made with the form, not shipped.

**D-86 Model in settings, override per template.** `settings.coworkers.service` and `.model` (`gpt-5.6-terra` since 2026-12-01, the user's choice: close to gpt-5.5 on tool use at $2/$12 per 1M tokens against $5/$30; was `gpt-5.4-mini`) are every coworker's LLM; a template names its own `model` only when it has a reason (none does now; `@devops` had `gpt-5.4-mini` while the default was nano, for writing whole files into pull requests). One place to switch models (also per environment), and cost against quality is a per-coworker choice. Form coworkers take their template's model.

**D-93 A paused coworker says it is paused (user, 2026-12-01).** Pausing (D-84) only refused tool calls, so a paused bot still answered from the model's general knowledge and said nothing about the pause until it tried a tool. Now `pause` and `resume` re-provision the agent: paused, it gets `disableTools: true` (not even the plugin's own tools) and instructions that are only the Langfuse prompt `coworkers/paused` ("@devops is paused by its owner @marco.jansen, so it can't help right now. Ask @marco.jansen or another coworker in the meantime."); resume restores the template. `provision` reads the pause from the registry, so `setup coworkers` keeps it. The guard still refuses every call and `find_coworker` still skips it. Over a plugin patch with a `paused` flag and a fixed reply (no LLM call, deterministic, but more Go, an API field and tests to carry): this needs no plugin change. Gave up: one small LLM call per message to a paused bot, and the wording comes from the model (with no tools it can't reach any data).

**D-94 Follow-ups without an @mention (user, 2026-12-01).** In a channel thread, a reply that mentions no agent used to get the plugin's ephemeral "To respond to an agent you must @mention them". Our patch (`conversations/thread_follow_up.go`, plugin `2.9.0+foo.4`) now continues with the agent when the post just before the reply is that agent's answer **to the same person** (its `llm_requester_user_id`) and the person still passes the agent's user and channel lists; it runs `handleMentions` on a copy of the post with the mention added (the plugin's own loop-in trick, as auto-reply and HandOff use). Anyone else, or a reply after someone else's post, still needs the @mention and still gets the reminder. After a hand-off, the follow-up goes to the coworker that posted last, normally the team coworker (lifts D-90's "@mention it to continue"). Over "anyone replying after the bot" (the user's call): a "thanks" from a colleague doesn't wake the bot. Over the plugin's channel auto-reply: that needs an Enterprise Advanced licence and answers every post in the channel. Test: `TestFollowUpAgentID` (table-driven).

**D-95 `/coworker` from Blank or a template, with your own instructions (user, 2026-12-01).** "Start from" lists **Blank: write your own instructions** first, then the file templates. A new **Instructions** box (up to 3000 characters) is required for Blank and optional for a template. The owner's text is added *after* the base's instructions under the Langfuse prompt `coworkers/team-instructions` ("follow them unless they conflict with the rules above"), so the shared sources-and-writes rules (D-79) stay first and win. Blank is a `base_only` template (`templates/blank.yaml`, prompt `coworkers/blank`): every read tool and every write tool, so every capability can be ticked (all off until ticked, D-78). A Blank coworker's `routing` line (what `find_coworker` shows the front door) is the first sentence of the owner's instructions; a template keeps its own. Stored in `coworkers.form_templates.instructions`. Over listing other teams' form-made coworkers as starting points: not now (copying another team's coworker would copy its instructions but not its picks). Gave up: instructions nobody reviews; the guard, scope, Accept and the rules still bind them. *Production:* review or admin approval for owner-written instructions, edit and delete.

**D-90 Hand-off from the front door (user, 2026-12-01).** `@assistant` no longer only names the right coworker: a built-in `HandOff(coworker, request)` tool in our plugin patch (`conversations/hand_off.go`), offered only to the plugin's default bot, runs the target's turn in the same thread. The turn runs on an in-memory copy of the requester's own post (the plugin's "loop in" trick), so the requester stays the author and the requester of every tool call: Accept/Share, per-user permissions and our guard (requester + the target's scope) are unchanged, and nothing is posted as them. It hands off only where the target is allowed: the requester must pass the target's user list and the target its channel list (`CheckUsageRestrictions`); in a DM or group message, or anywhere else, `@assistant` says why and where to ask. Straight away, no confirmation (the hand-off writes nothing). Follow-ups: the requester's next reply goes to the coworker that answered last (D-94); anyone else @mentions it. The target's turn is its own trace. Every allow-listed coworker also serves our `#coworker-demo` (`provision`), so the agent evals and the demo reach them there; `#coworker-demo-closed` is served only by the front door (the refusal case). Known limit: a `HandOff` call in the follow-up after an Accept is not offered (that context is rebuilt without it).

## Observability and evals

**D-23 Langfuse, self-hosted.** Traces contain company data, so they stay local. *Production:* a company-approved hosted option or redaction.

**D-24 Evals for every layer.** Built from the seeded traps: retrieval, ownership, conflicts, staleness, permissions (lee vs ada), restricted content, bait questions, live agent answers. Deterministic checks first, an LLM judge where needed.

**D-41 Plugin spans through an OTel collector.** The plugin exports OTLP/gRPC with no auth; Langfuse needs OTLP/HTTP with Basic auth, so a collector translates and renames attributes. Plugin spans carry no prompt or reply text. *Amended by D-73; D-92 adds the text.*

**D-44 Deterministic eval checks.** Substring and URL checks per case, scored in Langfuse. *Amended by D-74.*

**D-50 Flagger scope includes chat.** *Superseded by D-83.* The "dc1 is gone" threads are the conflict evidence; the audience rule still applies.

**D-51 Evals name what they expect.** Conflict cases list the expected URLs (in one conflict) and forbidden URLs (ACL leaks); ownership cases name the requester and the stale owner.

**D-52 Instructions: newest source first.** `policy-helper` answers conflicts in a fixed order; `who-owns` says "ownership unclear" rather than naming a stale team. On `gpt-5.4-nano` the order still isn't reliable (hence D-55); a bigger model didn't fix it.

**D-53 LLM judge on live agent cases.** Each agent case has a rubric (expected link and facts, no restricted content, no approving bait). Vague rubrics let weak answers pass. Not calibrated against human labels. *Amended by D-74.*

**D-65 Scripted demo steps that change real data and undo it.** Live sync (edit the Parental Leave page 20 → 22 weeks, ask again, restore), injection (post an instruction, check it comes back withheld, delete it), citation flag (a spelled-out fake link gets flagged). The page's revision history grows by two per run.

**D-73 One trace per turn.** The patch also sends the plugin's `traceparent` in `_meta`; fastmcp continues it, so a question is one Langfuse trace: LLM calls (title included), each tool call, retrieval, audience filter, screening, classifier cost. Only the agent's path is traced (the user's rule), never sync or crawls. Credentials masked. FastAPI's own spans are off (they broke the link). Keeping tool spans out of the trace list relies on an SDK internal (`langfuse_trace_id` baggage).

**D-74 Evals as Langfuse experiments.** Cases live in Langfuse datasets (`knowledge` 17, `ownership` 8, `agent` 10); each run is an experiment per dataset; our check is the `pass` score; the rubric judge is a Langfuse LLM-as-judge evaluator. Results: 25/25 offline, 34/35 live (the residency answer still opens with the stale page). Gave up: cases aren't in git.

**D-92 Plugin spans carry input and output (user, 2026-12-01).** Upstream never puts content on its spans, so a turn's trace showed input and output only on our Python spans: no question, no reply, no prompt, no tool arguments. Our patch now sets `agents.io.input` / `agents.io.output` (JSON) on `agent run` (the user's message, so the trace list shows it), `llm chat completion` (the full message list in OpenAI chat shape, and the reply or tool calls; title and follow-up calls included), the inner `resolve tool` (arguments, result or error; every tool, HandOff included) and `stream to post` (the reply as posted). The collector copies them to `langfuse.observation.input/output`; the patch stays vendor-neutral. Not on `agent run`'s output: the reply streams after that span ends (upstream), so it is on `stream to post`. Langfuse v4 events-only has no trace record, so `langfuse.trace.*` attributes do nothing; the trace list shows the root observation. The credential mask (D-73) covers only our spans: plugin content reaches Langfuse unmasked (user: no PII concern while Langfuse is local). Production: content capture opt-in upstream, and a collector `redaction` processor. Same change trimmed the patch: remote servers always get all five `_meta` keys (`team_id` "" in DMs) and `withTraceContext` lost its telemetry-off branch.

**D-89 Jev as the rubric judge (user, 2026-12-01).** The `judge` evaluator was gpt-5.4-mini grading gpt-5.4-mini coworkers: self-preference bias. It is now a Langfuse decision-model evaluator on TypeSafe's Jev (`jev-latest`, a different vendor): one Choice question "does `answer` meet every point of `rubric`?" with `pass`/`fail`, score `judge` (categorical; probabilities and confidence in score metadata). Same rule and mapping. Jev answers typed questions with calibrated probabilities instead of text: cheaper and faster, reportedly on par with an LLM judge on closed rubrics like ours, but no written reason. First run: 9/10 pass; it agrees with our check on the known residency failure and passes `who-owns-billing-ada`, which the substring check failed. Production: escalate low-confidence verdicts to an LLM judge from another family than the coworkers.

**D-75 LLM prompts in Langfuse.** Coworker instructions, MCP instructions and tool descriptions, and the classifier prompt are Langfuse prompts read by label `production`, seeded once from `llm_prompts/` (never overwritten). No fallback: Langfuse must be up. Tool-result texts stay in code. Gave up: prompt changes aren't in git review.

**D-76 Cleanup.** The user's calls: one pgvector Postgres for Mattermost, Gitea, Redmine and `foo`; setting values as defaults in `settings.py` (`settings.yaml` gone); tool-result texts as Python constants (`prompts/` gone); `scripts/` → `python -m foo_coworkers.setup <step>`; each `.env` value once; concurrent crawls and live checks; tests 195 s → 110 s. Re-seeded from `seed/`.
