#!/usr/bin/env bash
# Build the Mattermost Agents plugin v2.9.0 with our patch: tool-call context (D-27), the
# front door's HandOff tool (D-90), input/output on the plugin's trace spans (D-92) and
# thread follow-ups without an @mention (D-94).
#
# The patch makes the plugin send the conversation's channel, team, bot and requester
# to remote MCP servers in tool-call `_meta` (keys `com.mattermost/*`), so our servers
# can enforce the channel-audience rule (D-18) in code.
#
# Output: .local/plugin-build/mattermost-plugin-agents-v2.9.0+foo.4-linux-amd64.tar.gz
# The bundle is the official signed release (webapp, assets, manifest) with only the
# linux-amd64 server binary replaced and the version set to 2.9.0+foo.4. Semver ignores
# "+build" metadata, so Mattermost treats it as equal to the prepackaged 2.9.0 and does not
# replace it on startup (verify after every Mattermost upgrade).
#
# Needs: git, Go >= 1.21 (GOTOOLCHAIN=auto fetches the 1.26.x the plugin needs), docker
# (the official release tarball is copied out of the running Mattermost container).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG=v2.9.0
VERSION=2.9.0+foo.4
OUT="$ROOT/.local/plugin-build"
SRC="$OUT/src"
REL="$OUT/release"
CONTAINER=takehome-mattermost-1
TARBALL=mattermost-plugin-agents-$TAG-linux-amd64.tar.gz

rm -rf "$SRC" "$REL" && mkdir -p "$OUT" "$REL"

echo "1/5 source $TAG"
git clone --quiet --depth 1 --branch "$TAG" https://github.com/mattermost/mattermost-plugin-agents "$SRC" 2>/dev/null

echo "2/5 patch"
git -C "$SRC" apply "$ROOT/plugin-patch/agents-$TAG-foo.patch"

echo "3/5 official release bundle from the container"
docker cp "$CONTAINER:/mattermost/prepackaged_plugins/$TARBALL" - | tar -x -C "$REL"
tar -xzf "$REL/$TARBALL" -C "$REL"
python3 - "$REL/mattermost-ai/plugin.json" "$VERSION" <<'EOF'
import json, sys
p, v = sys.argv[1], sys.argv[2]
m = json.load(open(p)); m["version"] = v
json.dump(m, open(p, "w"), indent=2)
EOF
cp "$REL/mattermost-ai/plugin.json" "$SRC/plugin.json"   # embedded manifest = release manifest + our version

echo "4/5 test + build (linux-amd64)"
(cd "$SRC/build/manifest" && go build -o ../bin/manifest .)
(cd "$SRC" && ./build/bin/manifest apply && go test ./mcp/ -run 'TestPrepareToolCallMetadata|TestWithTraceContext' -count=1 && go test ./conversation/ -run TestGenerateTitle -count=1 \
    && go test ./telemetry/ -run TestToolResolveSpan -count=1 \
    && go test ./conversations/ ./bots/ ./bifrost/ ./streaming/ -count=1)
(cd "$SRC/server" && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -ldflags="-s -w" -trimpath \
    -o "$REL/mattermost-ai/server/dist/plugin-linux-amd64" .)

echo "5/5 package"
BUNDLE="$OUT/mattermost-plugin-agents-v$VERSION-linux-amd64.tar.gz"
# Match the official layout (./mattermost-ai/...) and keep macOS xattrs/AppleDouble out of the archive,
# or Mattermost fails with "Unable to find manifest for extracted plugin".
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata --uid 0 --gid 0 --uname root --gname root \
    -czf "$BUNDLE" -C "$REL" ./mattermost-ai
echo "built $BUNDLE"
