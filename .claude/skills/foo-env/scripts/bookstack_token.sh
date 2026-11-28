#!/usr/bin/env bash
# Create a BookStack API token for the admin user via the web UI (BookStack has no
# API/CLI to mint tokens) and save it to .local/bookstack_token as "<id> <secret>".
# STATE-CHANGING: adds a token row. Needed after a `docker compose down -v` reset.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
NAME="${1:-claude-dev}"
J="$(mktemp)"; trap 'rm -f "$J"' EXIT
B=http://localhost:6875
csrf() { grep -o 'name="_token" value="[^"]*"' | head -1 | sed 's/.*value="//;s/"//'; }

tok=$(curl -s -c "$J" -b "$J" $B/login | csrf)
curl -s -c "$J" -b "$J" -o /dev/null -X POST $B/login \
  --data-urlencode "_token=$tok" --data-urlencode 'email=admin@foo.example' \
  --data-urlencode 'password=Foo-Admin-2026!'
uid=$(docker exec takehome-wiki-db-1 mariadb -N -ubookstack -pbookstackpass bookstack \
  -e "select id from users where email='admin@foo.example'")
tok=$(curl -s -c "$J" -b "$J" $B/api-tokens/$uid/create | csrf)
loc=$(curl -s -c "$J" -b "$J" -o /dev/null -w '%{redirect_url}' -X POST $B/api-tokens/$uid/create \
  --data-urlencode "_token=$tok" --data-urlencode "name=$NAME" --data-urlencode 'expires_at=')
# The secret is only shown once, on the page we're redirected to.
mkdir -p "$ROOT/.local"
curl -s -c "$J" -b "$J" "$loc" | grep -oE 'value="[A-Za-z0-9]{32}"' | head -2 \
  | sed 's/value="//;s/"//' | tr '\n' ' ' > "$ROOT/.local/bookstack_token"
chmod 600 "$ROOT/.local/bookstack_token"
[ "$(wc -w < "$ROOT/.local/bookstack_token")" -eq 2 ] && echo "saved $ROOT/.local/bookstack_token" \
  || { echo "failed to capture token"; exit 1; }
