# Agentic coworkers for Foo Corp: one page

**What it is.** Any team can set up Mattermost bots that answer from chat, code, wiki and tickets *and do work there* (file tickets, fix wiki pages, open draft PRs). They never show anyone what that person couldn't open, and never change what that person couldn't change. Details are in [DESIGN.md](DESIGN.md).

## Shape
- **One front door, `@assistant`, everywhere.** It answers, and hands actions to the right team coworker in the same thread.
- **`/coworker`:** any team makes its own in a minute, from Blank or a template, and **ticks what it may do**. Writes are off by default. The owner can pause it.
- **One write contract:** an Accept card with the exact change → runs as the asker → runs once → the reply links the result → undo in the source.

## Architecture
- **The Mattermost Agents plugin** runs the bots, the LLM loop and Accept/Reject, plus **our patch**: channel context to tools, hand-off, follow-ups, trace I/O.
- **4 MCP servers** (knowledge, Redmine, Gitea, BookStack) in one FastAPI app. **Every call goes through one guard:** trusted context → coworker → limits → denylist → scope ∩ asker → live check → screening → audit.
- **Our own index** (Postgres + pgvector, hybrid search, local embeddings) stores permissions, ownership evidence and staleness. Webhooks and the websocket feed Celery, so updates land in seconds; crawls are the safety net.
- **Langfuse** holds prompts, one trace per question, and eval experiments.

## Key decisions
1. **Reuse the plugin** instead of writing a bot, and **patch it** rather than trust the model with the channel.
2. **Access = coworker scope ∩ asker's rights**, re-checked live. In channels, the asker chooses Share or Keep private.
3. **Act as the asker:** Gitea `Sudo`, Redmine switch-user. BookStack gets our own rights check, then the admin token.
4. **Code enforces, AI detects.** Permissions, approvals and limits are code; the injection classifier is a second layer.
5. **Evidence, not one truth:** weighted, decaying ownership; conflicts are shown with dates, not settled silently.
6. **An admin-owned denylist** on top of source permissions (payroll, HR, security, exec).
7. **Nothing scheduled:** no unattended writes.

## Trade-offs I'd call out
- **Plugin over own bot:** got most of the chat layer free; gave up control of the loop and per-coworker approval.
- **Plugin patch:** rules enforced in code; a fork to rebuild every release.
- **Admin impersonation + unsigned header:** real per-user permissions with no OAuth setup; the admin keys and shared secret are the crown jewels.
- **Own index over live search:** conflicts and staleness become visible; costs a copy of everyone's data and sync drift.
- **Accept on every write:** safe and measurable; adds friction for busy desks.
- **Asker decides what a channel sees:** team channels work; a careless Share can over-share.

## Production changes
- Per-user OAuth everywhere, with MCP servers as OAuth resource servers; SSO/SCIM for identity.
- Upstream the patch, plus a pre-post hook that blocks made-up links.
- An MCP gateway for third-party servers; a vault; our own managed database; alerts on sync and crawl health.
- Approval for write capabilities, edit and delete in `/coworker`, per-team budgets, per-coworker auto-approve.
- Independent (scheduled) agents with their own scoped identity.
- Evals in git and gating CI, a calibrated judge, and a red-team set for injection.

**Weak spots:** small models sometimes lead with the stale source anyway; the judge is uncalibrated. Evals: offline 32/33, live 47/48 (coworkers on `gpt-5.4-mini`).
