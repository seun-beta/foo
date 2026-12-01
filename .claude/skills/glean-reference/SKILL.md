---
name: glean-reference
description: How Glean (enterprise search and agents) solves the problems this project faces (connector sync, deletes, identity mapping, permission mirroring and enforcement, knowledge graph, ranking signals, agent governance, MCP servers/host/gateway) and how we adapt each pattern for Foo Corp. Use when designing or building connectors, the index, ACLs, the org/ownership graph, ranking, coworker governance, or MCP tools, or when writing the "prior art / production" parts of the write-up.
---

# Glean as reference architecture

We model parts of the design on Glean (D-10). Researched from Glean's public docs and blog in Nov 2026; treat marketing claims as claims. Each section ends with **what we built**.

## 1. Connector sync: events are never trusted alone
Each connector runs several **kinds** of sync (docs: crawling-types, crawling-refresh-rates, crawling-deletion):
- **Content:** a one-time initial full sync, then webhooks where the source has them, **plus** periodic incremental crawls ("to detect changes, including changes missed by webhooks"), **plus** periodic full crawls. Examples: Slack has a webhook, a 3h incremental and a 28d full; Jira has a webhook, a 6h incremental and a 28d full.
- **Identity:** users, groups and memberships, synced separately (e.g. Google Drive identity every 1h).
- **Activity:** views, edits, shares, *deletions and permission changes*.
- **Deletes:** via webhook or API "within minutes to a few hours". Otherwise **"full crawl cleanup"** removes anything the source "no longer returns within the crawled scope". Missed deletes persist until then, and admins can *hide content* as an emergency lever.
- Per-connector admin settings: API calls per second, concurrency, exponential backoff, rate windows.
- Health: "Active does not guarantee that the latest crawl succeeded", so track the last *successful* run per sync type.

**What we built (D-11, D-57):** webhooks (Gitea, BookStack, Redmine) and a Mattermost websocket listener queue per-item Celery syncs; beat runs an incremental crawl every 3 h and a full crawl (with cleanup of anything no longer returned) every 28 d. A connector (`knowledge/connectors/base.py`) has `identity()`, `documents(since)` and `check(doc_id, username)`; identity syncs with each crawl. BookStack and Redmine webhooks never retry, so the incremental crawl catches what they miss.

## 2. Identity mapping and permissions: principals, not user lists
- **Identity mapping** "matches a source account to a Glean user so source permissions apply to the correct person." Permissions are modelled as "groups and memberships" in Glean's own identity schema.
- **Permission mirroring** (copy the source's access rules) is separate from **permission enforcement** (filter at query time for the current user).
- An admin-level **connector visibility** setting and **include/exclude rules** (by asset ID or container) sit *on top of* source permissions.
- Indexing API: each document has `allowedUsers`/groups, or `allowAnonymousAccess`. Users must be indexed before they're referenced.
- Connector modes: indexed, **live retrieval**, federated, hybrid.

**What we built (D-12, D-34):** documents store ACLs as **principals** (a channel, team, project, role, a user, or `public`), never expanded user lists; `knowledge.memberships` (person → principal) is filled by the identity sync, so a membership change is a row update, not a re-index. At query time: the requester's principals filter chunks, then each result is live re-checked in the source before it's returned (hybrid mode). The denylist (D-05) is Glean's exclude rules.

## 3. Knowledge graph
- Three pillars: **Content, People, Activity**. Stored as triplets, e.g. "(Engineer A, owns, Jira Ticket B)". **Edge properties:** "timestamps, access control, confidence scores, or provenance". Built algorithmically.
- Entity importance comes from evidence: presence in titles of key docs, frequent linking across popular resources, occurrence in top-shared files.
- Individual activity stays private to each user; collective insights use "privacy thresholds".

**What we built (D-13, D-33):** not a general graph. `knowledge.ownership_evidence` holds "team X owns entity Y" claims with their source document, weight (CODEOWNERS > README > Service Catalog, plus team channels and assignees), and age decay; claims combine by noisy-OR, and evidence is ACL-filtered for the requester. `knowledge.links` holds cross-document links. Answers `who_owns` and `route_request`, which fixes the planted ownership traps.

## 4. Ranking
- Glean says **hybrid search** (semantic + lexical) and uses activity ("a view, edit, or share") as a ranking signal. No formula is published.

**What we built (D-14, D-31, D-32):** vector and full-text results fused by RRF, then small nudges for freshness, staleness markers ("Last reviewed: 2024") and **chat disputes** (posts like "dc1 is gone" that link a doc); signals nudge but never bury. When sources disagree, `find_conflicts` **shows the conflict** rather than picking one.

## 5. Agents and governance
- Agent builder: no-code, natural language or templates, branching. Autonomous "auto mode" with 100+ actions. Third-party agents callable as tools.
- **Sharing controls:** who creators can share or publish agents to (individual, department, company). Assistant **routes** questions to specialised agents by admin rules.
- Actions "verified against their original scope" (alignment models). Department moderators, action-level controls. 2026: Debug & Trace views (GA), **Content Triggers** and **Agent Access Policies** (beta), scheduled-trigger security, a sandbox for code execution.

**What we built (D-15, D-42, D-71, D-77, D-78, D-84):** a front-door `@assistant` that names a specialist coworker by its `routing` line (Glean's Assistant routing, as a suggestion); a coworker = YAML template (instructions prompt, tools, scope, channels, routing), provisioned through the plugin API; teams make one with `/coworker` and tick which writes it may do; owners can pause it (Glean's emergency stop). Writes run with the asker's access and ask first, like Glean's interactive write actions; PRs are drafts (like Code Writer). Every tool call is checked against the coworker's scope and audited; each turn is one Langfuse trace. Not built: independent agents (own identity, background writes, D-83), publish-approval for sharing across teams.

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

**What we built (D-16, D-17, D-19, D-36):**
- The **Mattermost Agents plugin is our MCP host** (see `mattermost-agents`): tool allowlists per agent and per-tool approval, much like Glean's host.
- Our servers: `foo-knowledge` (search, conflicts, documents, ownership, routing, `find_coworker`), `foo-redmine` (tickets), `foo-gitea` (files, PRs, draft PRs, comments) and `foo-bookstack` (page edits): thin write servers of ours with one guard. Templates grant specific tools, not "all tools".
- Every call is checked **as the requesting user**: live checks use Gitea `Sudo`, Redmine `X-Redmine-Switch-User`, Mattermost membership and BookStack roles.
- Production: OAuth 2.1 + PKCE per user instead of the shared-secret header, and a gateway for third-party servers (Salesforce, NetSuite and Workday appear in Foo's chat).

## Where we deliberately differ
- Glean is search-first, with agents added. Ours is **team-owned coworkers living in Mattermost channels**, with search as a tool.
- Glean's answers are private to one user. Ours are often posted in channels: the requester decides what a channel sees with the plugin's Share / Keep private (D-91; we first had an automatic audience rule, D-18).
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
