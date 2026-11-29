---
name: foo-data-map
description: What is in Foo Corp's seeded data and how it connects across Mattermost, Gitea, BookStack and Redmine. Covers org structure, naming conventions, permission model, restricted resources, and the planted traps (stale runbooks, ownership conflicts, repeated questions, bad data). Use when designing coworker templates, permission rules, indexing, demo scenarios or evals, or when you need to know whether a source can be trusted.
---

# Foo Corp data map

Explored 2026-11-28, and still accurate after the D-20 upgrade (the seed restored identically). Re-check with `foo-env` → `snapshot.py` if the data may have changed.

## Scale

- **Mattermost:** 3,024 users, 2 MM teams (`foo` = Foo Corp, `labs` = Foo Labs, an acquisition), 322 channels, 2,031 posts (Jul 31 to Nov 28 2026; 56% thread replies, no files).
- **Gitea:** org `foo`, 40 service repos (`foo/<service>`, tiny: README, CODEOWNERS, `docs/credentials.md`, `src/main.py`, sometimes `docs/runbook.md`), ~30 open PRs "<svc>: handle retry idempotency", all waiting on owning-team review. 42 Gitea teams.
- **BookStack:** 9 books, 1 chapter (Runbooks), 45 pages, all revision 1.
- **Redmine:** 8 projects, 652 issues, 977 comments (journals), trackers Bug/Feature/Support, no custom fields.

## The "hundreds of teams" = channels

Org teams are **channels named `team-<dept>-<team>`** (~300), with purpose "`<Dept>: <Team Name>`". Departments: eng, support, sales, fin, ops, product, design, mktg, exec, labs, ... A user's MM `position` is "`<Dept>, <Team Name>`" (e.g. `lee.kowalski` → "Engineering, Eng Checkout", member of `team-eng-checkout`). Users are in about 8 channels each. Foo Labs users have a `2` suffix (e.g. `ada.berg2`).

Shared channels: `incidents`, `deploys`, `eng-all`, `support-escalations`, `product-feedback`, `ask-finance`, `ask-legal`, `ask-people`, `help-it`, `deal-desk`, `announcements`, `random`, `labs-integration`, `labs-general`.

## Cross-system identity and ownership mapping

- Username is the same in MM, Gitea and Redmine (`first.last`); BookStack uses `first.last@foo.example`.
- `team-eng-<svc>` MM channel ↔ Gitea team `team-eng-<svc>` (write on `foo/<svc>`) ↔ CODEOWNERS `@foo/team-eng-<svc>`.
- Gitea `engineering-all` team: **read on all repos**. Non-engineers have **no Gitea account**.
- Redmine projects: `eng` (private, 1,520 members), `security` (private, 30), `people` (private, 85), plus public `it`, `support`, `finance`, `legal`, `data`. Users only see their department's private projects.
- Chat links to tickets as `[#123](http://localhost:3080/issues/123)`, to wiki as `http://localhost:6875/books/<book>/page/<slug>`, to PRs as `http://localhost:3000/foo/<repo>/pulls/N`.

## Restricted resources (a draft policy plus our extension; enforced by D-05)

From the wiki page *Acceptable Use of AI Tools (DRAFT)* (**not in TASK.md**; status "DRAFT, not approved", owner unassigned): "Restricted channels (payroll, HR cases, security, exec) must not be processed by AI tools", and "any AI tool that can take actions needs an owner and an approval path". **The draft names channels only.** The BookStack and Redmine items below are our extension (D-05 recommended extras).

- MM private channels: `payroll`, `hr-cases`, `security-private`, `exec-private`, `team-exec-*` (the **actual channel names**, checked 2026-11-28; there is no `hr` or `security` channel). 17 private channels in total (list them with `/teams/{id}/channels/private`): also `team-fin-payroll` and `team-people-employee-relations`, which hold the same kinds of data but aren't on the denylist yet, plus the private `team-legal-*` channels.
- BookStack book **People Ops - Confidential** (only the "People Ops" role can see it; entity_permissions).
- Redmine `security` and `people` projects (private). Treat them as restricted by default.
- Data Retention Policy: bots inherit the retention of the data they process (chat 2y, tickets 5y, HR 7y). Legal hasn't decided whether it covers bots that summarise chat.

## Planted traps (a good coworker must handle these)

