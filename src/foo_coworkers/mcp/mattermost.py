"""Look up Mattermost usernames and channel names by id, as the admin."""

from __future__ import annotations

import re

import httpx

_ID = re.compile(r"[a-z0-9]{26}")  # the shape of every Mattermost id


class MattermostDirectory:
    """Maps user and channel ids to names. Names are cached for the life of the process.
    Open with ``await MattermostDirectory.open(...)`` (logs in as the admin)."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._usernames: dict[str, str] = {}
        self._channels: dict[str, str] = {}

    @classmethod
    async def open(
        cls, url: str, admin_user: str, admin_password: str, timeout: float
    ) -> MattermostDirectory:
        client = httpx.AsyncClient(base_url=url.rstrip("/") + "/api/v4", timeout=timeout)
        response = await client.post(
            "/users/login", json={"login_id": admin_user, "password": admin_password}
        )
        response.raise_for_status()
        client.headers["Authorization"] = "Bearer " + response.headers["Token"]
        return cls(client)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def username(self, user_id: str) -> str:
        """Raises KeyError if Mattermost has no such user."""
        return await self._lookup(self._usernames, f"/users/{user_id}", "username", user_id)

    async def channel_name(self, channel_id: str) -> str:
        """Raises KeyError if Mattermost has no such channel."""
        return await self._lookup(self._channels, f"/channels/{channel_id}", "name", channel_id)

    async def _lookup(self, cache: dict[str, str], path: str, field: str, key: str) -> str:
        if not _ID.fullmatch(key):
            raise KeyError(key)
        if key in cache:
            return cache[key]
        response = await self._client.get(path)
        if response.status_code == 404:
            raise KeyError(key)
        response.raise_for_status()
        value: str = response.json()[field]
        cache[key] = value
        return value
