---
name: foo-env
description: Start, reset, log into and query the local Foo Corp stack (Mattermost, Gitea, BookStack, Redmine). Use whenever you need to call any of the four services' APIs, act as an admin or a normal employee, check service health, snapshot the data, or recover after a `docker compose down -v` reset.
---

# Foo Corp local environment

All services bind to localhost. Compose project name is **`takehome`** (containers are `takehome-<svc>-1`), set by `name: takehome` in `docker-compose.yml`. Before that was there, a plain `docker compose up` from this directory (named `working`) started a **second stack** as project `working` beside the real one (2026-11-29; removed with `docker compose -p working down -v`, which only touches that project's new volumes).

| Service | Web / API root | Admin | API auth used by scripts |
|---|---|---|---|
| Mattermost 12.1 | http://localhost:8065 · `/api/v4` | `admin` / `Foo-Admin-2026!` | `POST /users/login` → `Token` header → `Bearer` |
| Gitea 1.27.3 | http://localhost:3000 · `/api/v1` | `foo-admin` / `Foo-Admin-2026!` | HTTP Basic |
| BookStack v26.09 | http://localhost:6875 · `/api` | `admin@foo.example` / `Foo-Admin-2026!` | `Token <id>:<secret>` from `FOO_BOOKSTACK_TOKEN_ID`/`_SECRET` in `.env` |
| Redmine 7.0.3 | http://localhost:3080 (append `.json`) | `admin` / `Foo-Admin-2026!` | HTTP Basic (REST API is enabled) |

Every employee: `<first>.<last>` / `Foo-User-2026!` (BookStack login is the email `<user>@foo.example`).

## Commands

```sh
docker compose -p takehome up -d --wait      # start (first start restores ./seed, <1 min)
docker compose -p takehome down -v           # FULL RESET: wipes all data (then re-run bookstack_token.sh). Confirm with the user.
for u in 8065/api/v4/system/ping 3000/api/healthz 6875/login 3080/; do
  echo "$u $(curl -s -o /dev/null -w '%{http_code}' http://localhost:$u)"; done   # health
```

Scripts in `scripts/` (stdlib Python, run from project root):

- `foo_api.py <mm|gitea|bookstack|redmine> <METHOD> <path> [json] [--as user]`: authenticated call; `--as lee.kowalski` acts as a normal employee (not BookStack). Importable: `from foo_api import call`.
- `snapshot.py`: read-only dump of all content to `.local/snapshot/{posts,pages,issues,repos}.jsonl` (~20s). Grep these before hitting the APIs repeatedly.
- `bookstack_token.sh [name]`: mints an admin BookStack API token through the web UI and writes it into `.env` (`FOO_BOOKSTACK_TOKEN_ID`/`_SECRET`, replacing the old ones). **State-changing**; only needed after a reset or if the token is missing.

`.env` (every secret, D-70) and `.local/` (snapshots, the embedding cache) are gitignored. Never commit them.

## Gotchas

- **Mattermost bot accounts and personal access tokens are DISABLED** (`ServiceSettings.EnableBotAccountCreation=false`, `EnableUserAccessTokens=false`). The Agents plugin doesn't need them (it creates agent bots itself).
- **Outbound calls from Mattermost to internal hosts** (MCP servers, webhooks) need the host in `ServiceSettings.AllowedUntrustedInternalConnections`. Set to `app` (our app's Compose service name) on 2026-11-29 (D-68; was `host.docker.internal` from D-19); a `down -v` reset loses it. Set it with `foo_api.py mm PUT /config/patch '{"ServiceSettings":{"AllowedUntrustedInternalConnections":"app"}}'`. Changing it is a security setting: the auto-mode permission check stops it until the user approves.
- Versions were upgraded on 2026-11-28 (D-20) by editing `docker-compose.yml` directly: Mattermost 12.1.0, Gitea 1.27.3, Redmine 7.0.3; BookStack unchanged. The seed restores and migrates cleanly on these versions.
- The Mattermost **Agents plugin** (`mattermost-ai`) **v2.9.0** is active on an auto-applied **Entry** licence (behaves as Enterprise), as **our patched build `2.9.0+foo.1`** (D-27), configured with an OpenAI service and the D-19 probe agent. A `down -v` reset wipes all of that: re-run `plugin-patch/build.sh && plugin-patch/install.sh`, then reconfigure. See the `mattermost-agents` skill.
- Mattermost can act as an **OAuth provider** (`EnableOAuthServiceProvider=true`).
- The Mattermost image has **no shell or curl** (`docker exec ... sh` fails), but `docker exec takehome-mattermost-1 mmctl --local ...` works (local mode, full admin, used for protected settings like `PluginSettings.EnableUploads`). `docker cp` in and out works too.
- Pagination differs: Mattermost `?page=&per_page=200` (0-based); Gitea `?page=&limit=50` (1-based); BookStack `?count=&offset=`; Redmine `?limit=100&offset=`. Redmine hides closed issues unless `status_id=*`.
- `foo_api.py` logs in to Mattermost on every process start, so each call from the CLI creates a session. Import `call` in one process for bulk work.
- Gitea accounts exist **only for engineers** (~1.5k of 3k users). Non-engineers get `401 user does not exist`, so treat that as "no access", not an error.
- **Acting as a user with admin credentials** (verified): Gitea header `Sudo: <login>` with admin basic auth; Redmine `X-Redmine-API-Key: <admin key>` + `X-Redmine-Switch-User: <login>` (admin key: `select t.value from tokens t join users u on u.id=t.user_id where u.login='admin' and t.action='api'` in the redmine DB). Mattermost and BookStack have no equivalent: check channel membership or roles through the API instead.
- Containers reach the host at `host.docker.internal`; our own app is a Compose service, reached as `app:8790` (D-68). Mattermost has a healthcheck since round 4: `mmctl --local system status`.
- Webhook support: Gitea and BookStack have native webhooks. BookStack makes **one attempt, no retry** and records `last_error`/`last_errored_at` on the `webhooks` row. Gitea logs deliveries in `hook_task`.
- **Redmine 7 webhooks** (read from source in `app/models/webhook.rb`, `lib/redmine/acts/webhookable.rb`):
  - Models: issue, news, time_entry, version, wiki_page. Each sends `created`, `updated` **and `deleted`**.
  - Payload: `{type: "issue.updated", timestamp, data: {issue: <API show JSON rendered as the hook's user>, journal: {...}}}`. Comments arrive as the `journal` on `issue.updated`.
  - Signature: `X-Redmine-Signature-256: sha256=<HMAC-SHA256 hex of body>` (GitHub-style).
  - **No retries and no delivery log.** Failures are only logged as a warning.
  - Sent through ActiveJob with the default in-process `:async` adapter, so queued deliveries are lost on restart.
  - A hook belongs to a **user plus an explicit project list**. It fires only if that user can see the object and has the `use_webhooks` permission, so **new projects must be added to the hook**.
  - Global setting `webhooks_enabled` defaults to 0; enable it under Admin → Settings → Integration.
  - Not covered: memberships, projects, users (the identity crawl handles those).
  - The SSRF validator blocks loopback, link-local, 0.0.0.0 and multicast, plus `webhook_blocklist`. `host.docker.internal` (0.250.250.254) and Compose service IPs (private ranges) are allowed, but **the host is resolved when the hook is saved**: a name with no running container gives "URL is invalid".
- **Our sync webhooks (WS-6, D-57), registered 2026-11-28** by `scripts/register_webhooks.py` (idempotent; `--remove` takes them out and turns Redmine's `webhooks_enabled` back off): a Gitea org hook on `foo`, a BookStack webhook `foo-coworkers-sync`, a Redmine hook of `admin` over every non-denylisted project, all to `http://host.docker.internal:8800/hooks/<source>`. All three deliver to `host.docker.internal` as configured (Gitea's default `ALLOWED_HOST_LIST` lets it through; `AllowedUntrustedInternalConnections` in Mattermost was **not** changed: Mattermost needs no hook). Since D-68 they point at `http://app:8790/hooks/<source>` (re-registered 2026-11-29 by the `register` Compose step; the script finds old hooks by path).
  - BookStack and Redmine have **no webhook API**: the script logs in to their web UIs (CSRF token from the form page, then POST; Redmine's delete form token comes from `/webhooks/<id>/edit`). Redmine's `/webhooks` answers 403 while `webhooks_enabled` is off. BookStack webhooks are not signed, so the secret is a `?token=` in the URL.
  - BookStack payload: `{event, url, related_item: {id, type: page|chapter|book, book_id, ...}}`; `permissions_update` carries the entity whose permissions changed. Gitea sends `X-Gitea-Event` and `X-Gitea-Signature` (hex HMAC-SHA256).
  - A new Redmine project is only covered after re-running the script (the hook has an explicit project list).
- **Mattermost websocket (verified 2026-11-28):** a system admin's websocket gets `posted` and other channel events **only for channels the admin is a member of**, not for every channel. A thread root's `update_at` is bumped when a reply is added, edited or deleted; `GET /posts/{id}` of a deleted post is 404 (`?include_deleted=true` shows it).
- **APIs the crawler uses (verified):** Mattermost sysadmin `GET /channels` lists every public and private channel (no DMs); `GET /users?in_team=<id>&active=true` pages 3k users in ~0.2s. BookStack `GET /content-permissions/{book|chapter|page}/{id}` returns role entries plus `fallback_permissions.inheriting`; `GET /roles/{id}` includes its users (id, name, slug, no email: map ids through `/users`). Gitea `GET /repos/{o}/{r}/commits?path=<file>&limit=1` gives a file's last commit; `/raw/{path}` returns text, not JSON. Redmine `updated_on=>=<ISO>` filters issues for incremental crawls (add `status_id=*`).
- DB access for debugging (read-only please): Postgres `docker exec takehome-postgres-1 psql -U mmuser -d <mattermost|gitea|redmine>`; MariaDB `docker exec takehome-wiki-db-1 mariadb -ubookstack -pbookstackpass bookstack`.
- Mattermost 12.1 is `linux/amd64` only (Rosetta on Apple Silicon); it's healthy about 30s after start.

For what's *in* the data (teams, channels, traps, restricted resources), use the `foo-data-map` skill. For the Agents plugin, use `mattermost-agents`.
