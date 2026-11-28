"""Admin HTTP clients for the four systems, with each one's pagination style.

Acting as a user (D-17): Gitea takes ``Sudo: <login>``, Redmine takes
``X-Redmine-Switch-User: <login>``. Mattermost and BookStack have no equivalent, so
the live check reads memberships and roles through their admin APIs instead.
"""

from __future__ import annotations

from typing import Any

import httpx

from foo_coworkers.settings import Settings

# The largest page each API returns (protocol limits, not tuning).
MM_PAGE_SIZE = 200
GITEA_PAGE_SIZE = 50
BOOKSTACK_PAGE_SIZE = 500
REDMINE_PAGE_SIZE = 100


class Clients:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        timeout = settings.knowledge.client_timeout
        self.mm = httpx.Client(base_url=f"{settings.mm_url}/api/v4", timeout=timeout)
        login = self.mm.post(
            "/users/login",
            json={"login_id": settings.mm_admin_user, "password": settings.mm_admin_password},
        )
        login.raise_for_status()
        self.mm.headers["Authorization"] = f"Bearer {login.headers['Token']}"
        self.gitea = httpx.Client(
            base_url=f"{settings.gitea_url}/api/v1",
            auth=(settings.gitea_admin_user, settings.gitea_admin_password),
            timeout=timeout,
        )
        self.bookstack = httpx.Client(
            base_url=f"{settings.bookstack_url}/api",
            headers={
                "Authorization": f"Token {settings.bookstack_token_id}:{settings.bookstack_token_secret}"
            },
            timeout=timeout,
        )
        self.redmine = httpx.Client(
            base_url=settings.redmine_url,
            headers={"X-Redmine-API-Key": settings.redmine_admin_api_key},
            timeout=timeout,
        )

    def close(self) -> None:
        for client in (self.mm, self.gitea, self.bookstack, self.redmine):
            client.close()


def get(client: httpx.Client, endpoint: str, **params: Any) -> Any:
    response = client.get(endpoint, params=params)
    response.raise_for_status()
    return response.json()


def mm_pages(client: httpx.Client, endpoint: str, **params: Any) -> list[Any]:
    """Mattermost lists: ``page`` from 0, ``per_page`` up to 200."""
    items: list[Any] = []
    page = 0
    while batch := get(client, endpoint, page=page, per_page=MM_PAGE_SIZE, **params):
        items.extend(batch)
        page += 1
    return items


def gitea_pages(client: httpx.Client, endpoint: str, **params: Any) -> list[Any]:
    """Gitea lists: ``page`` from 1, ``limit`` up to 50."""
    items: list[Any] = []
    page = 1
    while batch := get(client, endpoint, page=page, limit=GITEA_PAGE_SIZE, **params):
        items.extend(batch)
        page += 1
    return items


def bookstack_pages(client: httpx.Client, endpoint: str, **params: Any) -> list[Any]:
    """BookStack lists: ``{"data": [...], "total": n}`` with ``count`` and ``offset``."""
    items: list[Any] = []
    while True:
        body = get(client, endpoint, count=BOOKSTACK_PAGE_SIZE, offset=len(items), **params)
        items.extend(body["data"])
        if not body["data"] or len(items) >= body["total"]:
            return items


def redmine_pages(client: httpx.Client, endpoint: str, key: str, **params: Any) -> list[Any]:
    """Redmine lists: ``{key: [...], "total_count": n}`` with ``limit`` and ``offset``."""
    items: list[Any] = []
    while True:
        body = get(client, endpoint, limit=REDMINE_PAGE_SIZE, offset=len(items), **params)
        items.extend(body[key])
        if not body[key] or len(items) >= body["total_count"]:
            return items
