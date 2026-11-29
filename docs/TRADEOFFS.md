# Trade-offs

Every choice below gave something up. Format: **Chose / over**, what we **gained**, what we **gave up**, and **revisit when** (what would change in production or at a different scale). Decision IDs point into `docs/DECISIONS.md`. Keep this current as decisions change; it becomes the trade-offs section of `DESIGN.md`.

Status tags: ✅ agreed · 🟡 proposed · ⏳ depends on a pending check.

---

## 1. Build our own vs reuse what exists (plugins, existing servers, products)

### T-01 Build the chat and agent layer on the Mattermost Agents plugin 🟡 (D-19, D-21)
- **Chose / over:** configure the installed Agents plugin (Go) **over** writing our own Python bot service.
- **Gained:** self-service agent creation, per-agent instructions and access lists, Accept/Reject approval UI, per-user OAuth to MCP servers, LLM traces, agent export/import. That's most of layers 1–2 for free.
- **Gave up:**
  - Control of the agent loop and prompts.
  - Approval is set **per tool across the whole server**, not per coworker.
  - Tool calls on channel @mentions are off by default.
  - No scheduled triggers.
  - Coupled to plugin versions (2.x needed a Mattermost 12 upgrade).
  - Any fix inside the plugin means a Go patch we carry (T-26).
- **Check result:** per-user identity reaches our MCP servers (unsigned `X-Mattermost-UserID` header). Channel context does not, so a small plugin patch adds it to `_meta` (T-26).
- **Revisit when:** at bigger scale, a thin custom plugin could fill the remaining gaps (scheduled triggers, per-coworker approval).

### T-02 Build the knowledge layer ourselves, using Glean's patterns ✅ (D-07, D-10)
- **Chose / over:** our own connectors, index, ACLs and graph, using Glean's patterns, **over** relying on the Agents plugin's built-in semantic search (Mattermost posts only, experimental) plus live tool calls.
- **Gained:** knowledge from all four systems in one permission-aware index, an ownership graph and conflict display; the permission and freshness logic stays in our hands.
- **Gave up:** the most engineering effort in the project: connectors, sync, ACL mirroring and ranking are ours to build and maintain, and ranking starts basic.
- **Revisit when:** new sources are added (each needs a connector), or scale outgrows Postgres + pgvector (T-09, T-19).

### T-03 Reuse existing MCP servers where possible 🟡 (D-16, D-21)
- **Chose / over:** the plugin's built-in Mattermost server, `jztan/redmine-mcp-server`, and `gitea-mcp` (if it supports per-user tokens) **over** writing all servers ourselves.
- **Gained:** much less code; well-tested tool surfaces (118 Mattermost tools, 53 Redmine tools).
- **Gave up:**
  - Uniform enforcement. A reused server applies **only the source tool's own permissions**. Any rule beyond those, such as our admin denylist (D-05, from a *draft* wiki policy and partly our own extension), isn't enforced there. Example: if admins put the Redmine `security` project on the denylist, a reused Redmine server running as a security-team member would still return it.
  - So reused servers need a wrapper or allowlist in front, or a scoped service setup.
  - Less control over tool names and descriptions, which affects how well the model picks tools.
