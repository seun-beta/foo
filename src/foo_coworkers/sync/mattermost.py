"""The Mattermost listener (D-08, D-09): reads the admin's websocket inside the app
(``app.py`` lifespan) and queues a Celery task for each thread, channel membership and
team membership that changed.

Verified on Mattermost 12.1 (2026-11-28): a system admin's websocket only receives
``posted`` (and the other channel events) for channels the admin is a member of, not for
every channel. So there is also a catch-up (``catch_up``, a Celery beat task every
``mm_catchup_seconds``, and queued on every (re)connect): it reads each indexed channel's
posts changed since its cursor (``/channels/{id}/posts?since=``; this also returns edited
and deleted posts). Channels the admin has joined change within seconds; the others within
``mm_catchup_seconds``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from foo_coworkers.knowledge.clients import get
from foo_coworkers.knowledge.connectors import Mattermost
from foo_coworkers.models import Cursor
from foo_coworkers.services import Services
from foo_coworkers.settings import Settings
from foo_coworkers.sync.queue import enqueue
from foo_coworkers.sync.webhooks import NewEvent

log = logging.getLogger(__name__)

CURSOR = "mattermost"
PRIVATE_TYPES = ("D", "G")  # direct and group messages are never indexed


def thread_event(message: Any) -> list[NewEvent]:
    post = json.loads(message["data"]["post"])
    if message["data"].get("channel_type") in PRIVATE_TYPES:
        return []
    return [NewEvent("mattermost", "thread", post["root_id"] or post["id"], message["event"])]


def channel_member_event(message: Any) -> list[NewEvent]:
    channel_id = message["broadcast"].get("channel_id") or message["data"]["channel_id"]
    return [NewEvent("mattermost", "channel", channel_id, message["event"])]


def team_member_event(message: Any) -> list[NewEvent]:
    return [NewEvent("mattermost", "team", message["data"]["team_id"], message["event"])]


WEBSOCKET_EVENTS: dict[str, Callable[[Any], list[NewEvent]]] = {
    "posted": thread_event,
    "post_edited": thread_event,
    "post_deleted": thread_event,
    "user_added": channel_member_event,
    "user_removed": channel_member_event,
    "added_to_team": team_member_event,
    "leave_team": team_member_event,
}
"""Websocket event -> the items it changes; other events are ignored."""


def events_of(message: Any) -> list[NewEvent]:
    parse = WEBSOCKET_EVENTS.get(message.get("event", ""))
    return parse(message) if parse else []


async def catch_up(services: Services) -> int:
    """Queue every thread changed since the cursor in every indexed channel, then move the
    cursor to when this pass started. The first pass only sets the cursor (the crawl has
    the history). Runs as a Celery task."""
    settings = services.settings
    started = datetime.now(UTC)
    async with services.sessions() as session:
        cursor = await session.get(Cursor, CURSOR)
    found: list[NewEvent] = []
    if cursor is not None:
        since = cursor.value - timedelta(seconds=settings.sync.mm_overlap_seconds)
        clients = services.knowledge.clients
        for channel in await Mattermost(clients).channels():
            changed = await get(
                clients.mm, f"/channels/{channel['id']}/posts", since=int(since.timestamp() * 1000)
            )
            roots = sorted({post["root_id"] or post["id"] for post in changed["posts"].values()})
            found += [NewEvent("mattermost", "thread", root_id, "catch-up") for root_id in roots]
    await enqueue(found)
    moved = insert(Cursor).values(name=CURSOR, value=started)
    async with services.sessions() as session, session.begin():
        await session.execute(
            moved.on_conflict_do_update(index_elements=[Cursor.name], set_={"value": started})
        )
    return len(found)


async def listen(settings: Settings, authorization: str, on_connect: Callable[[], Awaitable[None]]) -> None:
    """Listen until cancelled (the app shutting down), reconnecting after a disconnect.
    ``on_connect`` queues a catch-up for what was missed while disconnected."""
    url = settings.mm_api_url.replace("http", "ws", 1) + "/api/v4/websocket"
    while True:
        try:
            async with connect(url, additional_headers={"Authorization": authorization}) as websocket:
                log.info("listening on %s", url)
                await on_connect()
                async for raw in websocket:
                    await enqueue(events_of(json.loads(raw)))
        except (WebSocketException, OSError) as error:
            log.warning("websocket dropped: %r; reconnecting", error)
        await asyncio.sleep(settings.sync.mm_reconnect_seconds)
