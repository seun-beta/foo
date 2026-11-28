---
name: glean-reference
description: How Glean (enterprise search and agents) solves the problems this project faces (connector sync, deletes, identity mapping, permission mirroring and enforcement, knowledge graph, ranking signals, agent governance, MCP servers/host/gateway) and how we adapt each pattern for Foo Corp. Use when designing or building connectors, the index, ACLs, the org/ownership graph, ranking, coworker governance, or MCP tools, or when writing the "prior art / production" parts of the write-up.
---

# Glean as reference architecture

We're deliberately modelling parts of the design on Glean (user decision, 2026-11-28). Researched from Glean's public docs and blog in Nov 2026. Blogs are 2022 and 2025 and may be stale; the docs pages were updated Sep to Nov 2026. Treat marketing claims as claims.

## 1. Connector sync: events are never trusted alone
Each connector runs several **kinds** of sync (docs: crawling-types, crawling-refresh-rates, crawling-deletion):
- **Content:** a one-time initial full sync, then webhooks where the source has them, **plus** periodic incremental crawls ("to detect changes, including changes missed by webhooks"), **plus** periodic full crawls. Examples: Slack has a webhook, a 3h incremental and a 28d full; Jira has a webhook, a 6h incremental and a 28d full.
- **Identity:** users, groups and memberships, synced separately (e.g. Google Drive identity every 1h).
- **Activity:** views, edits, shares, *deletions and permission changes*.
- **Deletes:** via webhook or API "within minutes to a few hours". Otherwise **"full crawl cleanup"** removes anything the source "no longer returns within the crawled scope". Missed deletes persist until then, and admins can *hide content* as an emergency lever.
- Per-connector admin settings: API calls per second, concurrency, exponential backoff, rate windows.
- Health: "Active does not guarantee that the latest crawl succeeded", so track the last *successful* run per sync type.

**For us (D-11, Accepted):** we copy this. Each connector implements `events`, `incremental(since)`, `full_scan()` and `identity_sync()`. Default cadences are Glean's: Mattermost 3h, Redmine 6h, Gitea and BookStack 3h incremental; full every 28d; identity every 1h. Shorter for the demo. BookStack and Redmine webhooks never retry, so the incremental crawl is what catches missed events.

