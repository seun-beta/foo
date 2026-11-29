"""Ask a coworker a question in a DM, as a seeded employee, and wait for its reply."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.security.listener import REQUESTER_PROP
from foo_coworkers.settings import get_settings


async def ask(user: str, coworker: str, question: str) -> str:
    settings = get_settings()
    mm = await Mattermost.login(settings, user, settings.mm_user_password)
    try:
        post = await mm.api(
            "POST", "/posts", {"channel_id": await dm_with(mm, coworker), "message": question}
        )
        return await wait_for_reply(mm, post["id"], await mm.user_id(coworker))
    finally:
        await mm.aclose()


async def dm_with(mm: Mattermost, username: str) -> str:
    """The id of the DM channel between ``mm``'s user and ``username``."""
    me = (await mm.api("GET", "/users/me"))["id"]
    return str((await mm.api("POST", "/channels/direct", [me, await mm.user_id(username)]))["id"])


async def wait_for_reply(mm: Mattermost, root_id: str, bot_id: str) -> str:
    return str((await wait_for_reply_post(mm, root_id, bot_id))["message"]).strip()


async def wait_for_reply_post(mm: Mattermost, root_id: str, bot_id: str) -> dict[str, Any]:
    """The bot's latest LLM reply in the thread, once its text has stopped changing (the
    plugin streams into one post). Other bot posts, such as a citation flag, are ignored."""
    evals = get_settings().evals
    last = ""
    deadline = time.monotonic() + evals.chat_timeout_seconds
    while time.monotonic() < deadline:
        await asyncio.sleep(evals.chat_poll_seconds)
        posts = (await mm.api("GET", f"/posts/{root_id}/thread"))["posts"].values()
        replies = sorted(
            (post for post in posts if post["user_id"] == bot_id and REQUESTER_PROP in post["props"]),
            key=lambda post: post["create_at"],
        )
        text = replies[-1]["message"].strip() if replies else ""
        if text and text == last:
            reply: dict[str, Any] = replies[-1]
            return reply
        last = text
    raise TimeoutError(f"no reply from {bot_id} to post {root_id}")
