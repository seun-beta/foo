# Agentic coworkers for Foo Corp: decisions, trade-offs, production

**What it does.** Any team can set up a coworker (a Mattermost bot with instructions, tools and a scope) from a template or with `/coworker`. It answers from Mattermost, Gitea, BookStack and Redmine, never shows anyone what they couldn't open themselves, and flags stale or conflicting sources. Details: [DESIGN.md](DESIGN.md) · decisions [D-NN](docs/DECISIONS.md) · trade-offs [T-NN](docs/TRADEOFFS.md).

## Architecture
- **Chat and agent loop:** the installed Mattermost Agents plugin, plus our ~30-line Go patch that adds the channel, bot and trace context to every tool call.
- **Tools:** two MCP servers (knowledge, Redmine tickets) in one async FastAPI app. Every call goes through one **guard** (trusted context → coworker → limits → denylist → results filtered → audit row).
- **Knowledge:** our own index over all four systems (Postgres + pgvector, hybrid search, local embeddings) with each source's permissions, ownership evidence and staleness signals. Webhooks and the websocket queue Celery tasks (updates in seconds); crawls catch what events miss.
- **Ops:** Langfuse (one trace per question, prompts, eval experiments), an audit table, Flower; one Compose stack.

## Key design decisions
1. **Reuse the plugin, don't build a bot (D-19).** It gives bots, self-service agents, an approval UI and per-user identity. It didn't send the channel, and the model's channel argument can be faked, so we **patched it** rather than trust the model (D-27).
2. **Index ourselves, on Glean's patterns (D-07, D-10).** Source search is keyword-only, and spotting a stale runbook needs every source on a topic side by side.
3. **Access = coworker scope ∩ asker's permissions ∩ channel audience (D-04, D-18),** re-checked live in the source before returning (D-34). The audience rule goes beyond Glean: our answers are read by a whole channel.
4. **Code enforces, AI detects (D-25).** Identity, permissions, denylist, approvals, write-once keys, rate limits and the citation check are code. An LLM classifier for injection and sensitive data is only a second layer.
5. **Evidence, not a single truth (D-13, D-14).** Ownership is weighted, decaying evidence (CODEOWNERS > README > catalog); conflicts are shown with dates, not settled silently. The data is full of dead hosts and dissolved teams.
6. **Safe defaults for 300 teams (D-05, D-06, D-42).** The draft AI policy's restricted channels are on an admin-owned denylist; writes ask first and run once; coworkers are templates provisioned through the plugin API.

## Main trade-offs
| Chose | Gained | Gave up |
|---|---|---|
| The Agents plugin over our own bot | most of the chat and agent layer for free | control of the loop; approval is per tool, not per coworker; no schedules (we built a scheduler) |
| Carrying a plugin patch | the channel rule enforced in code | a fork to rebuild on every plugin release |
| Our own index over live search | recall, conflicts, staleness, our ranking | a copy of everyone's data; drift between syncs (live checks cover what's returned) |
| Admin impersonation + an unsigned user header behind a shared secret | real per-user permissions today, no OAuth setup | the admin keys and the shared secret are high-value secrets |
| The audience rule in channels | no leaks through channel replies | channel answers can be less complete than DMs |
| One app + Celery, prompts and evals in Langfuse | one thing to deploy; prompt edits without a deploy | Redis and Langfuse become hard dependencies; prompts and eval cases aren't in git |

## What I'd do differently in production
- **Identity:** per-user OAuth instead of admin impersonation; MCP servers as OAuth resource servers with Mattermost as IdP; people matched through SSO/SCIM, not usernames.
- **Plugin:** upstream the patch, plus a pre-post hook so made-up links are blocked, not flagged.
- **Platform:** an MCP gateway applying the denylist, audit and limits to third-party servers; a vault with per-service secrets; our own managed database (here it shares Postgres with the customer's); alerts on sync lag and crawl health.
- **Self-service:** approval, edit and delete for `/coworker`; opt-in channel indexing once the AI policy has an owner; per-team token budgets.
- **Quality:** human labels to calibrate the LLM judge; a red-team set for the injection classifier, and a path for when it's down (today the call fails); evals gating CI.

**Known weak spots:** on `gpt-5.4-nano` the data-residency answer still opens with the stale "us-east" page although the tools list the newer source first (34/35 live evals); the judge is uncalibrated.
