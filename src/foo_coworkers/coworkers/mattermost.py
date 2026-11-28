"""A small Mattermost REST client for provisioning and the scheduler: the Mattermost API
(``/api/v4``) and the Agents plugin's routes (``/plugins/mattermost-ai``)."""

from __future__ import annotations

from typing import Any

import httpx

from foo_coworkers.settings import get_settings

PLUGIN = "/plugins/mattermost-ai"


class Mattermost:
    def __init__(self, base_url: str, token: str) -> None:
        self.http = httpx.Client(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "X-Requested-With": "XMLHttpRequest",  # Mattermost's CSRF check for plugin routes
            },
            timeout=30,
        )

    @classmethod
    def login(cls, username: str, password: str) -> Mattermost:
        url = get_settings().mm_url
        r = httpx.post(
            f"{url}/api/v4/users/login", json={"login_id": username, "password": password}, timeout=30
        )
        r.raise_for_status()
        return cls(url, r.headers["Token"])

    @classmethod
    def login_admin(cls) -> Mattermost:
        s = get_settings()
        return cls.login(s.mm_admin_user, s.mm_admin_password)

    def api(self, method: str, path: str, body: Any = None) -> Any:
        return self._call(method, "/api/v4" + path, body)

    def plugin(self, method: str, path: str, body: Any = None) -> Any:
        return self._call(method, PLUGIN + path, body)

    def _call(self, method: str, path: str, body: Any) -> Any:
        r = self.http.request(method, path, json=body)
        if r.is_error:
            raise httpx.HTTPStatusError(
                f"{method} {path} -> {r.status_code}: {r.text[:300]}", request=r.request, response=r
            )
        return r.json() if r.content else None

    def team_id(self, name: str) -> str:
        return str(self.api("GET", f"/teams/name/{name}")["id"])

    def all_channels(self, team_id: str) -> list[dict[str, Any]]:
        """Public and private channels of a team (admin only for private ones)."""
        channels: list[dict[str, Any]] = []
        for kind in ("", "/private"):
            page = 0
            while True:
                batch = self.api("GET", f"/teams/{team_id}/channels{kind}?page={page}&per_page=200")
                channels.extend(batch)
                if len(batch) < 200:
                    break
                page += 1
        return channels

    def channel(self, team_id: str, name: str) -> dict[str, Any]:
        result: dict[str, Any] = self.api("GET", f"/teams/{team_id}/channels/name/{name}")
        return result

    def user_id(self, username: str) -> str:
        return str(self.api("GET", f"/users/username/{username}")["id"])

    def close(self) -> None:
        self.http.close()
