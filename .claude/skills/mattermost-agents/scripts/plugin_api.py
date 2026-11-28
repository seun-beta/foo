#!/usr/bin/env python3
"""Call the Mattermost Agents plugin's REST routes (stdlib only).

CLI (run from the project root):
    plugin_api.py GET /admin/config
    plugin_api.py GET /admin/mcp/tools
    plugin_api.py GET /agents
    plugin_api.py GET /conversations/<id> - lee.kowalski     # body "-" = none, then --as user
    plugin_api.py POST /post/<botpost>/tool_call '{"accepted_tool_ids":["call_..."]}' lee.kowalski

Import:
    sys.path.insert(0, ".claude/skills/mattermost-agents/scripts"); from plugin_api import pcall
    status, body = pcall("GET", "/admin/config")

Paths are relative to http://localhost:8065/plugins/mattermost-ai. Auth reuses the
Mattermost session login from foo-env's foo_api.py (admin unless a user is given).
Never print `services[].apiKey` from /admin/config.
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "foo-env" / "scripts"))
from foo_api import _mm_token  # noqa: E402

BASE = "http://localhost:8065/plugins/mattermost-ai"


def pcall(method: str, path: str, body=None, user: str | None = None):
    """Return (status, parsed JSON | text | None). Never raises on HTTP errors."""
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={
            "Authorization": "Bearer " + _mm_token(user),
            "Content-Type": "application/json",
            "X-Requested-With": "XMLHttpRequest",  # Mattermost CSRF check for plugin routes
        },
    )
    try:
        with urllib.request.urlopen(req) as r:
            text = r.read().decode()
            return r.status, (json.loads(text) if text.strip() else None)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


if __name__ == "__main__":
    method, path = sys.argv[1], sys.argv[2]
    body = json.loads(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] != "-" else None
    user = sys.argv[4] if len(sys.argv) > 4 else None
    status, out = pcall(method, path, body, user)
    print(status)
    print(out if isinstance(out, str) else json.dumps(out, indent=1))
