"""A small Mattermost REST client for provisioning, the form and the listeners: the
Mattermost API (``/api/v4``) and the Agents plugin's routes (``/plugins/mattermost-ai``)."""

from __future__ import annotations

from typing import Any

import httpx

from foo_coworkers.knowledge.clients import MM_PAGE_SIZE
from foo_coworkers.settings import Settings

PLUGIN = "/plugins/mattermost-ai"


class Mattermost:
    def __init__(self, base_url: str, token: str, *, timeout: float, error_chars: int) -> None:
        self.base_url = base_url
        self.token = token
        self.timeout = timeout
        self.error_chars = error_chars
        self.http = httpx.AsyncClient(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "X-Requested-With": "XMLHttpRequest",  # Mattermost's CSRF check for plugin routes
            },
            timeout=timeout,
        )

    @classmethod
    async def login(cls, settings: Settings, username: str, password: str) -> Mattermost:
        base_url, timeout = settings.mm_api_url, settings.coworkers.mattermost_timeout
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{base_url}/api/v4/users/login", json={"login_id": username, "password": password}
            )
        response.raise_for_status()
        return cls(
            base_url, response.headers["Token"], timeout=timeout, error_chars=settings.coworkers.error_chars
        )

    @classmethod
    async def login_admin(cls, settings: Settings) -> Mattermost:
        return await cls.login(settings, settings.mm_admin_user, settings.admin_password)

    def with_token(self, token: str) -> Mattermost:
        return Mattermost(self.base_url, token, timeout=self.timeout, error_chars=self.error_chars)

    async def api(self, method: str, path: str, body: Any = None) -> Any:
        return await self._call(method, "/api/v4" + path, body)

    async def plugin(self, method: str, path: str, body: Any = None) -> Any:
        return await self._call(method, PLUGIN + path, body)

    async def _call(self, method: str, path: str, body: Any) -> Any:
        response = await self.http.request(method, path, json=body)
        if response.is_error:
            raise httpx.HTTPStatusError(
                f"{method} {path} -> {response.status_code}: {response.text[: self.error_chars]}",
                request=response.request,
                response=response,
            )
        return response.json() if response.content else None

    async def team_id(self, name: str) -> str:
        return str((await self.api("GET", f"/teams/name/{name}"))["id"])

    async def all_channels(self, team_id: str) -> list[dict[str, Any]]:
        channels: list[dict[str, Any]] = []
        for kind in ("", "/private"):
            page = 0
            while True:
                path = f"/teams/{team_id}/channels{kind}?page={page}&per_page={MM_PAGE_SIZE}"
                batch = await self.api("GET", path)
                channels.extend(batch)
                if len(batch) < MM_PAGE_SIZE:
                    break
                page += 1
        return channels

    async def channel(self, team_id: str, name: str) -> dict[str, Any]:
        result: dict[str, Any] = await self.api("GET", f"/teams/{team_id}/channels/name/{name}")
        return result

    async def ensure_channel(self, team_id: str, name: str, display_name: str) -> dict[str, Any]:
        """Our own public channel, created if missing (never a customer channel)."""
        channels = {channel["name"]: channel for channel in await self.all_channels(team_id)}
        if name in channels:
            return channels[name]
        body = {"team_id": team_id, "name": name, "display_name": display_name, "type": "O"}
        created: dict[str, Any] = await self.api("POST", "/channels", body)
        return created

    async def add_to_channel(self, user_id: str, team_id: str, channel_id: str) -> None:
        """Add a user (an agent bot) to a channel, and first to its team: agent bots start
        with no team, and a channel member must be a team member. Idempotent."""
        await self.api("POST", f"/teams/{team_id}/members", {"team_id": team_id, "user_id": user_id})
        await self.api("POST", f"/channels/{channel_id}/members", {"user_id": user_id})

    async def user_exists(self, username: str) -> bool:
        response = await self.http.get(f"/api/v4/users/username/{username}")
        if response.status_code == 404:
            return False
        response.raise_for_status()
        return True

    async def user_id(self, username: str) -> str:
        return str((await self.api("GET", f"/users/username/{username}"))["id"])

    async def aclose(self) -> None:
        await self.http.aclose()
