#!/usr/bin/env bash
# Install the patched Agents plugin built by build.sh into the local Mattermost (D-27).
#
# PluginSettings.EnableUploads is a protected setting (the REST API returns 403), so this
# uses mmctl local mode inside the container: turn uploads on, add the plugin, turn them off.
# The plugin's config, agents and conversations live in the database and survive the swap.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUNDLE="$ROOT/.local/plugin-build/mattermost-plugin-agents-v2.9.0+foo.4-linux-amd64.tar.gz"
CONTAINER=takehome-mattermost-1
[ -f "$BUNDLE" ] || { echo "missing $BUNDLE: run plugin-patch/build.sh first" >&2; exit 1; }

mm() { docker exec "$CONTAINER" mmctl --local "$@"; }

docker cp "$BUNDLE" "$CONTAINER:/tmp/agents-foo.tar.gz"
mm config set PluginSettings.EnableUploads true
trap 'mm config set PluginSettings.EnableUploads false >/dev/null' EXIT   # always turn uploads back off
mm plugin add /tmp/agents-foo.tar.gz --force
mm plugin enable mattermost-ai
mm plugin list | grep mattermost-ai   # expect: Version: 2.9.0+foo.4
