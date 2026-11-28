"""The webhook route: verify, read the events, queue them (Celery replaced by a list)."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from foo_coworkers.settings import Settings, get_settings
from foo_coworkers.sync import receiver
from foo_coworkers.sync.webhooks import NewEvent, hmac_hex

PUSH = json.dumps({"repository": {"full_name": "foo/billing"}}).encode()


@dataclass
class FakeServices:
    settings: Settings


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[NewEvent]:
    found: list[NewEvent] = []

    async def enqueue(events: list[NewEvent]) -> None:
        found.extend(events)

    monkeypatch.setattr(receiver, "enqueue", enqueue)
    return found


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[dict[str, Any]]:
        yield {"services": FakeServices(get_settings())}

    app = FastAPI(lifespan=lifespan)
    app.include_router(receiver.router)
    async with app.router.lifespan_context(app) as state:
        transport = httpx.ASGITransport(app=StateApp(app, state))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


class StateApp:
    """Puts the lifespan state into each request, as uvicorn does."""

    def __init__(self, app: FastAPI, state: Any) -> None:
        self.app = app
        self.state = state

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        await self.app({**scope, "state": dict(self.state)}, receive, send)


async def test_a_signed_gitea_push_is_queued(client: httpx.AsyncClient, queued: list[NewEvent]) -> None:
    signature = hmac_hex(get_settings().sync.gitea_secret, PUSH)
    # Mixed-case header names, as Gitea sends them: the lookup must not depend on case.
    response = await client.post(
        "/hooks/gitea", content=PUSH, headers={"X-Gitea-Event": "push", "X-Gitea-Signature": signature}
    )
    assert response.status_code == 200
    assert queued == [NewEvent("gitea", "repo", "foo/billing", "push")]


async def test_a_bad_signature_is_refused(client: httpx.AsyncClient, queued: list[NewEvent]) -> None:
    response = await client.post(
        "/hooks/gitea", content=PUSH, headers={"X-Gitea-Event": "push", "X-Gitea-Signature": "wrong"}
    )
    assert response.status_code == 401
    assert queued == []


async def test_an_unknown_source_is_not_found(client: httpx.AsyncClient, queued: list[NewEvent]) -> None:
    assert (await client.post("/hooks/nothing", content=b"{}")).status_code == 404
