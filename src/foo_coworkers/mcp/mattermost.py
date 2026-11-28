"""Look up Mattermost usernames and channel names by id, as the admin."""

from __future__ import annotations

import re
import threading

import httpx

_ID = re.compile(r"[a-z0-9]{26}")  # the shape of every Mattermost id


class MattermostDirectory:
    """Maps user and channel ids to names. Names are cached for the life of the process."""

    def __init__(self, url: str, admin_user: str, admin_password: str, timeout: float) -> None:
        self._client = httpx.Client(base_url=url.rstrip("/") + "/api/v4", timeout=timeout)
        response = self._client.post(
            "/users/login", json={"login_id": admin_user, "password": admin_password}
        )
        response.raise_for_status()
        self._client.headers["Authorization"] = "Bearer " + response.headers["Token"]
        self._usernames: dict[str, str] = {}
        self._channels: dict[str, str] = {}
        self._lock = threading.Lock()

    def username(self, user_id: str) -> str:
        """Raises KeyError if Mattermost has no such user."""
        return self._lookup(self._usernames, f"/users/{user_id}", "username", user_id)

    def channel_name(self, channel_id: str) -> str:
        """Raises KeyError if Mattermost has no such channel."""
        return self._lookup(self._channels, f"/channels/{channel_id}", "name", channel_id)

    def _lookup(self, cache: dict[str, str], path: str, field: str, key: str) -> str:
        if not _ID.fullmatch(key):
            raise KeyError(key)
        with self._lock:
            if key in cache:
                return cache[key]
        response = self._client.get(path)
        if response.status_code == 404:
            raise KeyError(key)
        response.raise_for_status()
        value: str = response.json()[field]
        with self._lock:
            cache[key] = value
        return value
