#!/usr/bin/env python3
"""Tiny authenticated client for the four Foo Corp services (stdlib only).

CLI:
    foo_api.py <mm|gitea|bookstack|redmine> <METHOD> <path> [json-body] [--as USER]

    foo_api.py mm GET /teams
    foo_api.py gitea GET "/repos/search?limit=50"
    foo_api.py bookstack GET "/pages?count=500"
    foo_api.py redmine GET "/issues.json?status_id=*&limit=100"
    foo_api.py mm GET /users/me --as lee.kowalski        # act as a normal employee

Paths are relative to each API root (mm: /api/v4, gitea: /api/v1, bookstack: /api,
redmine: site root, so include .json). Prints JSON to stdout.

Import:
    sys.path.insert(0, ".claude/skills/foo-env/scripts"); from foo_api import call
    call("mm", "GET", "/teams")
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]  # project root (working/)
LOCAL = ROOT / ".local"

ADMIN_PW = "admin"  # bootstrap sets every seeded account's password (.env)
USER_PW = "admin"

BASES = {
    "mm": "http://localhost:8065/api/v4",
    "gitea": "http://localhost:3000/api/v1",
    "bookstack": "http://localhost:6875/api",
    "redmine": "http://localhost:3080",
}

_mm_tokens: dict[str, str] = {}


def _basic(user: str, pw: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()


def _mm_token(user: str | None) -> str:
    login = user or "admin"
    if login in _mm_tokens:
        return _mm_tokens[login]
    pw = USER_PW if user else ADMIN_PW
    req = urllib.request.Request(
        BASES["mm"] + "/users/login",
        data=json.dumps({"login_id": login, "password": pw}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        _mm_tokens[login] = r.headers["Token"]
    return _mm_tokens[login]


def _bookstack_auth() -> str:
    """The admin API token from the project's .env (FOO_BOOKSTACK_TOKEN_ID / _SECRET)."""
    env = {}
    if (ROOT / ".env").exists():
        for line in (ROOT / ".env").read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip()
    tid, sec = env.get("FOO_BOOKSTACK_TOKEN_ID"), env.get("FOO_BOOKSTACK_TOKEN_SECRET")
    if not (tid and sec):
        sys.exit("No BookStack token in .env. Run scripts/bookstack_token.sh")
    return f"Token {tid}:{sec}"


def _auth(svc: str, as_user: str | None) -> str:
    if svc == "mm":
        return "Bearer " + _mm_token(as_user)
    if svc == "gitea":
        return _basic(as_user, USER_PW) if as_user else _basic("foo-admin", ADMIN_PW)
    if svc == "redmine":
        return _basic(as_user, USER_PW) if as_user else _basic("admin", ADMIN_PW)
    if svc == "bookstack":
        if as_user:
            raise ValueError("bookstack --as needs a per-user API token; not supported")
        return _bookstack_auth()
    raise ValueError(f"unknown service {svc}")


def call(svc: str, method: str, path: str, body=None, as_user: str | None = None):
    """Return parsed JSON (or text). Raises urllib.error.HTTPError on 4xx/5xx."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASES[svc] + path,
        data=data,
        method=method.upper(),
        headers={"Authorization": _auth(svc, as_user), "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as r:
        raw = r.read().decode()
    try:
        return json.loads(raw) if raw else None
    except json.JSONDecodeError:
        return raw


def main(argv: list[str]) -> None:
    as_user = None
    if "--as" in argv:
        i = argv.index("--as")
        as_user = argv[i + 1]
        argv = argv[:i] + argv[i + 2 :]
    if len(argv) < 3:
        sys.exit(__doc__)
    svc, method, path = argv[:3]
    body = json.loads(argv[3]) if len(argv) > 3 else None
    try:
        out = call(svc, method, path, body, as_user)
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code}: {e.read().decode()[:500]}")
    print(json.dumps(out, indent=2) if not isinstance(out, str) else out)


if __name__ == "__main__":
    main(sys.argv[1:])