## 2. Identity mapping and permissions: principals, not user lists
- **Identity mapping** "matches a source account to a Glean user so source permissions apply to the correct person." Permissions are modelled as "groups and memberships" in Glean's own identity schema.
- **Permission mirroring** (copy the source's access rules) is separate from **permission enforcement** (filter at query time for the current user).
- An admin-level **connector visibility** setting and **include/exclude rules** (by asset ID or container) sit *on top of* source permissions.
- Indexing API: each document has `allowedUsers`/groups, or `allowAnonymousAccess`. Users must be indexed before they're referenced.
- Connector modes: indexed, **live retrieval**, federated, hybrid.

**For us (D-12, Accepted):** documents store ACLs as **principals** (`mm:channel:<id>`, `gitea:team:<id>`, `redmine:project:<id>`, `bookstack:role:<id>`, `user:<person_id>`, or `public`), never expanded user lists. A separate `memberships` table (person → principals) is filled by the identity sync. Then a membership change is a cheap row update, not re-indexing thousands of chunks. At query time: expand the requester's principals → filter chunks → live re-check before citing (hybrid mode). Our restricted denylist (D-05) is Glean's exclude rules.

## 3. Knowledge graph
- Three pillars: **Content, People, Activity**. Stored as triplets, e.g. "(Engineer A, owns, Jira Ticket B)". **Edge properties:** "timestamps, access control, confidence scores, or provenance". Built algorithmically.
- Entity importance comes from evidence: presence in titles of key docs, frequent linking across popular resources, occurrence in top-shared files.
- Individual activity stays private to each user; collective insights use "privacy thresholds".

**For us (D-13, Accepted):** a small graph in Postgres (`entities`, `edges`).
- Entities: Person, Team, Service, Repo, Channel, Doc, Ticket, Customer, Vendor.
- Edges with provenance and confidence: `owns` (CODEOWNERS 0.9 > README 0.6 > Service Catalog 0.4, decaying with age), `member_of`, `assigned_to`, `authored`, `edited`, `links_to` (chat links tickets, wiki and PRs explicitly), `mentions`.
- Answers "who owns X", "who knows about X" (recent authors, assignees, repliers) and "route this stuck approval to an active person". This is the fix for the planted ownership traps.

## 4. Ranking
- Glean says **hybrid search** (semantic + lexical) and uses activity ("a view, edit, or share") as a ranking signal. No formula is published.

**For us (D-14):** score = hybrid relevance, plus authority (source type, owner confidence), plus freshness (`updated_at`, "last reviewed" markers), plus activity (links, replies, citations). Add a **negative staleness signal from chat**: messages like "that runbook is from 2024" or "dc1 is gone" that link a doc. When top results disagree, the coworker **shows the conflict** rather than picking one.

## 5. Agents and governance
- Agent builder: no-code, natural language or templates, branching. Autonomous "auto mode" with 100+ actions. Third-party agents callable as tools.
- **Sharing controls:** who creators can share or publish agents to (individual, department, company). Assistant **routes** questions to specialised agents by admin rules.
- Actions "verified against their original scope" (alignment models). Department moderators, action-level controls. 2026: Debug & Trace views (GA), **Content Triggers** and **Agent Access Policies** (beta), scheduled-trigger security, a sandbox for code execution.

**For us (D-15):** a coworker = template + instructions + tools + scope + triggers (mention, schedule, content event) + autonomy. Channel admins create one for their team. Publishing it to other teams needs approval. Before every tool call, check it's within the coworker's scope. Write actions need approval (D-06). Each run has a trace (prompt, retrieved docs, tool calls) viewable by the owner.

## 6. MCP: Glean is both an MCP server and an MCP host
**As a server:** a managed remote MCP server exposing permission-aware tools: `search`, `chat`, `read_document`, `code_search`, `employee_search`, `user_activity`, `memory`, `web_search`, `knowledge_graph_query`/`_schema`, `data_analysis`, `run_tool`.
- Admins create **multiple servers**, one per persona (`https://<backend>/mcp/engineering`, `/mcp/sales`). The docs warn against one server with every tool enabled.
- An agent can be added to a server **as a tool**, so any MCP host can call it.
- Transport is streamable HTTP/SSE. stdio is "development-only" ("full local privileges, no centralized controls").
- Auth, in order of preference: OAuth 2.1 auth-code + PKCE (DCR or static clients), IdP OAuth, then user-scoped API tokens with the `MCP` scope. Access tokens last 7 days, refresh tokens 180 days, revocation checked every 10 minutes.
- **"Executes MCP tool calls as that specific user."** ACLs are enforced on every call. Read and write tools are scoped separately.
- Audit: activity logs filterable by server, tool, user and date; an insights dashboard; admin audit log of config changes.
**As a host:** connects third-party remote MCP servers (spec 2025-06-18; SSE or streaming HTTP).
- Auth: per-user OAuth ("each user must authorize the tool"), or shared API key / client credentials for machine-to-machine.
- Admins allowlist servers, and enable each tool separately for Assistant and for Agents, restricted to certain creators or groups. Only "registered and centrally managed" servers are allowed.
- Write approval per server: "Require Glean approval" (the default), "ask when the host supports it" (MCP elicitation), or "never ask".
- "Treats all MCP tools as untrusted endpoints": scans inputs and outputs for prompt injection and hidden instructions, and runs agent alignment checks.
**MCP Gateway:** proxies external MCP servers (Atlassian, GitHub, Slack) and custom tools behind the same `/mcp/{path}` endpoint. It holds downstream credentials, prompts the user to authorize when needed, and can limit access by department, role or data sensitivity. The problem it solves: "MCP servers are appearing inside organizations faster than IT can track them."

**For us (D-16, D-17, D-19):**
- The **Mattermost Agents plugin is our MCP host** (D-19; see the `mattermost-agents` skill). It already does per-user OAuth to MCP servers, allowlists tools per agent, and has per-tool write approval, much like Glean's host.
- Servers: **`foo-knowledge` (ours)**; Mattermost = the plugin's embedded server; Redmine = reuse candidate `jztan/redmine-mcp-server`; Gitea = `gitea-mcp` if it takes a per-user token; BookStack = ours.
- A coworker's template picks **toolsets** (persona servers), not "all tools".
- Every call runs **as the requesting user**: Gitea `Sudo: <login>` header, Redmine `X-Redmine-Switch-User: <login>` with the admin API key (both verified working), Mattermost by membership check, BookStack by role mapping.
- Bonus: employees can use `foo-knowledge` from Claude or other MCP hosts too.
- Production: OAuth 2.1 + PKCE per user, and a gateway for third-party servers (Salesforce, NetSuite and Workday all appear in Foo's chat).

## Where we deliberately differ
- Glean is search-first, with agents added. Ours is **team-owned coworkers living in Mattermost channels**, with search as a tool.
- Glean's answers are private to one user. Ours are often posted in channels, so we add the **audience rule** (D-18).
- No browser extension, no view tracking, no LLM-built personal graph (out of scope).
- Data is tiny, so we can afford nightly full cleanup and live permission re-checks on every citation.

## Sources
- https://docs.glean.com/connectors/crawling-types · /crawling-refresh-rates · /crawling-deletion · /key-terms
- https://docs.glean.com/security/knowledge-graph
- https://glean.com/blog/knowledge-graph-agentic-engine (Jun 2025)
- https://www.glean.com/blog/using-our-identity-schema-to-deliver-personalized-permissions-aware-results (Aug 2022)
- https://developers.glean.com/api-info/indexing/documents/permissions
- https://www.glean.com/blog/glean-agents-nov-drop-2025 · https://www.glean.com/blog/glean-agents-go-2026
- MCP: https://docs.glean.com/administration/platform/mcp/about · /security · /create-mcp-servers · /mcp-gateway · /elicitations · https://docs.glean.com/administration/tools/connect-remote-mcp-servers-to-glean · https://www.glean.com/blog/mcp-mar-drop-2026
- Not yet read: https://docs.glean.com/security/agents/background-agents, https://docs.glean.com/security/agent-sandbox-ptc
