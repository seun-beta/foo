"""The Mattermost listener (D-08, D-09): reads the admin's websocket and records which
threads, channel memberships and team memberships changed.

Verified on Mattermost 12.1 (2026-11-28): a system admin's websocket only receives
``posted`` (and the other channel events) for channels the admin is a member of, not for
every channel. So the listener also catches up: on every (re)connect and every
``mm_catchup_seconds`` it reads each indexed channel's posts changed since its cursor
(``/channels/{id}/posts?since=``; this also returns edited and deleted posts). Channels
the admin has joined change within seconds; the others within ``mm_catchup_seconds``.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from websockets.exceptions import WebSocketException
from websockets.sync.client import ClientConnection, connect

from foo_coworkers.knowledge.clients import Clients, get
from foo_coworkers.knowledge.connectors.mattermost import Mattermost
from foo_coworkers.knowledge.store import Conn
from foo_coworkers.settings import Settings
from foo_coworkers.sync import events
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


def catch_up(conn: Conn, clients: Clients, settings: Settings) -> int:
    """Record every thread changed since the cursor in every indexed channel, then move
    the cursor to when this pass started. The first pass only sets the cursor (the crawl
    has the history)."""
    started = datetime.now(UTC)
    since = events.cursor(conn, CURSOR)
    found: list[NewEvent] = []
    if since is not None:
        since_ms = int((since - timedelta(seconds=settings.sync.mm_overlap_seconds)).timestamp() * 1000)
        for channel in Mattermost(clients).channels():
            posts = get(clients.mm, f"/channels/{channel['id']}/posts", since=since_ms)["posts"].values()
            roots = sorted({post["root_id"] or post["id"] for post in posts})
            found += [NewEvent("mattermost", "thread", root_id, "catch-up") for root_id in roots]
    if found:
        events.record(conn, found)
    events.set_cursor(conn, CURSOR, started)
    return len(found)


def listen_once(conn: Conn, clients: Clients, settings: Settings) -> None:
    """One websocket session, until it drops."""
    url = settings.mm_url.replace("http", "ws", 1) + "/api/v4/websocket"
    headers = {"Authorization": clients.mm.headers["Authorization"]}
    with connect(url, additional_headers=headers) as websocket:
        log.info("listening on %s; caught up %d thread(s)", url, catch_up(conn, clients, settings))
        receive(websocket, conn, clients, settings)


def receive(websocket: ClientConnection, conn: Conn, clients: Clients, settings: Settings) -> None:
    next_catch_up = time.monotonic() + settings.sync.mm_catchup_seconds
    while True:
        try:
            message = json.loads(websocket.recv(timeout=max(0.0, next_catch_up - time.monotonic())))
        except TimeoutError:
            catch_up(conn, clients, settings)
            next_catch_up = time.monotonic() + settings.sync.mm_catchup_seconds
            continue
        found = events_of(message)
        if found:
            events.record(conn, found)


def listen(conn: Conn, settings: Settings) -> None:
    """Listen forever, reconnecting (and catching up) after a disconnect."""
    while True:
        clients = Clients(settings)
        try:
            listen_once(conn, clients, settings)
        except (WebSocketException, OSError) as error:
            log.warning("websocket dropped: %r; reconnecting", error)
        finally:
            clients.close()
        time.sleep(settings.sync.mm_reconnect_seconds)
