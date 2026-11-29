"""The citation listener (D-60): watches every coworker bot's posts over the Mattermost
websocket and checks the links in each reply (``citations.py``). It runs in the app's
lifespan (``app.py``).

An admin's websocket only gets events from channels the admin is in, and coworker replies
are mostly in DMs, so the listener connects once per coworker bot, as that bot: the admin
mints a token per bot at start and revokes it on exit (like the scheduler, D-43). Coworkers
provisioned after start are watched after the app restarts. A bot only gets events from
channels it is a member of: DMs, and the channels ``provision`` adds it to (D-66).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Protocol

import websockets
from websockets.asyncio.client import connect

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.security.citations import Reply, ReturnedLinks, links_in, unreturned
from foo_coworkers.security.texts import MESSAGES

log = logging.getLogger(__name__)

CHECKED_EVENTS = ("posted", "post_edited")
REQUESTER_PROP = "llm_requester_user_id"  # set by the Agents plugin on every LLM reply
FLAG_PROP = "foo_citation_check"  # marks our own flag replies, so they aren't checked


class Reader(Protocol):
    async def given_messages(self, root_id: str) -> list[str]: ...
    async def username(self, user_id: str) -> str: ...


class FlagPoster(Protocol):
    async def post_flag(self, reply: Reply, message: str) -> None: ...


class AdminReader:
    """Reads threads and usernames as the admin."""

    def __init__(self, admin: Mattermost) -> None:
        self._admin = admin

    async def given_messages(self, root_id: str) -> list[str]:
        """The thread's posts whose links a reply may repeat: everything but LLM replies
        and our flags, so people's messages and the scheduler's reports (D-72). An
        earlier LLM reply doesn't count: a made-up link must not vouch for itself."""
        thread = await self._admin.api("GET", f"/posts/{root_id}/thread")
        return [
            post["message"]
            for post in thread["posts"].values()
            if REQUESTER_PROP not in post["props"] and FLAG_PROP not in post["props"]
        ]

    async def username(self, user_id: str) -> str:
        return str((await self._admin.api("GET", f"/users/{user_id}"))["username"])


class BotPoster:
    """Posts a flag in the reply's thread as the coworker's own bot."""

    def __init__(self, clients: dict[str, Mattermost]) -> None:
        self._clients = clients  # bot user id -> a client with that bot's token

    async def post_flag(self, reply: Reply, message: str) -> None:
        await self._clients[reply.bot_user_id].api(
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
    """``instruction_links``: per bot, the links in the coworker's own instructions (a
    helpdesk's ticket form, say); like links people wrote in the thread, they aren't flagged."""

    def __init__(
        self,
        links: ReturnedLinks,
        reader: Reader,
        poster: FlagPoster,
        instruction_links: dict[str, list[str]],
    ) -> None:
        self._links = links
        self._reader = reader
        self._poster = poster
        self._instruction_links = instruction_links

    async def handle(self, bot_user_id: str, event: dict[str, Any]) -> list[str] | None:
        """Check one websocket event; the flagged links, or None if it isn't a reply to check."""
        reply = reply_in(bot_user_id, event)
        if reply is None:
            return None
        messages = await self._reader.given_messages(reply.root_id)
        given = [link for message in messages for link in links_in(message)]
        given += self._instruction_links.get(bot_user_id, [])
        flagged = unreturned(reply, await self._links.returned_for(reply), given)
        is_new = await self._links.save_check(reply, len(links_in(reply.message)), flagged)
        if is_new and flagged:
            log.warning("citation check flagged %s in post %s", flagged, reply.post_id)
            message = MESSAGES.citation_flag.format(
                count=len(flagged),
                username=await self._reader.username(reply.requester_id),
                links=", ".join(flagged),
            )
            await self._poster.post_flag(reply, message)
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


async def watch(
    socket_url: str, bot_user_id: str, token: str, checker: CitationChecker, retry_seconds: float
) -> None:
    """Follow one bot's websocket until cancelled, reconnecting after an error."""
    while True:
        try:
            async with connect(socket_url, additional_headers={"Authorization": f"Bearer {token}"}) as socket:
                log.info("watching bot %s", bot_user_id)
                async for raw in socket:
                    await checker.handle(bot_user_id, json.loads(raw))
        except (OSError, websockets.exceptions.WebSocketException) as error:
            log.warning("websocket for bot %s failed: %r; reconnecting", bot_user_id, error)
        await asyncio.sleep(retry_seconds)


async def instruction_links(admin: Mattermost, bot_user_ids: list[str]) -> dict[str, list[str]]:
    """The links in each coworker's instructions, as provisioned in the Agents plugin."""
    agents = await admin.plugin("GET", "/agents")
    return {
        agent["botUserID"]: links_in(agent["customInstructions"])
        for agent in agents
        if agent["botUserID"] in bot_user_ids
    }


async def run(
    admin: Mattermost, bot_user_ids: list[str], links: ReturnedLinks, socket_url: str, retry_seconds: float
) -> None:
    """Mint a token per bot and watch every bot until cancelled (the app shutting down), then
    revoke the tokens."""
    instructions = await instruction_links(admin, bot_user_ids)
    tokens = {
        bot: await admin.api("POST", f"/users/{bot}/tokens", {"description": "citation check"})
        for bot in bot_user_ids
    }
    clients = {bot: admin.with_token(token["token"]) for bot, token in tokens.items()}
    try:
        checker = CitationChecker(links, AdminReader(admin), BotPoster(clients), instructions)
        async with asyncio.TaskGroup() as group:
            for bot, token in tokens.items():
                group.create_task(watch(socket_url, bot, token["token"], checker, retry_seconds))
    finally:
        for client in clients.values():
            await client.aclose()
        for token in tokens.values():
            await admin.api("POST", "/users/tokens/revoke", {"token_id": token["id"]})
        log.info("revoked %d bot tokens", len(tokens))
