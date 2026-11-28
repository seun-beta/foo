"""Ask a coworker a question in a DM, as a seeded employee, and wait for its reply."""

from __future__ import annotations

import time

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.settings import get_settings


def ask(user: str, coworker: str, question: str) -> str:
    mm = Mattermost.login(user, get_settings().mm_user_password)
    try:
        me = mm.api("GET", "/users/me")["id"]
        bot = mm.user_id(coworker)
        channel = mm.api("POST", "/channels/direct", [me, bot])["id"]
        post = mm.api("POST", "/posts", {"channel_id": channel, "message": question})
        return wait_for_reply(mm, post["id"], bot)
    finally:
        mm.close()


def wait_for_reply(mm: Mattermost, root_id: str, bot_id: str) -> str:
    """The bot's reply in the thread, once its text has stopped changing (the plugin
    streams into one post)."""
    evals = get_settings().evals
    last = ""
    deadline = time.monotonic() + evals.chat_timeout_seconds
    while time.monotonic() < deadline:
        time.sleep(evals.chat_poll_seconds)
        posts = mm.api("GET", f"/posts/{root_id}/thread")["posts"].values()
        replies = sorted(
            (post for post in posts if post["user_id"] == bot_id), key=lambda post: post["create_at"]
        )
        text = replies[-1]["message"].strip() if replies else ""
        if text and text == last:
            return text
        last = text
    raise TimeoutError(f"no reply from {bot_id} to post {root_id}")
