# Trade-offs

What each choice gained, what it gave up, and when to revisit it (usually: what changes in production). IDs are stable; the decision behind each is in `docs/DECISIONS.md`. `DESIGN.md` §6 summarises the ones that matter most, and §8 lists the production changes.

## 1. Build vs reuse

| T | Chose (over) | Gained | Gave up | Revisit when | D |
|---|---|---|---|---|---|
| T-01 | The Agents plugin (over our own bot) | self-service agents, access lists, Accept/Reject UI, per-user identity to MCP, traces: most of layers 1–2 | control of the loop; approval per tool server-wide, not per coworker; no scheduled triggers; tied to plugin versions | scale needs per-coworker approval or triggers: a thin server plugin | D-19 |
| T-02 | Our own knowledge layer on Glean's patterns (over the plugin's posts-only search + live calls) | all four sources in one permission-aware index; ownership and conflicts | the biggest build in the project; connectors, sync and ranking to maintain | new sources (one connector each) or scale beyond pgvector | D-07, D-10 |
| T-03 | Reuse MCP servers where they fit (over writing all) | less code where it works | reused servers apply only the source's permissions, not our denylist, scope or audit; in the end none fit (T-36) | production: an MCP gateway that applies our rules to every server | D-16, D-21 |
| T-04 | Upgrade the given stack (over the pinned versions) | supported versions (45 Gitea CVEs), Agents 2.x, Redmine webhooks | changed the customer's environment; re-seeded with no rollback | production: change-managed upgrade with backups and rollback | D-20 |
| T-36 | Our own one-tool Redmine server (over `jztan/redmine-mcp-server` behind a proxy) | the same guard as foo-knowledge in ~100 lines | 57 ready-made tools; every new Redmine tool is ours | a template needs many Redmine tools: wrap the reused server in a guard proxy | D-36 |
| T-80 | Our thin Gitea server (over `gitea-mcp` behind a proxy) | the same guard, write key and audit as every tool | the ready-made tool set; each Gitea tool is ours | a template needs many Gitea tools: a guard proxy in front of `gitea-mcp` | D-80 |

## 2. Knowledge layer

