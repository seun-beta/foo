#!/usr/bin/env bash
# From a fresh clone to a running stack; safe to run again. Needs Docker, uv, Go >= 1.21 and
# OPENAI_API_KEY in .env.
#
# 1. .env from .env.example, every `change-me` replaced with a random value
# 2. Langfuse, then the company's systems (the first start restores ./seed)
# 3. what the seed lacks: a BookStack API token, the Redmine admin API key
# 4. our patched Agents plugin, built and installed
# 5. the /coworker command (its token goes into .env); the eval datasets and judge in Langfuse
# 6. our services (setup: prompts, tables, plugin config, coworkers; register: MCP, webhooks)
# 7. the first full crawl of the index
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
stack() { docker compose -p takehome "$@"; }
env_value() { grep "^$1=" .env | cut -d= -f2-; }

echo "== 1/7 .env"
[ -f .env ] || cp .env.example .env
chmod 600 .env
python3 - <<'EOF'
import pathlib, re, secrets
env = pathlib.Path(".env")
# 40 hex characters (Redmine's API key column), or 64 where Langfuse needs a 256-bit key
env.write_text(re.sub(r"change-me(-64)?", lambda m: secrets.token_hex(32 if m[1] else 20), env.read_text()))
EOF
[ -n "$(env_value OPENAI_API_KEY)" ] || { echo "set OPENAI_API_KEY in .env, then run this again" >&2; exit 1; }

echo "== 2/7 Langfuse and the company's systems"
docker compose -f docker-compose.langfuse.yml up -d --wait
stack up -d --wait postgres mattermost gitea wiki redmine redis

echo "== 3/7 BookStack token, Redmine key"
auth="Token $(env_value FOO_BOOKSTACK_TOKEN_ID):$(env_value FOO_BOOKSTACK_TOKEN_SECRET)"
if [ "$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: $auth" http://localhost:6875/api/books)" != 200 ]; then
  scripts/bookstack_token.sh
fi
docker exec -i takehome-postgres-1 psql -q -U redmine -d redmine -v key="$(env_value FOO_REDMINE_ADMIN_API_KEY)" <<'EOF'
delete from tokens where action = 'api' and user_id = (select id from users where login = 'admin');
insert into tokens (user_id, action, value, created_on, updated_on)
  select id, 'api', :'key', now(), now() from users where login = 'admin';
EOF

echo "== 4/7 Agents plugin (patched)"
[ -f .local/plugin-build/mattermost-plugin-agents-v2.9.0+foo.4-linux-amd64.tar.gz ] || plugin-patch/build.sh
plugin-patch/install.sh

echo "== 5/7 /coworker command, eval datasets and judge"
uv sync --quiet
uv run python -m foo_coworkers.setup command evals

echo "== 6/7 our services"
stack up -d --wait --build

echo "== 7/7 first crawl (a minute or two)"
stack exec worker python -m foo_coworkers.knowledge crawl --full

echo "Done: open http://localhost:8065 and DM @assistant as lee.kowalski / Foo-User-2026!"
