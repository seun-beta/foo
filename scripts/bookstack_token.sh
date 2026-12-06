#!/usr/bin/env bash
# Create a BookStack API token for the admin user via the web UI (BookStack has no
# API/CLI to mint tokens) and write it into the project's .env as FOO_BOOKSTACK_TOKEN_ID /
# FOO_BOOKSTACK_TOKEN_SECRET (replacing old values; the file stays chmod 600).
# Adds a token row; scripts/bootstrap.sh runs it when .env has no working token.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="${1:-foo-coworkers}"
J="$(mktemp)"; trap 'rm -f "$J"' EXIT
B=http://localhost:6875
csrf() { grep -o 'name="_token" value="[^"]*"' | head -1 | sed 's/.*value="//;s/"//'; }

tok=$(curl -s -c "$J" -b "$J" $B/login | csrf)
curl -s -c "$J" -b "$J" -o /dev/null -X POST $B/login \
  --data-urlencode "_token=$tok" --data-urlencode 'email=admin@example.com' \
  --data-urlencode "password=$(grep ^FOO_ADMIN_PASSWORD= "$ROOT/.env" | cut -d= -f2-)"
uid=$(docker exec takehome-wiki-db-1 mariadb -N -ubookstack -pbookstackpass bookstack \
  -e "select id from users where email='admin@example.com'")
tok=$(curl -s -c "$J" -b "$J" $B/api-tokens/$uid/create | csrf)
loc=$(curl -s -c "$J" -b "$J" -o /dev/null -w '%{redirect_url}' -X POST $B/api-tokens/$uid/create \
  --data-urlencode "_token=$tok" --data-urlencode "name=$NAME" --data-urlencode 'expires_at=')
# The secret is only shown once, on the page we're redirected to.
read -r id secret <<< "$(curl -s -c "$J" -b "$J" "$loc" | grep -oE 'value="[A-Za-z0-9]{32}"' | head -2 \
  | sed 's/value="//;s/"//' | tr '\n' ' ')"
[ -n "${id:-}" ] && [ -n "${secret:-}" ] || { echo "failed to capture token"; exit 1; }
ENV="$ROOT/.env"; touch "$ENV"; chmod 600 "$ENV"
grep -vE '^FOO_BOOKSTACK_TOKEN_(ID|SECRET)=' "$ENV" > "$ENV.new" || true
printf 'FOO_BOOKSTACK_TOKEN_ID=%s\nFOO_BOOKSTACK_TOKEN_SECRET=%s\n' "$id" "$secret" >> "$ENV.new"
chmod 600 "$ENV.new" && mv "$ENV.new" "$ENV" && echo "saved the token in $ENV"