| T | Chose (over) | Gained | Gave up | Revisit when | D |
|---|---|---|---|---|---|
| T-05 | Index the content (over live search) | recall; every source on a topic side by side; our ranking | a copy of everyone's data; drift between syncs (the live check covers what's returned) | — | D-07 |
| T-06 | Events + incremental + full crawls (over events only, polling, or CDC) | correct despite webhooks that never retry | a missed delete can stay up to 28 days; crawls cost API calls | deletes must vanish fast: shorter full crawl or delete hooks | D-11 |
| T-07 | Events as notifications, fetch current state (over indexing payloads) | idempotent, order-free; a forged payload can't poison the index | one API call per event | — | D-09 |
| T-08 | ACLs as principals + memberships (over user lists) | a team change is one row | everything rests on identity matching by username/email (`ada.berg` vs `ada.berg2`) | production: identities and groups from SSO/SCIM | D-12 |
| T-09 | Local embeddings, pgvector (over a hosted API and a vector DB) | free, offline, no data leaves the box | embedding quality and scale headroom | millions of chunks, or retrieval evals show a gap | D-07 |
| T-10 | Ownership as weighted, decaying evidence (over one source of truth) | right answers despite the stale catalog; provenance to show | probabilistic answers; hand-tuned weights | usage data: learn weights; let owners confirm | D-13, D-33 |
| T-11 | Show conflicts (over picking a winner) | honest answers that surface stale docs | longer answers | detection is reliable: "use X (Y is stale)" and auto-file a ticket to the owner | D-14 |
| T-30 | Mirror ACLs exactly, no `public` shortcut | correct for people missing from a system | ~84k membership rows; slower identity sync | SSO/SCIM groups exist | D-30 |
| T-31 | Signals nudge ranking (over strong penalties) | stale-but-relevant items stay visible with their flags | fresh, loosely related items don't jump ahead | evals or citations give data to tune | D-31 |
| T-32 | Phrase-list dispute detection (over an LLM per thread) | deterministic, free, catches every seeded dispute | recall on new phrasings | real chat: an NLI/LLM classifier behind an eval set | D-32 |
| T-33 | Live check on every returned result | permission changes and deletes since the last crawl never leak | 1–4 HTTP calls per hit; ownership evidence isn't live-checked | latency matters or sources rate-limit: cache checks briefly | D-34 |
| T-34 | Index every non-restricted channel (over opt-in) | the planted problems are findable | no "this team agreed to AI reading its channel" guarantee | the AI policy is agreed: opt-in is a one-line filter | D-34 |
| T-45 | A `stale()` listing for reports (over search with a big k) | a complete report independent of ranking | one more contract method | reports need richer filters | D-45 |
| T-46 | Title-based near-duplicate cap | the canonical page surfaces (33rd → 5th) | titles only; repeats with numbers in the title slip through | body-level diversity needed: MMR on embeddings | D-46 |
| T-47 | Fixed claim patterns, wiki vs repo (over an LLM comparison) | explainable, testable, no invented conflicts | only the claims we wrote patterns for | many claim kinds: extract at crawl time, LLM proposes patterns | D-47 |
| T-48 | Team channel as weak visible ownership evidence | people without repo access get the right team and a place to ask | rests on a naming convention | an org system or service registry exists | D-48 |
| T-49 | Stale claims rank last | a dissolved team is never presented first | a weak current claim beats a strong stale one | staleness becomes graded | D-49 |
| T-55 | Tool output leads with the newest source | the model copies an order instead of choosing | the newest *chat* leads even when it's wrong (labelled as chat) | — | D-55 |
| T-56 | No route over a stale route | can't route to a dissolved team whatever the model does | one fallback channel (`#eng-all`) for everything | ownership covers non-engineering areas | D-56 |
| T-57 | Webhooks + websocket + catch-up poll | seconds, not hours; single-attempt webhooks never wait | web-UI logins to register hooks; BookStack's secret in a URL; non-joined channels sync once a minute | many channels: a Mattermost server plugin; hooks by a scoped service account | D-57 |
| T-58 | Events for content, crawls for the rest | a small worker | a Gitea team change or rename waits for the crawl | permission changes must apply in seconds | D-58 |
| T-88 | Context line in chunk text + query guidance in the tool description (over a separate rewrite LLM call, or metadata only as columns) | "IT ticket" or "expense policy page" matches stored words; no extra call per search | a few tokens per snippet; re-embed when an item moves; the model may still write a poor query | evals show missed results the agent's own query can't fix: add filters, then a rewrite step | D-88 |

## 3. Permissions and safety

