"""Ask a coworker a question in a DM, as a seeded employee, and wait for its reply."""

from __future__ import annotations

import asyncio
import time

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.settings import get_settings


async def ask(user: str, coworker: str, question: str) -> str:
    settings = get_settings()
    mm = await Mattermost.login(settings, user, settings.mm_user_password)
    try:
        me = (await mm.api("GET", "/users/me"))["id"]
        bot = await mm.user_id(coworker)
        channel = (await mm.api("POST", "/channels/direct", [me, bot]))["id"]
        post = await mm.api("POST", "/posts", {"channel_id": channel, "message": question})
        return await wait_for_reply(mm, post["id"], bot)
    finally:
        await mm.aclose()


async def wait_for_reply(mm: Mattermost, root_id: str, bot_id: str) -> str:
    """The bot's reply in the thread, once its text has stopped changing (the plugin
    streams into one post)."""
    evals = get_settings().evals
    last = ""
    deadline = time.monotonic() + evals.chat_timeout_seconds
    while time.monotonic() < deadline:
        await asyncio.sleep(evals.chat_poll_seconds)
        posts = (await mm.api("GET", f"/posts/{root_id}/thread"))["posts"].values()
        replies = sorted(
            (post for post in posts if post["user_id"] == bot_id), key=lambda post: post["create_at"]
        )
        text = replies[-1]["message"].strip() if replies else ""
        if text and text == last:
            return text
        last = text
    raise TimeoutError(f"no reply from {bot_id} to post {root_id}")
