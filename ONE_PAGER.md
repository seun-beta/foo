# Agentic coworkers for Foo Corp: decisions, trade-offs, production

**What it does.** One front-door `@assistant` works in every channel; any team can add its own coworker (a Mattermost bot with instructions, tools and a scope) with `/coworker`, ticking what it may do. Coworkers answer from Mattermost, Gitea, BookStack and Redmine and do work there: file and update tickets, edit wiki pages, open draft pull requests. They never show anyone what they couldn't open themselves, never change what the asker couldn't change, and flag stale or conflicting sources. Details: [DESIGN.md](DESIGN.md) · decisions [D-NN](docs/DECISIONS.md) · trade-offs [T-NN](docs/TRADEOFFS.md).

## Product shape
- **One front door, many team coworkers (D-77).** People remember one name; `@assistant` answers and acts, and names the team's coworker when one fits better (a suggestion, not a hidden hand-off). Starter agents: `@devops`, `@pr-helper`, `@incident-coordinator`, `@support-escalation`, `@it-helpdesk`.
- **Teams choose what it can do, not only what it reads (D-78).** `/coworker` offers the writes its template allows (tickets, wiki edits, pull requests), each off until ticked. The platform is the product: most of 300 teams' coworkers are ones we never write.
- **One write contract everywhere (D-79):** the Accept card shows the exact change; it runs with the asker's rights; the reply links the result; undo stays in the source (draft PRs a human merges, ticket journals, wiki revisions).
- **Owners stay in control (D-84):** `/coworker pause <name>` stops every tool call at once, and the bot then only says it's paused (D-93).
- **What I'd measure:** time for a team to set up its first coworker; share of questions answered without a human; Accept/Reject ratio per coworker (already in the audit table); writes undone.
- **Requirements come from the task, not the seed data.** The draft AI policy, stale runbooks and ownership arguments in the data are demo and eval material, not a spec.

## Architecture
- **Chat and agent loop:** the installed Mattermost Agents plugin, plus our ~30-line Go patch that adds the channel, bot and trace context to every tool call.
- **Tools:** four MCP servers (knowledge, Redmine, Gitea, BookStack) in one async FastAPI app. Every call goes through one **guard** (trusted context → coworker, not paused → limits → denylist → results filtered → audit row); every write through the same steps (scope and denylist → write once → markdown link).
- **Knowledge:** our own index over all four systems (Postgres + pgvector, hybrid search, local embeddings) with each source's permissions, ownership evidence and staleness signals. Webhooks and the websocket queue Celery tasks (updates in seconds); crawls catch what events miss.
- **Ops:** Langfuse (one trace per question, prompts, eval experiments), an audit table, Flower; one Compose stack.

## Key design decisions
1. **Reuse the plugin, don't build a bot (D-19).** It gives bots, self-service agents, an approval UI and per-user identity. It didn't send the channel, and the model's channel argument can be faked, so we **patched it** rather than trust the model (D-27).
2. **Index ourselves, on Glean's patterns (D-07, D-10).** Source search is keyword-only, and spotting a stale runbook needs every source on a topic side by side.
3. **Access = coworker scope ∩ asker's permissions (D-04),** re-checked live in the source before returning (D-34). Answers are often read by a whole channel, so the asker chooses what is shared there (the plugin's Share / Keep private, D-91).
4. **Code enforces, AI detects (D-25).** Identity, permissions, denylist, approvals, write-once keys, rate limits and the citation check are code. An LLM classifier for injection and sensitive data is only a second layer.
5. **Evidence, not a single truth (D-13, D-14).** Ownership is weighted, decaying evidence (CODEOWNERS > README > catalog); conflicts are shown with dates, not settled silently. The data is full of dead hosts and dissolved teams.
6. **Safe defaults for 300 teams (D-05, D-06, D-42, D-78).** An admin-owned denylist of restricted channels, books and projects (our default); writes are off until a team ticks them, ask first, run as the asker and run once; coworkers are templates provisioned through the plugin API.
7. **Act as the asker where the source allows it (D-17, D-80 to D-82).** Gitea `Sudo` and Redmine switch-user, so the source's own permissions decide. BookStack can't act as a user, so we check the edit right with the same rules we mirror for reads, and write with the admin token.

## Main trade-offs
| Chose | Gained | Gave up |
|---|---|---|
| The Agents plugin over our own bot | most of the chat and agent layer for free | control of the loop; approval is per tool, not per coworker; no schedules |
| One front door that suggests specialists | one name to learn; always clear which bot acts | one extra message when a specialist fits better |
| Accept on every write | nothing changes without a person; a quality signal | friction for high-volume desks |
| No scheduled coworkers | no unattended writes, less code | proactive work (reports, triage, nudges) |
| BookStack edits via the admin token after our own check | wiki edits without per-user tokens | page history shows Admin; our code, not BookStack, decides |
| Carrying a plugin patch | the channel rule enforced in code | a fork to rebuild on every plugin release |
| Our own index over live search | recall, conflicts, staleness, our ranking | a copy of everyone's data; drift between syncs (live checks cover what's returned) |
| Admin impersonation + an unsigned user header behind a shared secret | real per-user permissions today, no OAuth setup | the admin keys and the shared secret are high-value secrets |
| The asker decides what a channel sees | repo work and hand-offs work in team channels | a careless Share can show content to people who can't read it |
| One app + Celery, prompts and evals in Langfuse | one thing to deploy; prompt edits without a deploy | Redis and Langfuse become hard dependencies; prompts and eval cases aren't in git |

## What I'd do differently in production
- **Identity:** per-user OAuth instead of admin impersonation; MCP servers as OAuth resource servers with Mattermost as IdP; people matched through SSO/SCIM, not usernames.
- **Plugin:** upstream the patch, plus a pre-post hook so made-up links are blocked, not flagged.
- **Platform:** an MCP gateway applying the denylist, audit and limits to third-party servers; a vault with per-service secrets; our own managed database (here it shares Postgres with the customer's); alerts on sync lag and crawl health.
- **Self-service:** approval for write capabilities, edit and delete for `/coworker`; opt-in channel indexing once the AI policy has an owner; per-team token budgets.
- **Agents that act on their own:** Glean-style independent agents with their own scoped identity, an allowlist of background writes and an inbox for blocked runs; real hand-off between coworkers; per-coworker approval policies (auto-approve low-risk writes).
- **Quality:** human labels to calibrate the LLM judge; a red-team set for the injection classifier, and a path for when it's down (today the call fails); evals gating CI.

**Known weak spots:** on `gpt-5.4-nano` the data-residency answer still opens with the stale "us-east" page although the tools list the newer source first (34/35 live evals); the judge is uncalibrated.
