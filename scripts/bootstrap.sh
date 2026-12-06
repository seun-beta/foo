#!/usr/bin/env bash
# From a fresh clone to a running stack; safe to run again. Needs Docker, uv, Go >= 1.21 and
# OPENAI_API_KEY in .env.
#
# 1. .env from .env.example, every `change-me` replaced with a random value
# 2. Langfuse, then the company's databases (the first start restores ./seed)
# 3. demo logins: every seeded account's password from .env (admin), the admins' email
#    admin@example.com; written before the apps start, as Mattermost caches users
# 4. the company's systems; what the seed lacks: a BookStack API token, the Redmine admin API key
# 5. our patched Agents plugin, built and installed
# 6. the /coworker command (its token goes into .env); the eval datasets and judge in Langfuse
# 7. our services (setup: prompts, tables, plugin config, coworkers; register: MCP, webhooks)
# 8. the first full crawl of the index
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
stack() { docker compose -p takehome "$@"; }
env_value() { grep "^$1=" .env | cut -d= -f2-; }

echo "== 1/8 .env"
[ -f .env ] || cp .env.example .env
chmod 600 .env
python3 - <<'EOF'
import pathlib, re, secrets
env = pathlib.Path(".env")
# 40 hex characters (Redmine's API key column), or 64 where Langfuse needs a 256-bit key
env.write_text(re.sub(r"change-me(-64)?", lambda m: secrets.token_hex(32 if m[1] else 20), env.read_text()))
EOF
[ -n "$(env_value OPENAI_API_KEY)" ] || { echo "set OPENAI_API_KEY in .env, then run this again" >&2; exit 1; }

echo "== 2/8 Langfuse and the company's databases"
docker compose -f docker-compose.langfuse.yml up -d --wait
stack up -d --wait postgres wiki-db

echo "== 3/8 demo logins"
# Logins never check password length, so short passwords go straight into the tables:
# bcrypt for Mattermost, Gitea and BookStack (as $2y$, the only prefix BookStack accepts; the
# same algorithm as $2b$), sha1(salt + sha1(password)) for Redmine.
read -r admin_bf user_bf admin_sha user_sha <<< "$(uv run -q --no-project --with bcrypt python -c '
import bcrypt, hashlib, sys
sha1 = lambda s: hashlib.sha1(s.encode()).hexdigest()
pws = sys.argv[1:]
print(*(bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode().replace("$2b$", "$2y$", 1) for p in pws),
      *(sha1("foo" + sha1(p)) for p in pws))
' "$(env_value FOO_ADMIN_PASSWORD)" "$(env_value FOO_MM_USER_PASSWORD)")"
pg() { docker exec -i takehome-postgres-1 psql -q -v ON_ERROR_STOP=1 -U mmuser -d "$1" -v admin="$2" -v user="$3"; }
pg mattermost "$admin_bf" "$user_bf" <<'EOF'
update users set password = case username when 'admin' then :'admin' else :'user' end
  where authservice = '' and id not in (select userid from bots);
EOF
pg gitea "$admin_bf" "$user_bf" <<'EOF'
update "user" set passwd = case lower_name when 'foo-admin' then :'admin' else :'user' end,
  salt = '', passwd_hash_algo = 'bcrypt', must_change_password = false where type = 0;
update "user" set email = 'admin@example.com' where lower_name = 'foo-admin';
update email_address set email = 'admin@example.com', lower_email = 'admin@example.com'
  where is_primary and uid = (select id from "user" where lower_name = 'foo-admin');
EOF
pg redmine "$admin_sha" "$user_sha" <<'EOF'
update users set salt = 'foo', hashed_password = case login when 'admin' then :'admin' else :'user' end
  where type = 'User';
EOF
docker exec -i takehome-wiki-db-1 mariadb -ubookstack -pbookstackpass bookstack <<EOF
update users set email = 'admin@example.com' where email = 'admin@foo.example';
update users set password = if(email = 'admin@example.com', '$admin_bf', '$user_bf')
  where system_name is null;
EOF

echo "== 4/8 the company's systems, BookStack token, Redmine key"
stack up -d --wait mattermost gitea wiki redmine redis
auth="Token $(env_value FOO_BOOKSTACK_TOKEN_ID):$(env_value FOO_BOOKSTACK_TOKEN_SECRET)"
if [ "$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: $auth" http://localhost:6875/api/books)" != 200 ]; then
  scripts/bookstack_token.sh
fi
docker exec -i takehome-postgres-1 psql -q -U redmine -d redmine -v key="$(env_value FOO_REDMINE_ADMIN_API_KEY)" <<'EOF'
delete from tokens where action = 'api' and user_id = (select id from users where login = 'admin');
insert into tokens (user_id, action, value, created_on, updated_on)
  select id, 'api', :'key', now(), now() from users where login = 'admin';
EOF

echo "== 5/8 Agents plugin (patched)"
[ -f .local/plugin-build/mattermost-plugin-agents-v2.9.0+foo.4-linux-amd64.tar.gz ] || plugin-patch/build.sh
plugin-patch/install.sh

echo "== 6/8 /coworker command, eval datasets and judge"
uv sync --quiet
uv run python -m foo_coworkers.setup command evals

echo "== 7/8 our services"
stack up -d --wait --build

echo "== 8/8 first crawl (a minute or two)"
stack exec worker python -m foo_coworkers.knowledge crawl --full

echo "Done: open http://localhost:8065 and DM @assistant as lee.kowalski / admin"
