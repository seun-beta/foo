"""Register our MCP servers in the Agents plugin config, idempotently: our entries (with the
shared-secret header and approval policies, D-06) are added or replaced, every other entry kept.
The config is a full-replace PUT, so each change reads it and writes it straight back."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from foo_coworkers.settings import get_settings

READ = "auto_run_everywhere"
WRITE = "ask"


@dataclass(frozen=True)
class Server:
    path: str  # where the app mounts it
    tools: dict[str, str]  # tool -> approval policy


SERVERS: dict[str, Server] = {
    "foo-knowledge": Server(
        path="/knowledge/mcp",
        tools={
            "search_knowledge": READ,
            "find_conflicts": READ,
            "get_document": READ,
            "who_owns": READ,
            "route_request": READ,
            "find_coworker": READ,
        },
    ),
    "foo-redmine": Server(path="/redmine/mcp", tools={"create_ticket": WRITE, "update_ticket": WRITE}),
    "foo-gitea": Server(
        path="/gitea/mcp",
        tools={
            "get_file": READ,
            "list_pull_requests": READ,
            "get_pull_request": READ,
            "open_pull_request": WRITE,
            "comment_on_pull_request": WRITE,
        },
    ),
    "foo-bookstack": Server(path="/bookstack/mcp", tools={"update_page": WRITE, "create_page": WRITE}),
}

SECRET_HEADER = "X-Foo-Mcp-Key"


def server_url(name: str) -> str:
    return get_settings().app.public_url + SERVERS[name].path


def our_entry(name: str, existing: dict[str, Any] | None, secret: str, enabled: bool) -> dict[str, Any]:
    tools = SERVERS[name].tools
    return {
        "id": existing["id"] if existing else "",
        "name": name,
        "enabled": enabled,
        "baseURL": server_url(name),
        "headers": {SECRET_HEADER: secret},
        "tool_configs": [{"name": tool, "policy": policy, "enabled": True} for tool, policy in tools.items()],
    }


def with_our_servers(config: dict[str, Any], secret: str, enabled: bool) -> dict[str, Any]:
    servers = config["mcp"]["servers"] or []
    by_name = {server["name"]: server for server in servers}
    updated = [
        our_entry(server["name"], server, secret, enabled) if server["name"] in SERVERS else server
        for server in servers
    ]
    updated += [our_entry(name, None, secret, enabled) for name in SERVERS if name not in by_name]
    return {**config, "mcp": {**config["mcp"], "servers": updated}}


async def plugin_client() -> httpx.AsyncClient:
    settings = get_settings()
    async with httpx.AsyncClient() as anonymous:
        login = await anonymous.post(
            settings.mm_api_url + "/api/v4/users/login",
            json={"login_id": settings.mm_admin_user, "password": settings.admin_password},
        )
    login.raise_for_status()
    return httpx.AsyncClient(
        base_url=settings.mm_api_url + "/plugins/mattermost-ai",
        headers={"Authorization": "Bearer " + login.headers["Token"], "X-Requested-With": "XMLHttpRequest"},
        timeout=settings.mcp.register_timeout,
    )


async def update_config(
    client: httpx.AsyncClient, change: Callable[[dict[str, Any]], dict[str, Any]]
) -> None:
    response = await client.get("/admin/config")
    response.raise_for_status()
    (await client.put("/admin/config", json=change(response.json()))).raise_for_status()


async def register() -> None:
    secret = get_settings().mcp_shared_secret
    async with await plugin_client() as client:
        await update_config(client, lambda config: with_our_servers(config, secret, enabled=False))
        (await client.post("/admin/mcp/tools/cache/clear")).raise_for_status()
        await update_config(client, lambda config: with_our_servers(config, secret, enabled=True))
        response = await client.get("/admin/mcp/tools")
    response.raise_for_status()
    failed = []
    for server in response.json()["servers"]:
        if server["name"] not in SERVERS:
            continue
        tools = sorted(tool["name"] for tool in server.get("tools") or [])
        print(f"{server['name']}: error={server.get('error')!r} tools={tools}")
        if server.get("error"):
            failed.append(server["name"])
    if failed:
        raise RuntimeError(f"the plugin can't reach {failed}")
