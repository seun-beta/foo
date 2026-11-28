"""A small Mattermost REST client for provisioning and the scheduler: the Mattermost API
(``/api/v4``) and the Agents plugin's routes (``/plugins/mattermost-ai``)."""

from __future__ import annotations

from typing import Any

import httpx

from foo_coworkers.knowledge.clients import MM_PAGE_SIZE
from foo_coworkers.settings import get_settings

PLUGIN = "/plugins/mattermost-ai"


class Mattermost:
    def __init__(self, base_url: str, token: str, *, timeout: float, error_chars: int) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self.error_chars = error_chars
        self.http = httpx.Client(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "X-Requested-With": "XMLHttpRequest",  # Mattermost's CSRF check for plugin routes
            },
            timeout=timeout,
        )

    @classmethod
    def login(cls, username: str, password: str) -> Mattermost:
        settings = get_settings()
        timeout = settings.coworkers.mattermost_timeout
        response = httpx.post(
            f"{settings.mm_url}/api/v4/users/login",
            json={"login_id": username, "password": password},
            timeout=timeout,
        )
        response.raise_for_status()
        token = response.headers["Token"]
        return cls(settings.mm_url, token, timeout=timeout, error_chars=settings.coworkers.error_chars)

    def with_token(self, token: str) -> Mattermost:
        """Another client for the same server, acting with ``token``."""
        return Mattermost(self.base_url, token, timeout=self.timeout, error_chars=self.error_chars)

    @classmethod
    def login_admin(cls) -> Mattermost:
        settings = get_settings()
        return cls.login(settings.mm_admin_user, settings.mm_admin_password)

    def api(self, method: str, path: str, body: Any = None) -> Any:
        return self._call(method, "/api/v4" + path, body)

    def plugin(self, method: str, path: str, body: Any = None) -> Any:
        return self._call(method, PLUGIN + path, body)

    def _call(self, method: str, path: str, body: Any) -> Any:
        response = self.http.request(method, path, json=body)
        if response.is_error:
            raise httpx.HTTPStatusError(
                f"{method} {path} -> {response.status_code}: {response.text[: self.error_chars]}",
                request=response.request,
                response=response,
            )
        return response.json() if response.content else None

    def team_id(self, name: str) -> str:
        return str(self.api("GET", f"/teams/name/{name}")["id"])

    def all_channels(self, team_id: str) -> list[dict[str, Any]]:
        """Public and private channels of a team (admin only for private ones)."""
        channels: list[dict[str, Any]] = []
        for kind in ("", "/private"):
            page = 0
            while True:
                path = f"/teams/{team_id}/channels{kind}?page={page}&per_page={MM_PAGE_SIZE}"
                batch = self.api("GET", path)
                channels.extend(batch)
                if len(batch) < MM_PAGE_SIZE:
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
