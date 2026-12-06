"""The citation check: a link in a coworker's reply must point into Foo Corp's own systems
(or another trusted host), or have been written by a person in the thread or in the
coworker's instructions. Anything else may be a phishing or exfiltration link the model
was led to write.

Links on our own hosts are trusted as they are: the systems check access when someone
opens them, and a made-up internal path is at worst a 404. Our MCP servers never see the
final answer (the plugin's LLM writes it), so the check is post-hoc: the listener
(``listener.py``) checks each coworker post, replies in the thread and writes a
``security.citation_checks`` row. Blocking a reply before it is sent needs a plugin hook
(production).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy.dialects.postgresql import insert

from foo_coworkers.db import Sessions
from foo_coworkers.models import CitationCheck

# A bare URL or the target of a Markdown link; stops at whitespace, quotes and brackets.
LINK = re.compile(r"https?://[^\s<>()\[\]\"'`]+")
TRAILING = ".,;:!?*_"  # punctuation the text puts after a link, never part of ours


def links_in(text: str) -> list[str]:
    found: list[str] = []
    for match in LINK.findall(text):
        link = match.rstrip(TRAILING)
        if link not in found:
            found.append(link)
    return found


def host_of(url: str) -> str:
    return urlsplit(url).netloc.lower()


@dataclass(frozen=True)
class Reply:
    post_id: str
    root_id: str  # the thread to reply in
    channel_id: str
    bot_user_id: str
    requester_id: str
    message: str


def untrusted(reply: Reply, trusted_hosts: frozenset[str], given: Iterable[str]) -> list[str]:
    """Links in the reply that aren't on a trusted host and that weren't ``given`` (written
    by people in the thread or in the coworker's instructions)."""
    allowed = set(given)
    return [
        link for link in links_in(reply.message) if host_of(link) not in trusted_hosts and link not in allowed
    ]


class CheckLog:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def save(self, reply: Reply, links: int, flagged: list[str]) -> bool:
        """Record one checked version of a reply; False if it was already checked."""
        row = {
            "post_id": reply.post_id,
            "message_sha256": hashlib.sha256(reply.message.encode()).hexdigest(),
            "bot_user_id": reply.bot_user_id,
            "user_id": reply.requester_id,
            "channel_id": reply.channel_id,
            "links": links,
            "flagged": flagged,
        }
        saved = insert(CitationCheck).values(row).on_conflict_do_nothing().returning(CitationCheck.post_id)
        async with self._sessions() as session, session.begin():
            inserted = await session.scalar(saved)
        return inserted is not None
