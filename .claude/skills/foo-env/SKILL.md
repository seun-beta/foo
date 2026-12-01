---
name: foo-env
description: Start, reset, log into and query the local Foo Corp stack (Mattermost, Gitea, BookStack, Redmine). Use whenever you need to call any of the four services' APIs, act as an admin or a normal employee, check service health, snapshot the data, or recover after a `docker compose down -v` reset.
---

# Foo Corp local environment

Compose project **`takehome`** (containers `takehome-<svc>-1`). Everything binds to localhost.

| Service | Web / API root | Admin | API auth |
|---|---|---|---|
| Mattermost 12.1 | http://localhost:8065 · `/api/v4` | `admin` | `POST /users/login` → `Token` header → `Bearer` |
| Gitea 1.27.3 | http://localhost:3000 · `/api/v1` | `foo-admin` | HTTP Basic |
| BookStack v26.09 | http://localhost:6875 · `/api` | `admin@foo.example` | `Token <id>:<secret>` (`FOO_BOOKSTACK_TOKEN_ID`/`_SECRET`) |
| Redmine 7.0.3 | http://localhost:3080 (append `.json`) | `admin` | HTTP Basic, or `X-Redmine-API-Key` |

Admins' password: `Foo-Admin-2026!` (`FOO_ADMIN_PASSWORD` in `.env`). Every employee: `<first>.<last>` / `Foo-User-2026!` (`FOO_MM_USER_PASSWORD`). BookStack logins are `<user>@foo.example`.

## Commands
```sh
docker compose -p takehome up -d --wait      # start (first start restores ./seed)
docker compose -p takehome down -v           # FULL RESET to ./seed; fine without asking. Ask before wiping Langfuse's volumes.
for u in 8065/api/v4/system/ping 3000/api/healthz 6875/login 3080/; do
  echo "$u $(curl -s -o /dev/null -w '%{http_code}' http://localhost:$u)"; done   # health
```
Helpers in `.claude/skills/foo-env/scripts/` (stdlib Python, run from the project root):
- `foo_api.py <mm|gitea|bookstack|redmine> <METHOD> <path> [json] [--as user]`: authenticated call; `--as lee.kowalski` acts as an employee (not BookStack). Importable: `sys.path.insert(0, ".claude/skills/foo-env/scripts"); from foo_api import call` (each CLI run logs in to Mattermost again, so import it for bulk work).
- `snapshot.py`: read-only dump to `.local/snapshot/{posts,pages,issues,repos}.jsonl` (~20 s). Grep these before hitting the APIs.
- `bookstack_token.sh [name]`: mints a BookStack admin API token through the web UI and writes it into `.env`. State-changing; only after a reset.

## After a re-seed or `down -v`
1. `bookstack_token.sh`; insert the `.env` Redmine admin API key into Redmine's `tokens` table (`insert into tokens (user_id, action, value, created_on, updated_on) select id, 'api', '<key>', now(), now() from users where login = 'admin'`).
2. Mattermost `ServiceSettings.AllowedUntrustedInternalConnections = "app"`: `foo_api.py mm PUT /config/patch '{"ServiceSettings":{"AllowedUntrustedInternalConnections":"app"}}'` (a security setting: the permission check asks the user).
3. Reinstall and reconfigure the Agents plugin: see `mattermost-agents`. Then `up -d`, `setup command`, `crawl --full` (see `dev-workflow`).

## Gotchas
- Start Langfuse (`docker compose -f docker-compose.langfuse.yml up -d --wait`) **before** the stack: `setup` reads and seeds prompts there and exits with `ConnectError` otherwise. If every Docker volume is gone (seen 2026-12-01: images kept, volumes empty), Langfuse's datasets and judge are gone too: recreate them (see `dev-workflow`), then follow "After a re-seed".
- Mattermost bot accounts and personal access tokens are **disabled**; the Agents plugin doesn't need them.
- The Mattermost image has no shell or curl; `docker exec takehome-mattermost-1 mmctl --local ...` works (full admin) and `docker cp` works. It's `linux/amd64` only (Rosetta), healthy ~30 s after start.
- Pagination: Mattermost `?page=&per_page=200` (0-based); Gitea `?page=&limit=50` (1-based); BookStack `?count=&offset=`; Redmine `?limit=100&offset=`. Redmine hides closed issues unless `status_id=*`.
- Gitea accounts exist **only for engineers**. `401 user does not exist` means "no access", not an error.
- **Acting as a user with admin credentials:** Gitea `Sudo: <login>` with admin Basic auth; Redmine admin API key + `X-Redmine-Switch-User: <login>`. Mattermost and BookStack have no equivalent: check membership or roles instead.
- Containers reach the host at `host.docker.internal`; our app is the Compose service `app:8790`.
- Mattermost websocket: an admin's socket only gets `posted` for channels the admin is a member of. A thread root's `update_at` bumps on reply add/edit/delete; a deleted post is 404 unless `?include_deleted=true`.
- Crawler APIs: Mattermost sysadmin `GET /channels` lists every public and private channel (no DMs); `GET /users?in_team=<id>&active=true`. BookStack `GET /content-permissions/{book|chapter|page}/{id}` and `GET /roles/{id}` (includes users). Gitea `GET /repos/{o}/{r}/commits?path=<file>&limit=1`; `/raw/{path}` returns text. Redmine `updated_on=>=<ISO>` with `status_id=*`.
- Debug DB access, read-only: `docker exec takehome-postgres-1 psql -U mmuser -d <mattermost|gitea|redmine>`; BookStack `docker exec takehome-wiki-db-1 mariadb -ubookstack -pbookstackpass bookstack`.

## Webhooks (registered by `setup webhooks`, to `http://app:8790/hooks/<source>`)
- **Gitea:** org hook on `foo`; `X-Gitea-Event`, `X-Gitea-Signature` (hex HMAC-SHA256); deliveries logged in `hook_task`.
- **BookStack:** webhook `foo-coworkers-sync`; one attempt, **no retry** (`last_error` on the row); **not signed**, so the secret is a `?token=` in the URL. Payload `{event, url, related_item: {id, type, book_id, ...}}`; `permissions_update` carries the entity. No webhook API: the setup step drives the web UI (CSRF token from the form page).
- **Redmine 7:** a hook belongs to a user plus an **explicit project list** (a new project needs `setup webhooks` again). Models issue, news, time_entry, version, wiki_page, each `created`/`updated`/`deleted`; comments arrive as `journal` on `issue.updated`. `X-Redmine-Signature-256: sha256=<hex>`. **No retries, no delivery log**, in-process queue lost on restart. Global `webhooks_enabled` (off by default; `/webhooks` is 403 while off). The SSRF check resolves the host when the hook is saved ("URL is invalid" if no container answers). No webhook API: web UI again.
- Nothing covers memberships, projects or users: the crawl's identity sync does.

For what's *in* the data, use `foo-data-map`. For the Agents plugin, use `mattermost-agents`.
