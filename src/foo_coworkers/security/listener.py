"""The citation listener (D-60): watches every coworker bot's posts over the Mattermost
websocket and checks the links in each reply (``citations.py``).

    uv run python -m foo_coworkers.security listen

An admin's websocket only gets events from channels the admin is in, and coworker replies
are mostly in DMs, so the listener connects once per coworker bot, as that bot: the admin
mints a token per bot at start and revokes it on exit (like the scheduler, D-43). Coworkers
provisioned after start are watched after a restart.
"""

from __future__ import annotations

import json
import logging
import signal
import sys
import threading
import time
from typing import Any, Protocol

import websockets
from websockets.sync.client import connect

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.security.citations import Reply, ReturnedLinks, links_in, unreturned
from foo_coworkers.security.texts import MESSAGES

log = logging.getLogger(__name__)

CHECKED_EVENTS = ("posted", "post_edited")
REQUESTER_PROP = "llm_requester_user_id"  # set by the Agents plugin on every LLM reply
FLAG_PROP = "foo_citation_check"  # marks our own flag replies, so they aren't checked


class Reader(Protocol):
    def human_messages(self, root_id: str) -> list[str]: ...
    def username(self, user_id: str) -> str: ...


class FlagPoster(Protocol):
    def post_flag(self, reply: Reply, message: str) -> None: ...


class AdminReader:
    """Reads threads and usernames as the admin."""

    def __init__(self, admin: Mattermost) -> None:
        self._admin = admin

    def human_messages(self, root_id: str) -> list[str]:
        thread = self._admin.api("GET", f"/posts/{root_id}/thread")
        return [post["message"] for post in thread["posts"].values() if not post["props"].get("from_bot")]

    def username(self, user_id: str) -> str:
        return str(self._admin.api("GET", f"/users/{user_id}")["username"])


class BotPoster:
    """Posts a flag in the reply's thread as the coworker's own bot."""

    def __init__(self, clients: dict[str, Mattermost]) -> None:
        self._clients = clients  # bot user id -> a client with that bot's token

    def post_flag(self, reply: Reply, message: str) -> None:
        self._clients[reply.bot_user_id].api(
            "POST",
            "/posts",
            {
                "channel_id": reply.channel_id,
                "root_id": reply.root_id,
                "message": message,
                "props": {FLAG_PROP: True},
            },
        )


class CitationChecker:
    def __init__(
        self,
        links: ReturnedLinks,
        reader: Reader,
        poster: FlagPoster,
    ) -> None:
        self._links = links
        self._reader = reader
        self._poster = poster

    def handle(self, bot_user_id: str, event: dict[str, Any]) -> list[str] | None:
        """Check one websocket event; the flagged links, or None if it isn't a reply to check."""
        reply = reply_in(bot_user_id, event)
        if reply is None:
            return None
        given = [link for message in self._reader.human_messages(reply.root_id) for link in links_in(message)]
        flagged = unreturned(reply, self._links.returned_for(reply), given)
        is_new = self._links.save_check(reply, len(links_in(reply.message)), flagged)
        if is_new and flagged:
            log.warning("citation check flagged %s in post %s", flagged, reply.post_id)
            message = MESSAGES.citation_flag.format(
                count=len(flagged),
                username=self._reader.username(reply.requester_id),
                links=", ".join(flagged),
            )
            self._poster.post_flag(reply, message)
        return flagged


def reply_in(bot_user_id: str, event: dict[str, Any]) -> Reply | None:
    """The coworker's LLM reply in a websocket event, or None for anything else (other
    events, other users' posts, empty posts, our flags, the scheduler's reports)."""
    if event.get("event") not in CHECKED_EVENTS:
        return None
    post = json.loads(event["data"]["post"])
    props = post.get("props") or {}
    if post["user_id"] != bot_user_id or FLAG_PROP in props or REQUESTER_PROP not in props:
        return None
    if not post["message"]:
        return None
    return Reply(
        post_id=post["id"],
        root_id=post["root_id"] or post["id"],
        channel_id=post["channel_id"],
        bot_user_id=bot_user_id,
        requester_id=props[REQUESTER_PROP],
        message=post["message"],
    )


def watch(
    socket_url: str, bot_user_id: str, token: str, checker: CitationChecker, retry_seconds: float
) -> None:
    """Follow one bot's websocket forever, reconnecting after an error."""
    while True:
        try:
            with connect(socket_url, additional_headers={"Authorization": f"Bearer {token}"}) as socket:
                log.info("watching bot %s", bot_user_id)
                for raw in socket:
                    checker.handle(bot_user_id, json.loads(raw))
        except (OSError, websockets.exceptions.WebSocketException) as error:
            log.warning("websocket for bot %s failed: %r; reconnecting", bot_user_id, error)
        time.sleep(retry_seconds)


def stop(signum: int, frame: object) -> None:
    """Exit through ``run``'s ``finally``, so the bot tokens are revoked."""
    sys.exit(0)


def run(
    admin: Mattermost, bot_user_ids: list[str], links: ReturnedLinks, socket_url: str, retry_seconds: float
) -> None:
    """Mint a token per bot, watch every bot until Ctrl-C or SIGTERM, then revoke the tokens."""
    tokens = {
        bot: admin.api("POST", f"/users/{bot}/tokens", {"description": "citation check"})
        for bot in bot_user_ids
    }
    try:
        clients = {bot: admin.with_token(token["token"]) for bot, token in tokens.items()}
        checker = CitationChecker(links, AdminReader(admin), BotPoster(clients))
        for bot, token in tokens.items():
            threading.Thread(
                target=watch, args=(socket_url, bot, token["token"], checker, retry_seconds), daemon=True
            ).start()
        signal.signal(signal.SIGTERM, stop)  # a service manager stops it with SIGTERM
        threading.Event().wait()
    finally:
        for token in tokens.values():
            admin.api("POST", "/users/tokens/revoke", {"token_id": token["id"]})
        log.info("revoked %d bot tokens", len(tokens))