| T | Chose (over) | Gained | Gave up | Revisit when | D |
|---|---|---|---|---|---|
| T-12 | Admin impersonation to act as the user (over per-user OAuth) | real per-user permissions today, no OAuth setup in four systems | the admin keys are the most valuable secret in the system | production: per-user OAuth, short-lived tokens | D-17 |
| T-25 | The plugin's unsigned user header + a shared secret (over OAuth with Mattermost as IdP) | works now, zero setup | anyone with the secret and network access can claim any user | production: MCP servers as OAuth resource servers | D-17 |
| T-26 | Carry a small plugin patch (over DB lookups or the model's channel) | audience rule and scope enforced in code, race-free, ~30 lines | a fork to rebuild per release; a newer prepackaged Agents replaces it and our servers refuse calls | upstream merges it | D-27 |
| T-13 | *Superseded by T-91.* Audience rule in channels (over the asker's access) | no leaks through channel replies | channel answers can be less complete | users mostly get "ask in a DM": wrong channel or docs need wider sharing | D-18 |
| T-91 | The requester's rights, and their Share / Keep private in channels (over the audience rule) | repo work and hand-offs work in team channels; one rule people understand | an automatic guarantee: a careless Share can show content to people who can't read it | a team needs hard guarantees in a channel: a per-channel switch back to the audience rule | D-91 |
| T-14 | Admin-owned denylist on top of source permissions | the most sensitive data stays out; one switch for the future policy owner | e.g. security can't use a coworker in its own channel | the policy gets an owner: allow audited dedicated coworkers | D-05 |
| T-37 | Hard refusal in denylisted channels (over agent block lists) | no coworker owner can override it | a lookup per call (cached) | as T-14 | D-37 |
| T-15 | Writes need approval | injection can't trigger a write by itself | friction; the plugin can't say "autonomous for this coworker" | a tool has a clean record and is undoable | D-06 |
| T-35 | Server-computed write keys (over a model key) | retries can't file twice | two identical requests in one conversation count as one | the patch sends the tool-call id | D-35 |
| T-16 | Opt-in channel indexing | no surprise AI reading | coverage | *not built (T-34)* | D-08 |
| T-23 | Code for guarantees, AI for detection | testable guarantees; fooling the model isn't a breach | AI layers add latency, cost, false positives; novel attacks partly covered | — | D-25 |
| T-39 | Pre-context refusals logged, not audited | audit rows always have a requester and coworker | probing with a bad secret isn't in the audit table | production alerting | D-39 |
| T-59 | Call counts in the database | one limit across servers and restarts; refusals audited | four upserts per call; clock windows; tool calls, not tokens | load (Redis) or token budgets | D-59 |
| T-60 | Citation check after posting (over a pre-send plugin hook) | no second patch; catches made-up links | a reader may see the link before the flag; conversation + 60-min window, not the exact turn | upstreaming the patch: add a pre-post hook and block | D-60 |
| T-61 | Withhold whole; classify only pre-filter hits | crafted text never reaches the model; ~10% of content needs a model call | a long page with one bad line is withheld; injections with none of the keywords go unclassified; the call fails if the classifier is down | a red-team set: measure recall; an outage path | D-61 |
| T-62 | Hold back on the classifier's word | pay, health and similar data stays out of channel answers | false positives hide useful text | sources carry sensitivity labels: make them code rules | D-62 |
| T-66 | Bots join only their named channels | service-desk replies are checked | `policy-helper`/`who-owns` channel replies unchecked unless a member | the pre-post hook (T-60) | D-66 |
| T-67 | Links in instructions count as given | no false flag on the ticket-form link | whoever edits instructions can allow any link | teams edit instructions: review links | D-67 |
| T-87 | Render AI-generated links (over the plugin's plain-text default) | cited sources are one click away | a crafted link is clickable until the citation check flags it | a host allowlist in the webapp patch makes unknown links plain text | D-87 |
| T-72 | A thread's non-LLM posts vouch for links | report follow-ups aren't flagged | another integration's bot post can vouch for links | other bots post in coworker threads | D-72 |

## 4. Product shape

| T | Chose (over) | Gained | Gave up | Revisit when | D |
|---|---|---|---|---|---|
| T-17 | Team coworkers + service desks (over personal or one-for-all) | shared team context, clear ownership, repeated questions answered | up to ~300 configurations | demand for personal assistants (read-only) | D-22 |
| T-18 | Templates (over blank setups) | a team is set up in minutes with safe defaults | flexibility | — | D-15 |
| T-40 | Scheduler writes the report (over an `activate_ai` turn) | the run really is the coworker's; deterministic, testable, no LLM cost | no LLM-written summary | a scheduled job needs reasoning | D-40 |
| T-42 | Templates in git + `provision` (over console clicks or export/import) | reviewable, reproducible, gives the guard its registry | console edits are overwritten | — (self-service: T-71) | D-42 |
| T-43 | Short-lived bot tokens for scheduled posts | no bot secrets at rest | the scheduler holds admin credentials | production: a scoped service account | D-43 |
| T-71 | `/coworker` form, no approval (over a PR or admin approval) | a team makes a coworker in a minute; it can't see more than its creator | no review of who creates what; not in git; no edit or delete | more than a few teams: approval, edit/delete, a cap per team | D-71 |
| T-77 | One front door that suggests specialists (over a hidden hand-off or many bots to remember) | one name to learn; it's always clear which bot acts | one extra message when a specialist fits better | the plugin can pass a thread between bots: hand off directly | D-77 |
| T-78 | Capabilities ticked in `/coworker`, writes off by default | any team gives its coworker real actions in minutes, never more than its base template | no review of which team gets which write | more than a few teams: an admin approval step for write capabilities | D-78 |
| T-79 | Accept on every write (over auto-approve for low-risk writes) | nothing changes without a person; the Accept/Reject ratio is a quality signal | friction for high-volume desks (50 tickets a day) | per-coworker approval policies (the plugin sets them server-wide) | D-79 |
| T-82 | BookStack edits with the admin token after our own rights check | wiki edits without per-user tokens | page history shows Admin; our code, not BookStack, decides | production: per-user tokens or OAuth | D-82 |
| T-83 | No scheduled coworkers | no unattended writes; less code (scheduler, bot tokens) | proactive work: reports, triage, nudges | production: independent agents with their own scoped identity and an allowlist of background writes | D-83 |
| T-86 | Default model in settings, template override (over a model in every template, or settings only) | one place to switch; a stronger model only where it pays | the model a coworker uses is in two places to read | per-team budgets: choose the model by budget | D-86 |
| T-84 | Owner pause in the guard | a misbehaving coworker stops at once | the bot still answered without tools until resumed (fixed by T-93) | — | D-84 |
| T-93 | A paused coworker is re-provisioned to only say it is paused (over a plugin patch with a fixed reply) | people learn at once that it's paused and who owns it; no plugin change | one small LLM call per message to a paused bot; model-worded (no tools, so no data) | it ever says anything else: a `paused` flag in the plugin with a fixed, LLM-free reply | D-93 |
| T-90 | The front door hands off in the same thread (plugin patch) (over naming the coworker) | one conversation; the request arrives with its details; every check unchanged | a bigger patch to carry; one more model turn; no hand-off in DMs or where the target isn't allowed | the plugin supports agent-to-agent upstream | D-90 |
| T-94 | A thread reply right after a coworker's answer to you continues with it (plugin patch) (over @mention every time, or anyone's reply) | conversations flow without @mentions; after a hand-off you keep talking to the team coworker | a bit more patch to carry; others still @mention it; a reply meant for a colleague right after the bot's answer goes to the bot | upstream adds thread follow-ups, or users find it surprising: a per-channel switch | D-94 |
| T-95 | `/coworker` from Blank with owner-written instructions, added after the shared rules | any team can make a coworker for any job, not only our templates' | unreviewed instructions (the rules, scope, guard and Accept still bind them); a Blank coworker's routing line is only as good as its first sentence | production: review or approval of owner instructions, edit and delete | D-95 |

## 5. Platform and operations

| T | Chose (over) | Gained | Gave up | Revisit when | D |
|---|---|---|---|---|---|
| T-19 | Postgres for index, ownership and state (over separate stores) | one system, transactional, simple | throughput headroom (the queue part moved to Celery, T-64) | volume outgrows it | D-29 |
| T-76 | One Postgres for the customer's DBs and ours; settings and texts in Python; a setup CLI | one container fewer; each value written once; tests 195 s → 110 s | our index shares a server with the systems we read; settings changes are code changes | production: our own managed database | D-76 |
| T-20 | Redmine's fire-and-forget webhooks (over our own Ruby plugin) | no Ruby | deliveries lost if Redmine restarts or we're down (the crawl catches up) | production: a real job queue in Redmine | D-08 |
| T-21 | The index inherits each source's retention | follows the data retention policy | missed deletes can sit up to 28 days | Legal decides on bots that summarise chat | — |
| T-63 | One FastAPI app (over seven processes) | one thing to run; the embedding model loads once | a crash takes the app down; parts don't scale separately | a part needs its own scaling: run it with a flag | D-63 |
| T-64 | Framework stack (over plain sync code and a Postgres queue) | standard blocks; retries and schedules from Celery | more dependencies and Redis; async is harder to read; the queue isn't queryable with SQL | lost or stuck work is hard to debug: a result backend | D-64 |
| T-68 | Compose services, no published port, two URLs per system | one `up` starts everything; no port of ours on the host | four more settings; a rebuild per code change | production: an orchestrator, vault secrets, CI-built image | D-68 |
| T-69 | Flower (over a result backend) | failed and retried tasks visible, no code of ours | history in memory only; basic auth | replays after restarts, or alerts | D-69 |
| T-70 | One `.env` | one file to create and protect | every container that reads it sees every secret | anything beyond one dev machine: a vault | D-70 |
| T-65 | Edit and restore a real page in the demo | the demo shows the change on a question it already asks | the page's revision history grows by two per run | the history must match the seed: a demo-only page | D-65 |

## 6. Observability and evals

| T | Chose (over) | Gained | Gave up | Revisit when | D |
|---|---|---|---|---|---|
| T-22 | Self-hosted Langfuse (over cloud) | traces with company data stay local | heavy local setup (Postgres, ClickHouse, Redis, S3) | production: an approved hosted option or redaction | D-23 |
| T-41 | OTel collector for the plugin's spans (over patching its exporter) | model, tokens, latency per turn with config only | one more container; no prompt or reply text (added by T-92) | the plugin supports OTLP/HTTP with headers | D-41 |
| T-73 | One trace per turn via the patch (over separate traces) | a whole question in one trace, guard decisions included | a bigger fork; no pipeline traces; relies on an SDK internal | the plugin propagates trace context upstream | D-73 |
| T-92 | Input and output on the plugin's spans via the patch (over metadata only) | the trace shows what the model was sent, what it decided, each tool's arguments and result, the question and reply | a bigger patch (+~180 lines, a third of it tests); large traces (every LLM call carries the full history); plugin content isn't credential-masked | traces leave the laptop: collector `redaction` processor; upstream: make content capture opt-in | D-92 |
| T-44 | Deterministic eval checks first | cheap, repeatable, explainable | weak on free text (a refusal can pass) | — (judge added: T-53) | D-44 |
| T-51 | Evals name the document, requester and stale owner | wrong-document conflicts and ACL leaks fail | cases depend on exact seed URLs | the seed or URL scheme changes | D-51 |
| T-52 | A fixed answer order in instructions | slightly better on nano | still model behaviour, not reliable | — (moved into the tool: T-55) | D-52 |
| T-53 | An LLM judge next to substring checks | catches stale-first answers and missing citations | tokens per run; only as good as the rubric; uncalibrated | a labelled set: measure agreement, judge production traces | D-53 |
| T-74 | Evals as Langfuse experiments (over YAML in git) | runs compared side by side; cases editable; judge reusable on production traces | cases aren't in git; the CLI doesn't wait for the judge | evals gate CI: export datasets, wait for the judge; already bitten once (2026-12-01: a volume wipe lost the datasets and judge, rebuilt from git history) | D-74 |
| T-89 | Jev decision model as judge (over an OpenAI LLM judge) | no self-preference bias; cheaper, faster; a confidence per verdict | no written reason on a fail; another vendor sees eval questions and replies; Langfuse's public API can't add its connection | rubrics become open-ended, or confidence is low: escalate those to an LLM judge of another family | D-89 |
| T-75 | LLM prompts in Langfuse (over files in git) | edit and roll back without a deploy; version linked to each generation | Langfuse is a hard dependency; prompt changes skip code review | several environments: promote by label, export to git in CI | D-75 |
| T-50 | The flagger reads all non-restricted chat | disputes count wherever posted | a wider scope for a scheduled coworker | chat noise creates false conflicts | D-50 |

Retired: T-24 (Share / Keep private layer, dropped), T-38 (loopback servers, now T-68), T-54 (`settings.yaml` + `prompts/`, now T-76).
