"""Ranking and trust signals derived from the indexed documents (D-14), recomputed
after every crawl:

- links: chat threads that link an indexed item, and whether the thread disputes it
  ("dc1 is gone", "that runbook is from 2024", "is this still right?");
- inbound link counts (the activity signal);
- staleness of wiki pages and repo files, from "Last reviewed" markers; wiki pages
  without a marker also go stale after a year untouched. Repo files don't age out:
  they change with the code (the dc1 trap is a 2024 wiki runbook vs a repo runbook
  last committed in 2025 that is still right).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.knowledge.texts import TEXTS
from foo_coworkers.models import Document
from foo_coworkers.models import Link as LinkRow
from foo_coworkers.settings import KnowledgeSettings

URL = re.compile(r"https?://[^\s)\]>|]+")
DISPUTE = re.compile(
    r"is gone|is from 20\d\d|out of date|outdated|is useless|still right\?|decommissioned"
    r"|doesn't exist|does not exist|says something else|no longer",
    re.IGNORECASE,
)
REVIEW = re.compile(r"last (?:full )?review(?:ed)?:?\s*([^.\n*]+)", re.IGNORECASE)
YEAR = re.compile(r"\b(20\d\d)\b")


@dataclass(frozen=True)
class SignalDoc:
    """What the signals need of an indexed document."""

    doc_id: str
    source: str
    url: str
    body: str
    updated_at: datetime


@dataclass(frozen=True)
class Link:
    """A chat thread linking an indexed item, and whether it disputes it."""

    from_doc: str
    to_doc: str
    disputes: bool


def urls(text: str) -> set[str]:
    return {url.rstrip(".,:;") for url in URL.findall(text)}


def dispute_line(text: str) -> str | None:
    """The first line that disputes something, if any."""
    return next((line for line in text.splitlines() if DISPUTE.search(line)), None)


def staleness(
    body: str, updated_at: datetime, now: datetime, *, ages: bool, max_age: timedelta
) -> str | None:
    """Why a page or file is stale, or None. A "Last reviewed" marker decides when
    present; otherwise, if ``ages``, the item is stale when not updated for ``max_age``."""
    marker = REVIEW.search(body)
    if marker:
        when = marker.group(1).strip()
        year = YEAR.search(when)
        if year and date(int(year.group(1)), 12, 31) < now.date() - max_age:
            return TEXTS.reviewed_long_ago.format(when=when)
        if "year ago" in when or "years ago" in when:
            return TEXTS.reviewed_long_ago.format(when=when)
        return None
    if ages and now - updated_at > max_age:
        return TEXTS.not_updated_since.format(updated=updated_at)
    return None


async def refresh(session: AsyncSession, now: datetime, settings: KnowledgeSettings) -> dict[str, int]:
    found = await session.execute(
        select(Document.doc_id, Document.source, Document.url, Document.body, Document.updated_at)
    )
    docs = [SignalDoc(**row._asdict()) for row in found]
    links = _links(docs)
    max_age = timedelta(days=settings.stale_after_days)
    stale = {
        doc.doc_id: reason
        for doc in docs
        if (doc.source == "bookstack" or doc.doc_id.startswith("gitea:file:"))
        and (
            reason := staleness(
                doc.body, doc.updated_at, now, ages=doc.source == "bookstack", max_age=max_age
            )
        )
    }
    await session.execute(delete(LinkRow))
    if links:
        rows = [
            {"from_doc": link.from_doc, "to_doc": link.to_doc, "disputes": link.disputes} for link in links
        ]
        await session.execute(insert(LinkRow), rows)
    inbound = select(func.count()).where(LinkRow.to_doc == Document.doc_id).scalar_subquery()
    await session.execute(update(Document).values(inbound_links=inbound))
    await session.execute(update(Document).values(stale=False, stale_reason=None))
    if stale:
        rows = [{"doc_id": doc_id, "stale": True, "stale_reason": reason} for doc_id, reason in stale.items()]
        await session.execute(update(Document), rows)
    disputes = sum(1 for link in links if link.disputes)
    return {"links": len(links), "disputes": disputes, "stale": len(stale)}


def _links(docs: list[SignalDoc]) -> list[Link]:
    by_url = {doc.url: doc.doc_id for doc in docs}
    links: list[Link] = []
    for doc in docs:
        if doc.source != "mattermost":
            continue
        disputes = dispute_line(doc.body) is not None
        targets = {by_url[url] for url in urls(doc.body) if url in by_url} - {doc.doc_id}
        links.extend(Link(doc.doc_id, target, disputes) for target in sorted(targets))
    return links
