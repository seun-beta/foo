"""Talk to the coworkers as a seeded employee: the live agent evals ask the front door in one of
our channels (``ask``); the demo uses DMs (``dm_with``, ``wait_for_reply``)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.security.listener import REQUESTER_PROP
from foo_coworkers.settings import get_settings


async def ask(user: str, question: str, channel: str) -> dict[str, Any]:
    """Ask the front door in one of our channels, as ``user``, and wait for the thread to
    settle: its reply and any coworker it handed the request to (D-90). Every write a bot
    proposes is rejected, so no customer data changes; the thread is deleted afterwards."""
    settings = get_settings()
    admin = await Mattermost.login_admin(settings)
    mm = await Mattermost.login(settings, user, settings.mm_user_password)
    try:
        team_id = await admin.team_id(settings.evals.demo_team)
        target = await admin.channel(team_id, channel)
        await admin.add_to_channel(await admin.user_id(user), team_id, target["id"])
        message = f"@{settings.coworkers.default_bot} {question}"
        root = await mm.api("POST", "/posts", {"channel_id": target["id"], "message": message})
        try:
            return await settle(mm, root["id"])
        finally:
            await admin.api("DELETE", f"/posts/{root['id']}")
    finally:
        await mm.aclose()
        await admin.aclose()


async def settle(mm: Mattermost, root_id: str) -> dict[str, Any]:
    """Every LLM reply in the thread once none has changed for ``chat_stable_polls`` polls,
    and every tool call a bot proposed (rejected as soon as it appears)."""
    evals = get_settings().evals
    usernames: dict[str, str] = {}
    proposed: list[dict[str, Any]] = []
    rejected: set[str] = set()
    last: list[dict[str, str]] = []
    stable = 0
    deadline = time.monotonic() + evals.chat_timeout_seconds
    while time.monotonic() < deadline:
        await asyncio.sleep(evals.chat_poll_seconds)
        posts = sorted(
            (
                post
                for post in (await mm.api("GET", f"/posts/{root_id}/thread"))["posts"].values()
                if REQUESTER_PROP in post["props"]
            ),
            key=lambda post: post["create_at"],
        )
        acted = False
        for post in posts:
            calls = [call for call in await pending_calls(mm, post) if call["id"] not in rejected]
            if not calls:
                continue
            bot = await username(mm, usernames, post["user_id"])
            proposed += [{"bot": bot, "tool": call["name"], "args": call.get("input")} for call in calls]
            # One click decides every pending call of the turn; a second click is a 400.
            await mm.plugin("POST", f"/post/{post['id']}/tool_call", {"accepted_tool_ids": []})
            rejected.update(call["id"] for call in calls)
            acted = True
        replies = [
            {"bot": await username(mm, usernames, post["user_id"]), "text": post["message"].strip()}
            for post in posts
        ]
        settled = bool(replies) and all(reply["text"] for reply in replies) and replies == last
        stable = stable + 1 if settled and not acted else 0
        if stable >= evals.chat_stable_polls:
            return {"replies": replies, "proposed": proposed}
        last = replies
    raise TimeoutError(f"the thread of post {root_id} did not settle")


async def pending_calls(mm: Mattermost, post: dict[str, Any]) -> list[dict[str, Any]]:
    conversation_id = post["props"].get("conversation_id")
    if not conversation_id:
        return []
    conversation = await mm.plugin("GET", f"/conversations/{conversation_id}")
    return [
        block
        for turn in conversation["turns"]
        for block in turn["content"]
        if block["type"] == "tool_use" and block.get("status") == "pending"
    ]


async def username(mm: Mattermost, cache: dict[str, str], user_id: str) -> str:
    if user_id not in cache:
        cache[user_id] = str((await mm.api("GET", f"/users/{user_id}"))["username"])
    return cache[user_id]


async def dm_with(mm: Mattermost, username: str) -> str:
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
