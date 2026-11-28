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

from foo_coworkers.db import fetch_rows
from foo_coworkers.knowledge.store import Conn
from foo_coworkers.knowledge.texts import TEXTS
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


def refresh(conn: Conn, now: datetime, settings: KnowledgeSettings) -> dict[str, int]:
    docs = fetch_rows(
        conn, SignalDoc, "select doc_id, source, url, body, updated_at from knowledge.documents"
    )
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
    with conn.transaction():
        conn.execute("delete from knowledge.links")
        with conn.cursor().copy("copy knowledge.links (from_doc, to_doc, disputes) from stdin") as copy:
            for link in links:
                copy.write_row((link.from_doc, link.to_doc, link.disputes))
        conn.execute(
            "update knowledge.documents d set inbound_links ="
            " (select count(*) from knowledge.links l where l.to_doc = d.doc_id)"
        )
        conn.execute("update knowledge.documents set stale = false, stale_reason = null")
        for doc_id, reason in stale.items():
            conn.execute(
                "update knowledge.documents set stale = true, stale_reason = %s where doc_id = %s",
                (reason, doc_id),
            )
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
