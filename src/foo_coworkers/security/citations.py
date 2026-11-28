"""The citation check (D-60): every link in a coworker's reply must be one our tools returned
to the requester in that conversation.

Our MCP servers never see the final answer (the plugin's LLM writes it), so the check is
post-hoc: the guard records every link it lets through (``ReturnedLinks.record``), and the
listener (``listener.py``) checks each coworker post against them, replying in the thread
and writing a ``security.citation_checks`` row. Blocking a reply before it is sent needs a
plugin hook (production).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass

from foo_coworkers.db import fetch_values
from foo_coworkers.mcp.audit import Connect

# A bare URL or the target of a Markdown link; stops at whitespace, quotes and brackets.
LINK = re.compile(r"https?://[^\s<>()\[\]\"'`]+")
TRAILING = ".,;:!?*_"  # punctuation the text puts after a link, never part of ours


def links_in(text: str) -> list[str]:
    """The distinct links in ``text``, in order, without trailing punctuation."""
    found: list[str] = []
    for match in LINK.findall(text):
        link = match.rstrip(TRAILING)
        if link not in found:
            found.append(link)
    return found


@dataclass(frozen=True)
class Reply:
    """A coworker's post, with the requester the plugin recorded on it."""

    post_id: str
    root_id: str  # the thread to reply in
    channel_id: str
    bot_user_id: str
    requester_id: str
    message: str


def unreturned(reply: Reply, returned: Iterable[str], given: Iterable[str]) -> list[str]:
    """Links in the reply that weren't returned by our tools (``returned``) and that the
    people in the thread didn't write themselves (``given``)."""
    allowed = set(returned) | set(given)
    return [link for link in links_in(reply.message) if link not in allowed]


class ReturnedLinks:
    """``security.returned_links`` and ``security.citation_checks``."""

    def __init__(self, connect: Connect, window_minutes: int) -> None:
        self._connect = connect
        self._window_minutes = window_minutes

    def record(self, *, tool: str, bot_user_id: str, user_id: str, channel_id: str, urls: list[str]) -> None:
        if not urls:
            return
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.executemany(
                "insert into security.returned_links (tool, bot_user_id, user_id, channel_id, url)"
                " values (%s, %s, %s, %s, %s)",
                [(tool, bot_user_id, user_id, channel_id, url) for url in urls],
            )

    def returned_for(self, reply: Reply) -> list[str]:
        """Links returned in the reply's conversation within the window before now."""
        with self._connect() as conn:
            return fetch_values(
                conn,
                "select distinct url from security.returned_links"
                " where bot_user_id = %s and user_id = %s and channel_id = %s"
                " and at > now() - make_interval(mins => %s)",
                (reply.bot_user_id, reply.requester_id, reply.channel_id, self._window_minutes),
            )

    def save_check(self, reply: Reply, links: int, flagged: list[str]) -> bool:
        """Record the check; False if this version of the post was already checked."""
        digest = hashlib.sha256(reply.message.encode()).hexdigest()
        with self._connect() as conn:
            inserted = fetch_values(
                conn,
                "insert into security.citation_checks"
                " (post_id, message_sha256, bot_user_id, user_id, channel_id, links, flagged)"
                " values (%s, %s, %s, %s, %s, %s, %s) on conflict do nothing returning post_id",
                (
                    reply.post_id,
                    digest,
                    reply.bot_user_id,
                    reply.requester_id,
                    reply.channel_id,
                    links,
                    flagged,
                ),
            )
        return bool(inserted)