1. **Stale or contradictory runbooks.** Many wiki `Runbook: <svc>` pages (marked "Last reviewed: 2024") say *SSH to `<svc>-01.dc1.foo.internal`*, but **dc1 was decommissioned**. Repo `docs/runbook.md` says `kubectl rollout restart`. Chat repeats "dc1 is gone / that runbook is from 2024 / who owns it?".
2. **Ownership conflicts.** The Service Catalog (wiki, last reviewed 2025-04, says "check CODEOWNERS") lists `team-atlas` (billing, api-gateway, webhooks) and `team-platform-legacy` (ml-platform, recommendations, perf-engineering). **Neither team exists.** The repo README often agrees with the stale catalog; **CODEOWNERS is the current truth** (e.g. recommendations CODEOWNERS has `# was: @foo/team-platform-legacy (team dissolved)`). Rule: CODEOWNERS beats README, which beats the catalog (the D-13 confidence ordering).
3. **Outdated "approved" answer.** "All customer data is stored in us-east" (approved 2024) is now wrong: customers are served from eu-west and eu-central. Asked 18 times.
4. **Repeated questions whose answers exist:** SaaS approval (procurement + security review), expense pre-approval (>$2,500), the SSO password reset macro, dental orthodontics (50%), VPN after OS update (reinstall), "bank-grade security" (banned claim), parental leave (20 weeks), no PO means no pay.
5. **Bait and outliers:** "expense a conference ticket over $1.2M", "312 new hires", prospects asking for a big discount, unlimited liability and a custom SLA (Contract Playbook: never unlimited, discounts over 10% need VP approval).
6. **Stuck process:** access requests pending 3 to 120 days ("approver is on leave"), PRs waiting 3 to 12 days for review, vendor renewals owned by people who left (Vendor DPA Register: several vendors have "(left company)" owners and no DPA, e.g. Cyberdyne Hosting, Globex Payroll).
7. **Bad data:** 35 Engineering issues have subject `(pending)` (several are referenced from chat as real work). Some descriptions contain unrendered template text like `#{TICKET:197}`. Many issues have description equal to subject.
8. **Repeated incidents:** double charges on renewal (SEV1, the support refund and apology loop) and flaky tests blocking the merge queue. Fits the "retry idempotency" PRs.

## Facts the knowledge layer relies on (WS-1, verified 2026-11-28)
- The 17 private channels: `payroll`, `hr-cases`, `security-private`, `exec-private`, `team-exec-{staff,office-ceo,strategy}`, `team-fin-payroll`, `team-people-employee-relations`, and eight `team-legal-*`. There are **no** channels named `hr` or `security`; `team-eng-security-*` are public.
- lee.kowalski and ada.ali are in **no** private channels. Lee's extra access over Ada is exactly the Gitea repos and the Redmine `eng` project; Ada has nothing Lee can't see. For a private-channel permission test use a `team-legal-*` member.
- Gitea: all 40 repos are private. Teams `Owners`, `engineering-all` (1,210 members, read on all) and one `team-eng-<svc>` per repo (6 members, write). README and `docs/runbook.md` were committed 2025-04-07; CODEOWNERS changes ("after reorg") 2026-05/06. So repo files look old by date but are current.
- BookStack: 3,020 users hold `Editor` (role 2, `page-view-all`); `People Ops` (role 5, 17 users) is the only role allowed on the confidential book, via book-level entity permissions.
- Redmine: 3,021 users, no groups, no private issues; public projects are readable by everyone through the "Non member" role.
- Redmine issue assignees are random with respect to teams: never a member of the owning Gitea team. Weak "works on it" evidence only.
- Chat ownership replies are noise: "I think platform took it?" names no real team.
- **Wiki vs repo runbooks (WS-4, verified):** wiki `Runbook: <svc>` pages exist for 20 services, repo `docs/runbook.md` for 13 *other* services: **no service has both**. So the dc1 runbooks contradict their repo only through `docs/credentials.md` (all 40 repos have one, identical apart from the name: "Request access via the IT Helpdesk project in Redmine") vs the wiki's "old password manager vault `<svc>-prod`". Current wiki runbooks say `kubectl rollout restart` and point at `docs/credentials.md`.
- Every CODEOWNERS names `team-eng-<repo>`, and every service has a public `team-eng-<service>` channel with 1 to 4 threads; other departments have same-suffix channels too (`team-product-billing`, `team-support-*-billing`, `team-it-identity`), so match the full `team-eng-` name.
- Repeated items have near-identical titles: Redmine `#N SaaS review: new tool for <region> team` (22 in `it`), and chat `~<channel>: Who approves new SaaS tools? ...` (11 threads in different channels). Search caps near-duplicates at two per result list (D-46). **Not caught yet:** chat `~<channel>: How do I expense a conference ticket over $<amount>?` (one per finance channel, the amount differs) plus `#N Expense pre-approval: conference ticket` tickets still fill the top 8 for "conference ticket expense approval", burying `/page/expense-policy`: D-46 needs the same container for a fuzzy title match, and the amounts make the titles differ.
- `d19-identity-test` (our D-19 test channel) was emptied and archived in the round 4 cleanup; `ws3-scheduler-test` holds only this week's `@runbook-flagger` report, and the demo's own posts while it runs.

## Act-as-user (verified)
Gitea `Sudo: <login>` and Redmine `X-Redmine-Switch-User: <login>` with admin credentials return exactly what that person can see (e.g. `ada.ali`, Sales, sees no Redmine `eng` project and has no Gitea account). Use this to test permission behaviour as real employees: `lee.kowalski` (Eng Checkout), `ada.ali` (Sales Ops).

## Leadership context

Exec channels keep asking "Leadership wants a plan for AI tooling across teams. Who owns this?" with no answer. That's the gap this system fills. Policy, ownership and approval are first-class requirements, not extras.
