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
from datetime import timedelta

from sqlalchemy import func, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from foo_coworkers.db import Sessions
from foo_coworkers.models import CitationCheck, ReturnedLink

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

    def __init__(self, sessions: Sessions, window_minutes: int) -> None:
        self._sessions = sessions
        self._window = timedelta(minutes=window_minutes)

    async def record(
        self, *, tool: str, bot_user_id: str, user_id: str, channel_id: str, urls: list[str]
    ) -> None:
        if not urls:
            return
        rows = [
            {
                "tool": tool,
                "bot_user_id": bot_user_id,
                "user_id": user_id,
                "channel_id": channel_id,
                "url": url,
            }
            for url in urls
        ]
        async with self._sessions() as session, session.begin():
            await session.execute(insert(ReturnedLink), rows)

    async def returned_for(self, reply: Reply) -> list[str]:
        """Links returned in the reply's conversation within the window before now."""
        async with self._sessions() as session:
            found = await session.scalars(
                select(ReturnedLink.url)
                .distinct()
                .where(
                    ReturnedLink.bot_user_id == reply.bot_user_id,
                    ReturnedLink.user_id == reply.requester_id,
                    ReturnedLink.channel_id == reply.channel_id,
                    ReturnedLink.at > func.now() - self._window,
                )
            )
            return list(found)

    async def save_check(self, reply: Reply, links: int, flagged: list[str]) -> bool:
        """Record the check; False if this version of the post was already checked."""
        row = {
            "post_id": reply.post_id,
            "message_sha256": hashlib.sha256(reply.message.encode()).hexdigest(),
            "bot_user_id": reply.bot_user_id,
            "user_id": reply.requester_id,
            "channel_id": reply.channel_id,
            "links": links,
            "flagged": flagged,
        }
        saved = pg_insert(CitationCheck).values(row).on_conflict_do_nothing().returning(CitationCheck.post_id)
        async with self._sessions() as session, session.begin():
            inserted = await session.scalar(saved)
        return inserted is not None