- **Revisit when:** if wrapping gets as big as writing a thin server, write our own. In production, put everything behind an **MCP gateway** that enforces the denylist centrally (Glean's approach).

### T-04 Upgrade the stack we were given ✅ (D-20)
- **Chose / over:** Mattermost 11.5 → 12.1, Redmine 6.0 → 7.0, Gitea 1.24 → 1.27 **over** building on the pinned versions.
- **Gained:** supported, patched versions (Gitea alone fixed 45 CVEs, including private-repo disclosure); Agents 2.x; Redmine built-in webhooks (no Ruby plugin); Redmine OAuth2 provider.
- **Gave up:** we changed the "customer's" environment, and we wiped and re-seeded with no rollback path (a deliberate "keep it simple" call).
- **Revisit when:** in a real company this is a change-managed upgrade with backups, a staging run and a rollback plan, not `down -v`.

---

## 2. Knowledge layer

### T-05 Index the content instead of searching live ✅ (D-07)
- **Chose / over:** an index (Postgres + pgvector, keyword + vector) **over** calling each tool's search API at question time.
- **Gained:** better recall (BookStack and Redmine search is keyword-only); every source on a topic side by side, which conflict and staleness detection needs; ranking under our control.
- **Gave up:** freshness and permissions can drift between syncs; we store a copy of everyone's data (retention, T-21); more moving parts.
- **Mitigation:** **live access check before citing** (a 404 or 403 drops the item), so the index finds candidates and the live check decides what's shown.

### T-06 Glean-style sync: events + incremental + full + identity crawls ✅ (D-11)
- **Chose / over:** webhooks as the fast path, plus 3h/6h incremental crawls, a 28-day full crawl and an hourly identity crawl, **over** webhooks only, polling only, or change data capture on the database.
- **Gained:** correctness despite unreliable webhooks. BookStack and Redmine try **once, never retry**, and Mattermost only sends events for channels the bot is in.
- **Gave up:**
  - A missed delete can stay in the index until the next full crawl, up to 28 days (Glean accepts the same).
  - Crawls cost API calls.
  - Change data capture would catch everything, but couples us to internal database schemas and needs DB credentials.
- **Revisit when:** if deletes must disappear fast (legal holds, retention), shorten the full crawl for that source or add delete-specific hooks.

### T-07 Treat events as notifications and fetch the latest state ✅ (D-09)
- **Chose / over:** store only "item X changed" and fetch the current state **over** indexing the webhook payload.
- **Gained:** idempotent, order doesn't matter, duplicates are harmless, and a forged or old payload can't poison the index.
- **Gave up:** one extra API call per event, and more pressure on source rate limits during bursts (merging events per item helps).

### T-08 Store access rules as groups plus a memberships table ✅ (D-12)
- **Chose / over:** principals like "channel X / Gitea team Y / Redmine project Z" on each chunk **over** expanded user lists.
- **Gained:** someone joining or leaving a team updates one row, not thousands of chunks.
- **Gave up:**
  - Group expansion happens at query time.
  - Everything depends on **identity mapping** (matching one person across four systems). Here that's by username and email, which is weak: renames and duplicates (`ada.berg` vs `ada.berg2`) break it.
- **Revisit when:** in production, match identities through SSO/SCIM, not usernames.

### T-09 Local embeddings, pgvector in our own container 🟡 (D-07, D-29)
- **Chose / over:** fastembed (local) and pgvector **over** a hosted embedding API and a dedicated vector database.
- **Gained:** free, offline, no data leaves the box (it matters that the AI policy says not to paste data into public AI tools). Our data sits in its own pgvector container, so the customer's Postgres stays untouched (D-29).
- **Gave up:** embedding quality, scale headroom, and one more container to run.
- **Revisit when:** past a few million chunks, or if retrieval quality evals show a gap. Note that the Agents plugin's own post search sends every post to an embedding provider, which is a privacy trade-off we avoid.

### T-10 Ownership as an evidence-weighted graph ✅ (D-13)
- **Chose / over:** "owns" edges with a confidence and a source (CODEOWNERS > README > Service Catalog, decaying with age) **over** trusting one source of truth.
- **Gained:** correct answers despite the stale catalog and READMEs naming dissolved teams (`team-atlas`, `team-platform-legacy`); provenance we can show.
- **Gave up:** answers become probabilistic ("most likely team-eng-recommendations, per CODEOWNERS, updated Mar 2026"), and the confidence weights are hand-tuned.
- **Revisit when:** with real usage data, learn the weights; let owners confirm and correct ownership (a feedback loop).

### T-11 Show conflicts instead of picking a winner 🟡 (D-14)
- **Chose / over:** "the wiki runbook (2024) says SSH to dc1; the repo runbook (2026) says kubectl; dc1 is decommissioned" **over** quietly returning the top result.
- **Gained:** honest answers, and it surfaces stale docs (which the seed data is full of).
- **Gave up:** longer and noisier answers; users sometimes just want one answer.
- **Revisit when:** if conflict detection is reliable, collapse to "use X (Y is stale)", and auto-file a "stale doc" ticket to the owner.

---

### T-30 Mirror every source's ACLs exactly, no `public` shortcut 🟡 (D-30)
- **Chose / over:** per-source principals with full membership lists (~84k membership rows) **over** marking "everyone can read" content `public`.
- **Gained:** correct for people missing from a system (non-engineers have no Gitea; labs users differ), one uniform rule, cheap membership updates.
- **Gave up:** a bigger memberships table and a slower identity crawl (~50s, mostly BookStack and Gitea paging).
- **Revisit when:** SSO/SCIM groups exist (T-08); then principals become IdP groups.

### T-31 Signals nudge ranking by ~10% at most 🟡 (D-31)
- **Chose / over:** RRF relevance first, small multiplicative signals **over** strong freshness/staleness penalties.
- **Gained:** stale-but-relevant items stay in the top results with their flags, so conflicts get shown (D-14).
- **Gave up:** fresh, loosely related items don't jump ahead; weights are hand-set, not learned.
- **Revisit when:** evals (D-24) or citation feedback give data to tune them.

### T-32 Phrase-list dispute detection 🟡 (D-32)
- **Chose / over:** "a chat thread links the doc and says it's wrong" with a phrase list **over** an LLM judging every thread.
- **Gained:** deterministic, explainable, free, testable; catches all seeded disputes.
- **Gave up:** recall on new phrasings, and a thread disputing one of two linked docs flags both.
- **Revisit when:** real chat arrives; replace with an NLI/LLM classifier behind an eval set.

### T-33 Live check on every citation, not on ownership evidence 🟡 (D-34)
- **Chose / over:** re-asking the source for each returned hit **over** trusting the mirrored ACLs alone.
- **Gained:** permission changes and deletes since the last crawl never leak; deleted items leave the index.
- **Gave up:** 1–4 HTTP calls per hit (fine at k=8 locally); ownership evidence relies on the hourly identity crawl.
- **Revisit when:** latency matters (cache checks for a minute) or sources rate-limit us.

### T-34 Index every non-restricted channel in the first build 🟡 (D-34, T-16)
- **Chose / over:** all public and private channels minus the denylist **over** opt-in channels only.
- **Gained:** the planted traps (dc1, us-east, "who owns") are all findable; no opt-in workflow needed yet.
- **Gave up:** T-16's "nobody agreed to AI reading this channel" guarantee.
- **Revisit when:** the user decides T-16; opt-in is a one-line filter.

---

## 3. Permissions and safety

### T-12 Act as the user with admin impersonation (for now) 🟡 (D-17)
- **Chose / over:** Gitea `Sudo` and Redmine `X-Redmine-Switch-User` with admin credentials **over** per-user OAuth tokens to every system.
- **Gained:** true per-user permissions today, verified working, with no OAuth setup in four systems.
- **Gave up:** **the admin key becomes the most valuable secret in the system.** If it leaks, someone can act as anyone.
- **Revisit when:** in production, use per-user OAuth (Redmine 6.1+ has a provider, Gitea and Mattermost already have one), short-lived tokens, and no admin keys in the agent path.

### T-13 Audience rule: a reply can't reveal more than the channel can see 🟡 (D-18)
- **Chose / over:** limiting channel answers to what everyone in that channel can see **over** answering with whatever the asker can see (Glean's model, where answers are private).
- **Gained:** no leaks through channel replies. This goes beyond Glean, because our coworkers speak in shared channels.
- **Gave up:** channel answers can be less complete, and moving the rest to a DM adds friction.
- **Revisit when:** if users mostly get the "answered privately" message, the coworker is in the wrong channel, or the docs need wider sharing.

### T-24 *(dropped: the Share / Keep private second layer was removed; D-27's code check is the guard)*

### T-26 Carry a small Agents plugin patch for the channel context 🟡 (D-27)
- **Chose / over:** a small patch to the Agents plugin that sends channel, team, bot and requester in tool-call `_meta` **over** looking the conversation up in the plugin's database tables (spiked, then removed), or trusting the model's channel argument.
- **Gained:**
  - The audience rule and the coworker's scope are **enforced in code** (D-25), exactly and with no race (two conversations at once both resolve).
  - About 30 lines of Go instead of about 150 lines of SQL and Python plus a DB login.
  - The same change is the upstream PR.
- **Gave up:**
  - We own a fork of a Go plugin: rebuild it per release (`plugin-patch/build.sh`), and briefly enable plugin uploads through local mode to install it.
  - **A Mattermost upgrade that ships a newer Agents replaces it**, and our servers then refuse tool calls until the patch is rebuilt.
- **Revisit when:** upstream merges the change (drop the fork; our server code stays the same).

### T-25 Trust the plugin's user header, guarded by a shared secret 🟡 (D-17)
- **Chose / over:** `X-Mattermost-UserID` + a shared-secret static header + a network-isolated MCP server **over** per-user OAuth with Mattermost as the IdP right now.
- **Gained:** zero OAuth setup; works today (verified).
- **Gave up:** the header is unsigned. Anyone with the secret and network access can claim to be any user, so the secret is effectively an admin key.
- **Revisit when:** production. Our servers become OAuth resource servers with Mattermost as the IdP (the plugin already runs the per-user flow), so identity is a signed token.

### T-14 An admin-owned denylist for restricted resources 🟡 (D-05)
- **Context:** not in TASK.md. It comes from the seeded wiki page *"Acceptable Use of AI Tools (DRAFT)"*, which is **not approved and has no owner**, and names restricted **channels** (payroll, HR, security, exec). Extending it to the Redmine security and people projects and the People Ops – Confidential book is **our recommendation**, not the draft's.
- **Chose / over:** a configurable denylist that sits on top of source permissions (the draft's channels on by default, our extras recommended) **over** relying only on each tool's own permissions, or hard-coding the draft.
- **Gained:** respects the direction the company is heading, keeps the most sensitive data out of the riskiest path, and gives the eventual policy owner one place to change it.
- **Gave up:** legitimate uses (e.g. the security team can't use a coworker on its own channel while it's on the list); one more thing every MCP server has to enforce.
- **Revisit when:** someone owns and finalises the policy. Possibly allow a dedicated, audited coworker inside those teams.

### T-15 Writes need approval by default 🟡 (D-06)
- **Chose / over:** Approve/Reject for every write **over** autonomous actions.
- **Gained:** matches the *draft* wiki policy ("an owner and an approval path"; not in TASK.md, but it's basic safety for agents that take actions anyway); prompt injection can't trigger a write by itself.
- **Gave up:** friction. Proactive workflows (e.g. auto-filing "stale runbook" tickets) need a human click. The plugin can't express "autonomous for this coworker only".
- **Revisit when:** a tool has a clean track record and the action can be undone; allow auto-run for low-risk writes.

### T-16 Only index channels a team has opted into 🟡 (D-08)
- **Chose / over:** indexing only channels where a coworker was added **over** indexing all public channels.
- **Gained:** no surprises ("nobody agreed to AI reading this channel"), fits the policy, and the bot only needs to be in the channels it serves.
- **Gave up:** coverage. Useful answers sitting in non-opted-in public channels are invisible.
- **Revisit when:** if Legal and the org agree, index all public channels using a Mattermost server-plugin hook.

---

## 4. Product shape

### T-17 Team-owned coworkers plus service desks 🟡 (D-22)
- **Chose / over:** one coworker per team (in its `team-*` channel) plus company-wide service-desk coworkers (IT, Finance, Legal, People, Support) **over** one agent per person, or one agent for everyone.
- **Gained:** shared team context, clear ownership (the "who owns AI tooling?" question the exec channels keep asking), and service desks that take on the repeated questions. Safe because access is enforced per request, not per agent.
- **Gave up:** up to ~300 configurations to manage, and team coworkers aren't private assistants.
- **Revisit when:** demand for personal assistants is high. The plugin already allows personal agents; we'd limit them to read-only tools.

### T-18 Templates instead of blank setups 🟡 (D-15)
- **Chose / over:** importable templates (policy Q&A, triage, PR nudger, runbook checker) **over** free-form setup.
- **Gained:** a team is set up in minutes, with safe defaults (scoped tools, approvals on).
- **Gave up:** flexibility. The plugin's export also drops access rules and model, so our setup has to re-apply them.

---

## 5. Operations

### T-19 Postgres for everything (events queue, index, graph) 🟡 (D-09) — the queue part is superseded by Celery on Redis (T-64)
- **Chose / over:** Postgres tables and `SKIP LOCKED` workers **over** a separate queue (Kafka, SQS) and a separate graph database.
- **Gained:** one system to run, transactional consistency, and simple local setup.
- **Gave up:** throughput headroom and some query flexibility.
- **Revisit when:** event volume or graph queries outgrow it.

### T-20 Accept Redmine's fire-and-forget webhooks 🟡 (D-08)
- **Chose / over:** Redmine 7's built-in webhooks (in-process job runner, no retries) **over** our own plugin with an outbox.
- **Gained:** no Ruby code.
- **Gave up:** deliveries are lost if Redmine restarts or we're down. The incremental crawl catches up within 6 hours.
- **Revisit when:** in production, give Redmine a real background job queue (e.g. Solid Queue) and shorten the Redmine incremental crawl.

### T-21 Retention of copied data 🟡
- **Chose / over:** the index **inherits each source's retention** (deletes propagate through events and full crawls) **over** keeping our own copies indefinitely.
- **Gained:** follows the Data Retention Policy ("automated systems are subject to the same retention as the data they process").
- **Gave up:** missed deletes can sit for up to 28 days (T-06).
- **Revisit when:** Legal answers its open question about bots that summarise chat. Summaries and traces may need their own retention rules.

---

## 6. Quality, observability, security

### T-22 Self-hosted Langfuse vs Langfuse Cloud ✅ (D-23)
- **Chose / over:** self-hosted for the demo **over** the cloud service.
- **Gained:** traces (full of company data) never leave the machine.
- **Gave up:** heavy local setup (Postgres, ClickHouse, Redis, S3-compatible storage).
- **Revisit when:** in production, use a company-approved hosted option with data processing agreements in place, or redact traces before sending.

### T-23 Code for guarantees, AI for detection 🟡 (D-25)
- **Chose / over:** every hard security property in code, with AI checks layered on top **over** relying on the model (system prompts, AI judges) to keep data safe.
- **Gained:** guarantees that can be tested and explained; the model can be fooled without causing a breach.
- **Gave up:** AI layers add latency and cost and produce false positives; some risks (subtle leaks, novel injections) are only partly covered.

### T-35 Server-computed write keys 🟡 (D-35)
- **Chose / over:** a hash of (coworker, requester, channel, tool, arguments) **over** a model-supplied key or the plugin's tool-call id.
- **Gained:** retries and repeated calls can't file a second ticket, with no trust in the model; works with the stock tool-call shape.
- **Gave up:** two genuinely identical requests in the same conversation are treated as one (the user has to change the wording).
- **Revisit when:** the plugin patch can send the LLM tool-call id in `_meta`; use that as the key.

### T-36 A thin Redmine write server instead of reusing redmine-mcp-server 🟡 (D-36)
- **Chose / over:** our own one-tool `foo-redmine` **over** `jztan/redmine-mcp-server` (works on Redmine 7, per user) behind a proxy.
- **Gained:** the same guard as foo-knowledge (context, scope, denylist, audit, write keys) in about 100 lines; only the tool the templates need.
- **Gave up:** the 57 ready-made Redmine tools; each new Redmine tool is ours to write.
- **Revisit when:** a template needs more than a few Redmine tools; then wrap the reused server with an id-to-login proxy running our guard.

### T-37 Refuse calls from denylisted channels 🟡 (D-37)
- **Chose / over:** a hard refusal in our servers **over** relying on each agent's channel block list.
- **Gained:** no coworker can process a restricted channel, whatever its owner configures.
- **Gave up:** a Mattermost lookup per call (cached), and teams like security can't use a coworker in their own channel.
- **Revisit when:** the policy gets an owner and allows audited, dedicated coworkers for those teams.

### T-38 Servers on host loopback for now 🟡 (D-38) — done: Compose services with no published port (T-68)
- **Chose / over:** `127.0.0.1` on the host **over** `0.0.0.0` (the spike) or containers.
- **Gained:** nothing on the LAN can reach the servers; quick dev loop.
- **Gave up:** any local process can still call them (the shared secret is the guard).
- **Revisit when:** production: compose services with no published port.

### T-39 Pre-context refusals are logged, not audited 🟡 (D-39)
- **Chose / over:** server log lines **over** widening `AuditEntry` to allow a missing context.
- **Gained:** the audit table only holds rows with a known requester and coworker.
- **Gave up:** probing with a bad secret isn't in the audit table.
- **Revisit when:** production alerting; or make `AuditEntry.ctx` optional.

### T-40 The scheduler writes the report itself instead of asking the plugin for an agent turn 🟡 (D-40)
- **Chose / over:** our code queries the knowledge layer and posts as the coworker's bot **over** a bot post with `activate_ai` that starts a plugin turn.
- **Gained:** the run really is the coworker's (`CallContext.scheduled`), so only its scope and the channel audience apply; a deterministic report that tests can check exactly; no LLM cost; no extra "trigger" bot whose identity the MCP servers would have to special-case.
- **Gave up:** no LLM-written summary, and the plugin doesn't trace the scheduled part (our own Langfuse span does).
- **Revisit when:** a scheduled job needs reasoning (e.g. "summarise this week's incidents"): then a server plugin that runs a turn as the coworker, or upstream cron support in the plugin.

### T-41 An OTel Collector in front of Langfuse for the plugin's spans 🟡 (D-41)
- **Chose / over:** a collector that turns the plugin's OTLP/gRPC into OTLP/HTTP with auth and renames attributes **over** patching the plugin's exporter (more Go to carry, T-26) or going without plugin traces.
- **Gained:** model, tokens, latency and tool calls of every plugin turn in Langfuse, with config only.
- **Gave up:** one more container; plugin spans have no prompt or response text and are split across traces per turn, so they're for cost and latency, not for debugging answers.
- **Revisit when:** the plugin emits GenAI semantic conventions or supports OTLP/HTTP headers; then point it at Langfuse directly.

### T-42 Templates in git, pushed with `provision` 🟡 (D-42)
- **Chose / over:** YAML templates and an idempotent provisioner **over** clicking agents together in the System Console or the plugin's export/import JSON.
- **Gained:** reviewable, versioned coworkers (scope, owner, tool grants together), reproducible after a reset, and the registry the MCP servers need for scope.
- **Gave up:** console edits are overwritten on the next run; self-service team setup still needs a PR or an admin.
- **Revisit when:** ~300 teams self-serve: a small "create coworker from template" form that writes the template and runs `provision` with approval (D-15). Built without the approval step: `/coworker` (D-71, T-71).

### T-43 Short-lived bot tokens for scheduled posts 🟡 (D-43)
- **Chose / over:** mint, post, revoke per run **over** storing a long-lived token per coworker bot.
- **Gained:** no bot secrets at rest; a leaked token is useless within seconds.
- **Gave up:** the scheduler holds admin credentials, which is broader than it needs.
- **Revisit when:** production: a dedicated service account with only "create token for agent bots", or a server plugin.

### T-44 Deterministic eval checks first 🟡 (D-44)
- **Chose / over:** substring and URL checks on datasets built from the seed **over** starting with an LLM judge.
- **Gained:** cheap, repeatable, explainable; runs in CI; scores tracked in Langfuse.
- **Gave up:** weak on free-text answers (a refusal can pass a bait case); substring checks only catch what they name.
- **Revisit when:** WS-1 merges (run against the real index) and answers matter: add an LLM judge with human-checked labels.

### T-45 A listing method for reports instead of reusing search 🟡 (D-45)
- **Chose / over:** an explicit `stale()` listing **over** search with a large k.
- **Gained:** a complete report that doesn't depend on ranking; a simple SQL query.
- **Gave up:** one more contract method; the title filter is a plain substring.
- **Revisit when:** reports need more than "stale + title" (e.g. per-team digests): add a filter object, not more search tuning.

### T-46 Title-based near-duplicate cap in search 🟡 (D-46)
- **Chose / over:** skip a candidate once two near-duplicates (same title words, or ≥70% word overlap in one container) are in the results **over** MMR on embeddings or clustering.
- **Gained:** the canonical page surfaces (SaaS page 33rd → 5th); one readable rule, no extra queries; repetition still shows (two of each).
- **Gave up:** titles only (same body, different titles still both show); no count of what was hidden; a fixed threshold that could merge two genuinely different short titles in one container.
- **Revisit when:** results need body-level diversity or a "+6 similar" count: MMR over the chunk embeddings, and a contract field for the duplicate count.
- **Seen after merge:** repeats spread across channels with a number in the title ("conference ticket over $<amount>") slip through and bury the expense policy. Next step: ignore numbers in titles and allow the fuzzy match across containers for chat.

### T-47 Fixed claim patterns for wiki-vs-repo runbooks 🟡 (D-47)
- **Chose / over:** a few regexes (restart command, credential location) compared deterministically **over** an LLM comparing the two documents.
- **Gained:** explainable ("the wiki says X but docs/credentials.md says Y"), testable, free, no hallucinated conflicts; both sides ACL-filtered like everything else.
- **Gave up:** recall: only the claims we wrote patterns for, in the wording this seed uses; computed per `conflicts()` call (a few extra queries and live checks) instead of at crawl time.
- **Revisit when:** runbooks vary in wording or there are many claim kinds: extract claims at crawl time into a table, and use an LLM only to propose new patterns for review.

### T-48 The team channel as weak, widely visible ownership evidence 🟡 (D-48)
- **Chose / over:** treat `team-eng-<service>` channel existence as chat evidence (0.2) **over** telling people without repo access only "ownership unclear", or showing them CODEOWNERS-derived claims they can't verify.
- **Gained:** ada gets the right team and a place to ask, from something she can open; no repo content leaks.
- **Gave up:** relies on a naming convention, not on a statement of ownership; hard-codes the `team-eng-` prefix (service repos are engineering's); reuses the `chat` evidence kind.
- **Revisit when:** there's an HR/org system or a service registry (production): use it as the visible evidence, and add an evidence kind for it.

### T-49 Stale claims rank last 🟡 (D-49)
- **Chose / over:** sort by (current, confidence) **over** confidence alone.
- **Gained:** a dissolved team is never presented first, even with a lot of (stale) evidence.
- **Gave up:** a weak current claim beats a strong stale one; callers must still handle "every claim is stale".
- **Revisit when:** staleness becomes graded (e.g. "probably still right") instead of a flag.

### T-50 The flagger reads all non-restricted chat 🟡 (D-50)
- **Chose / over:** `mattermost` in the flagger's scope with no channel filter **over** listing the ~40 `team-eng-*` channels.
- **Gained:** the "dc1 is gone" disputes count as conflict evidence wherever they were posted; no channel list to maintain.
- **Gave up:** a wider scope for a scheduled coworker; follow-up answers in the report thread can cite chat from any public channel (the audience rule still applies).
- **Revisit when:** chat noise starts creating false conflicts: limit to engineering channels.

### T-51 Evals that name the document, the requester and the stale owner 🟡 (D-51)
- **Chose / over:** URL-level expectations and a per-case requester **over** "any conflict" and "always as lee".
- **Gained:** a conflict on the wrong document, or an ownership answer that only looks right for engineers, now fails; ACL leaks in conflicts are caught.
- **Gave up:** cases depend on exact URLs and the seed; the "no expect_owner" ownership rule accepts an empty answer, so it can't tell a good "unclear" from a broken graph (the live who-owns case covers that).
- **Revisit when:** the seed or URL scheme changes; or add an expected route channel once WS-4 gives one.

### T-52 A fixed answer order in the instructions 🟡 (D-52)
- **Chose / over:** a prescribed sentence order for conflicts **over** a general "say which is newer" rule, and **over** a bigger model.
- **Gained:** on `gpt-5.4-nano` the newer source came first in 1 of 2 tries (0 of 3 with the general rule, 0 of 1 with `gpt-5.4-mini`). Better, not reliable. who-owns for ada now says "ownership unclear" (2 of 2 live runs).
- **Gave up:** stiffer answers; still model behaviour, not a guarantee.
- **Revisit when:** the MCP tool returns conflicts already ordered and labelled ("current" vs "stale"), so the model only has to copy them.
- **Seen after merge:** 0 of 4 post-merge runs (live eval, a re-ask, two demo DMs) led with the newer source. Revisit now: move the ordering into the tool output.

### T-53 An LLM judge as a second gate 🟡 (D-53)
- **Chose / over:** substring checks AND a `gpt-5.4-mini` judge on a per-case rubric **over** either alone.
- **Gained:** catches what substrings can't (stale answer first, a missing policy citation, a refusal that happens to contain "approval"); its reason is in the report and in Langfuse.
- **Gave up:** costs tokens per run, not fully repeatable, and only as good as the rubric (a vague rubric passed a weak answer). Not calibrated against human labels yet.
- **Revisit when:** a labelled set exists: measure judge agreement, pin the judge model, and run the judge on sampled production traces.

### T-54 One settings file and one prompts folder 🟡 (D-54)
- **Chose / over:** a typed `Settings` with sections, values in `settings.yaml` and prompts in `prompts/` **over** tuning constants and prompt strings next to the code that uses them.
- **Gained:** one place to see and change every number, model name, port and the denylist, overridable per environment without a code change; reviewers can read and diff every prompt the models see without reading Python; a typo in a section or a missing prompt key fails at start-up, not mid-call.
- **Gave up:** a reader jumps between the code and `settings.yaml`/`prompts/` to see a value or text; settings must be passed down through constructors and function arguments (more parameters); placeholders in `prompts/messages.yaml` are only checked when the text is formatted.
- **Revisit when:** teams create coworkers themselves (D-15): instructions and tool descriptions then want versioning and review per coworker (a prompt registry, or Langfuse prompt management), and per-environment settings want a real config service.

### T-55 The tool output leads with the newest source 🟡 (D-55)
- **Chose / over:** a summary that opens with the newest chat and labels it as chat **over** the old "<stale item> is disputed in N threads" wording, and templates in `prompts/knowledge.yaml` **over** f-strings in the code.
- **Gained:** the model copies an order instead of choosing one (D-52's open problem); a question is quoted as a question; every model-facing text the index builds is reviewable in one file.
- **Gave up:** the summary is longer; the newest *chat* leads even when the chat is wrong (the label says so, but the model still reads it first); stored evidence texts change only after a crawl or a sync batch.
- **Revisit when:** the live eval and demo show whether nano now leads with the newer source in the residency case.

### T-56 No route over a stale route 🟡 (D-56)
- **Chose / over:** `route_to: null` + "ownership unclear" + where to ask **over** routing to the best (stale) claim with `stale: true`.
- **Gained:** the tool can't send a request to a dissolved team, whatever the model does.
- **Gave up:** one fixed fallback channel (`#eng-all`) for every entity, including non-engineering ones.
- **Revisit when:** ownership covers non-engineering areas: pick the fallback from the entity's department.

### T-57 Webhooks + websocket + catch-up into one queue 🟡 (D-57) — the queue is now Celery on Redis (T-64); the rest stands
- **Chose / over:** native webhooks, a receiver that only records, a Postgres queue with `SKIP LOCKED` and a fetch-current-state worker **over** processing in the request, trusting event payloads, or a broker (Redis, a job framework).
- **Gained:** seconds instead of hours; idempotent and order-free (the fetch decides); BookStack's and Redmine's single delivery attempt never waits on the index; failures are visible and replayable; no new infrastructure.
- **Gave up:** three more processes to run; admin credentials and two web-UI logins to register hooks (no webhook APIs); BookStack's secret sits in a URL its admins can read; Mattermost channels the admin hasn't joined only sync every minute, with ~300 API calls per pass.
- **Revisit when:** many channels or teams: a Mattermost server plugin (D-08 production) replaces the catch-up poll; alerts on failed events and the oldest pending event (D-09). Hook registration through admin web logins is take-home only (accepted 2026-11-28): in production it's a one-off admin step or a scoped service account, and the web passwords aren't settings every process must load.

### T-58 Events for content, crawls for the rest 🟡 (D-58)
- **Chose / over:** events for content and the memberships that have events **over** covering every change (team and project memberships, renames) with extra code.
- **Gained:** a small worker; the crawl already handles those cases.
- **Gave up:** a Gitea team change or a book rename takes until the next crawl.
- **Revisit when:** permission changes must apply in seconds everywhere (audit needs): add identity events or a short identity-crawl cadence.

### T-59 Call counts in the database 🟢 (D-59)
- **Chose / over:** counters in foo-db per requester and per coworker **over** in-process counters (the plugin has no tool-call limits).
- **Gained:** one limit across both servers and restarts; a refusal is audited like any other.
- **Gave up:** four small upserts per call; clock-minute windows let up to 2x the limit through across a minute boundary; counts tool calls, not LLM tokens.
- **Revisit when:** load makes the writes matter (Redis), or budgets need token counts from the plugin's traces.

### T-60 A citation check after the reply is posted 🟡 (D-60)
- **Chose / over:** a websocket listener that replies in the thread **over** patching the plugin to block replies before sending.
- **Gained:** no further plugin patch; catches made-up links even when no tool was called (verified live).
- **Gave up:** readers may see a bad link before the flag; matching by conversation and a 60-minute window, not the exact turn; a bot token per coworker while the listener runs; new coworkers need a restart.
- **Revisit when:** upstreaming the D-27 patch: add a pre-post hook (or the post id in `_meta`) and block instead of flag.

### T-61 Withhold flagged content; classify only pre-filter hits 🟡 (D-61)
- **Chose / over:** withholding the whole item **over** cutting out the injected sentence; a keyword pre-filter before the classifier **over** classifying every result.
- **Gained:** a crafted text never reaches the model, its citation still does; about 10% of the index ever needs a model call, once each (the whole-index scan cost ~0.1M input tokens on nano).
- **Gave up:** a long page with one bad line is withheld whole; an injection with none of the pre-filter's words reaches the model unclassified (a random sample of 40 others found none); the first sight of a text adds about 1.5 s.
- **Revisit when:** a red-team set exists: measure recall, widen the pre-filter or classify everything; or screen at index time instead of query time. Production also needs a classifier-outage path (the user's call, 2026-11-28: not designed for now): today a tool call whose results hit the pre-filter fails while the OpenAI classifier is down; withhold the item instead, or fail over to a second classifier.

### T-62 Hold back sensitive data on a classifier's word 🟡 (D-62)
- **Chose / over:** holding back a probable match **over** returning it with a warning.
- **Gained:** pay, health and similar data no ACL marks stays out of answers a channel sees.
- **Gave up:** false positives hide useful text (one before the prompt fix); the model can't summarise a held-back item even for someone allowed to read it.
- **Revisit when:** sources carry sensitivity labels (BookStack tags, Redmine private flags): turn them into code rules and keep the classifier for the rest.

### T-63 One FastAPI app instead of seven processes 🟡 (D-63)
- **Chose / over:** one FastAPI process with the MCP servers mounted and the loops as background threads **over** seven separate processes.
- **Gained:** one thing to start, restart and read logs from; the embedding model loads once; one database pool and one set of start-up checks.
- **Gave up:** a crash or a stuck loop can take down everything; parts can't be scaled separately; Mattermost and the webhook senders reach the same port, separated by path and secret instead of by port.
- **Revisit when:** one part needs its own scaling or keeps failing: run the same app with a flag that turns on only that part.

### T-64 A framework stack over plain code ✅ (D-64)
- **Chose / over:** async FastAPI, SQLAlchemy ORM, `Depends`, fastmcp and Celery on Redis **over** plain synchronous code with SQL, a Postgres queue and hand-started processes.
- **Gained:** familiar, standard building blocks a reviewer recognises; models instead of SQL strings; retries, scheduling and worker scaling from Celery; one app to deploy.
- **Gave up:** more dependencies and a Redis container; async code is harder to read and test; the queue is no longer a table we can query or replay with SQL, and enqueueing isn't in the same transaction as our writes; Celery tasks need a small wrapper to run async code.
- **Revisit when:** debugging lost or stuck work gets hard: add Flower or a results backend, or bring back an events table as a record.

### T-65 A real page edited and restored for the live-sync demo 🟡 (D-65)
- **Chose / over:** editing a seeded page through the API and saving its text back **over** a demo-only page or database surgery.
- **Gained:** the demo changes the answer to a question it already asks; it goes through the same webhook → Celery → index path as a real edit; every step is checked.
- **Gave up:** the page's revision history grows by two per run, and its last-edited date and editor become the restore's.
- **Revisit when:** the history matters (a customer audit, a hand-in that must match the seed byte for byte): use a demo page in a demo book, created and deleted by the scenario.

### T-66 Bots join only the channels they're allowed in by name 🟡 (D-66)
- **Chose / over:** joining the `allow` channels at `provision` **over** joining every channel for `block` coworkers, or leaving bots out of channels.
- **Gained:** the service-desk replies, the ones most read by many people, are checked; no extra code path in the listener.
- **Gave up:** a "bot joined" system message in each allowed channel; `@policy-helper` and `@who-owns` replies in channels stay unchecked unless the bot is a member.
- **Revisit when:** coworkers are used in channels a lot: the plugin pre-post hook (T-60) instead of membership.

### T-67 Links from the instructions count as given 🟡 (D-67)
- **Chose / over:** allowing the links in the agent's instructions **over** flagging them or moving them into a tool.
- **Gained:** no false flag on every service-desk answer that points at its ticket form.
- **Gave up:** whoever edits the instructions can allow any link; the check reads them once at start (restart after `provision`, as before).
- **Revisit when:** instructions are edited by teams themselves (Part 5 form edits): review links in instructions, or serve fixed links from a tool.

### T-68 Containers on the Compose network, two URLs per system 🟡 (D-68)
- **Chose / over:** one image, `app` + `worker` + two one-shot steps in the same Compose project, reached by service name **over** host processes on loopback.
- **Gained:** one `up` starts everything; restarts on failure and after a reboot; no port of ours on the host; the links people click are unchanged.
- **Gave up:** four more settings (`*_api_url`); a rebuild after each code change; Mattermost allows outbound calls to `app` (a name, not a range); the secret-file check only applies on the host.
- **Revisit when:** production: an orchestrator with secrets from a vault, the image built in CI, and one internal DNS name per system instead of Compose names.

### T-69 Flower over a stored record of failures 🟡 (D-69)
- **Chose / over:** Flower on Celery's events **over** a result backend or bringing back an events table.
- **Gained:** a page that lists failed and retried tasks with their arguments and errors, with no code of ours.
- **Gave up:** history lives in Flower's memory; one more service holding our secrets; basic auth, not SSO.
- **Revisit when:** someone needs to replay failures after a restart, or alerts: a result backend plus alerts on the failure rate.

### T-70 One secrets file ✅ (D-70)
- **Chose / over:** one `.env` **over** a file per consumer (`.local/settings.env`, `.local/langfuse.env`, `.local/bookstack_token`).
- **Gained:** one file to create, copy into a worktree, back up and `chmod 600`; no duplicated BookStack token.
- **Gave up:** least privilege between containers: each one that reads it gets every secret.
- **Revisit when:** anything beyond one developer machine: per-service secrets from a vault or Docker secrets.

### T-71 Self-service form, no approval 🟡 (D-71)
- **Chose / over:** a Mattermost form that provisions at once **over** a form that opens a pull request, or admin approval first.
- **Gained:** a team makes a coworker in a minute without git; it can't reach more than its creator can see, and the guard still applies requester, channel and denylist on every call.
- **Gave up:** no review of who creates what (only the owner on record and the audit log); coworkers from the form aren't in git; nothing to edit or delete them yet.
- **Revisit when:** more than a few teams use it: an approval step and edit/delete, and a cap per team.

### T-72 The thread's non-LLM posts vouch for links 🟡 (D-72)
- **Chose / over:** trusting links in people's and the scheduler's posts **over** recording the report's links as "returned" when it is posted.
- **Gained:** follow-ups in a report thread aren't flagged for repeating the report; one rule, no new table rows.
- **Gave up:** a post by another integration in the thread can bring links the check then accepts.
- **Revisit when:** other bots post in coworker threads: record the scheduler's links in `security.returned_links` instead, and go back to people-only.

### T-73 One trace per turn through a second plugin patch 🟡 (D-73)
- **Chose / over:** sending the plugin's trace context in `_meta` and continuing it in our servers **over** separate plugin and server traces grouped only by user and channel.
- **Gained:** one Langfuse trace shows a whole question: each LLM call (title included), each tool call, what retrieval found, what the guard let through or held back and why, what the screen withheld, the classifier's cost. Debugging an answer means opening one trace, and nothing else is in the list.
- **Gave up:** a bigger plugin fork to rebuild per release (trace context, title context); FastAPI's HTTP spans (off, or they break the link); no traces for the pipeline (sync, crawls, citation check), so their problems need logs and Flower; trace contents include company text (kept on this machine, credentials masked).
- **Gave up (amendment):** keeping tool calls out of the trace list relies on an SDK internal (the `langfuse_trace_id` baggage key); an SDK upgrade can bring the extra rows back, which only a look at the trace list shows.
- **Revisit when:** the plugin propagates trace context itself (upstream PR), or it sends prompt and completion text (then decide what to mask, D-05 channels first).

### T-74 Evals as Langfuse experiments 🟡 (D-74)
- **Chose / over:** Langfuse datasets, experiments and an LLM-as-judge evaluator **over** YAML datasets in git and our own judge call.
- **Gained:** runs side by side in the Langfuse UI (compare experiments, per-item diffs, the trace of each task); cases editable without a commit, and items can be added from a production trace; the judge is versioned in Langfuse and the same evaluator can later score sampled production traces (T-53).
- **Gave up:** the cases aren't in git (no review of a changed expectation, and a fresh Langfuse has none); the CLI no longer waits for the judge, so its exit code ignores the rubric; the rule filters on the agent dataset's id, so recreating the dataset silently stops judging.
- **Revisit when:** evals gate CI (then export the datasets to git and wait for the `judge` score before exiting), or a second environment needs the same cases.

### T-75 LLM prompts in Langfuse, seeded once from files 🟡 (D-75)
- **Chose / over:** Langfuse prompt management as the source of truth for the 14 LLM prompts **over** files in git.
- **Gained:** prompt edits and rollbacks without a deploy (move the `production` label), version history with commit messages, each classifier generation linked to the prompt version that made it, and a place to compare versions on the evals.
- **Gave up:** Langfuse is now a hard dependency of the app, the worker, `provision` and the tests (no fallback, by rule); prompt changes aren't in code review or git history; the seed files go stale after the first edit in Langfuse; coworker instructions, MCP descriptions and the classifier still need `provision` or a restart to pick up a new version.
- **Revisit when:** more than one environment (then promote with labels `staging` → `production`, and export prompts to git in CI for review); or the plugin can read prompts itself.

## Improvements for production (running list)
- Per-user OAuth everywhere, no admin impersonation (T-12); MCP identity as signed OAuth tokens, not the plugin's unsigned header (T-25).
- Upstream our Agents plugin patch (channel, team, bot, requester and the W3C trace context in tool-call `_meta`) and drop the fork; until then rebuild it in CI per plugin release (T-26).
- MCP servers in stateless HTTP mode, so a restart doesn't break every user's session (the plugin doesn't reconnect on "session not found").
- An MCP gateway that enforces the denylist and audit centrally; allowlisted third-party servers such as Salesforce, NetSuite and Workday (T-03).
- Identity from SSO/SCIM, not username matching (T-08).
- A real job queue for Redmine; tuned crawl cadences and quiet-hours full crawls (T-06, T-20).
- A Mattermost server-plugin hook for full event coverage (T-16).
- Retrieval and answer-quality evals; red-team prompt-injection tests through chat, wiki and tickets.
- Per-team token budgets on top of the tool-call limits (T-59); a plugin hook that blocks uncited links before posting (T-60); dashboards for event lag, crawl health and failed events.
- Hosted embeddings or a dedicated vector store once scale or quality needs it (T-09).
- A classifier-outage path for injection and sensitive-data screening (withhold, or a second classifier) (T-61); webhook registration by a scoped service account or a one-off admin step, not stored admin web passwords (T-57).
