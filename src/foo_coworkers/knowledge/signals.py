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
from datetime import date, datetime, timedelta
from typing import Any

from foo_coworkers.knowledge.store import Conn
from foo_coworkers.settings import KnowledgeSettings

URL = re.compile(r"https?://[^\s)\]>|]+")
DISPUTE = re.compile(
    r"is gone|is from 20\d\d|out of date|outdated|is useless|still right\?|decommissioned"
    r"|doesn't exist|does not exist|says something else|no longer",
    re.IGNORECASE,
)
REVIEW = re.compile(r"last (?:full )?review(?:ed)?:?\s*([^.\n*]+)", re.IGNORECASE)
YEAR = re.compile(r"\b(20\d\d)\b")


def urls(text: str) -> set[str]:
    return {u.rstrip(".,:;") for u in URL.findall(text)}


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
            return f"last reviewed {when}"
        if "year ago" in when or "years ago" in when:
            return f"last reviewed {when}"
        return None
    if ages and now - updated_at > max_age:
        return f"not updated since {updated_at:%Y-%m-%d}"
    return None


def refresh(conn: Conn, now: datetime, settings: KnowledgeSettings) -> dict[str, int]:
    docs = conn.execute("select doc_id, source, url, body, updated_at from knowledge.documents").fetchall()
    links = _links(docs)
    max_age = timedelta(days=settings.stale_after_days)
    stale = {
        d[0]: reason
        for d in docs
        if (d[1] == "bookstack" or d[0].startswith("gitea:file:"))
        and (reason := staleness(d[3], d[4], now, ages=d[1] == "bookstack", max_age=max_age))
    }
    with conn.transaction():
        conn.execute("delete from knowledge.links")
        with conn.cursor().copy("copy knowledge.links (from_doc, to_doc, disputes) from stdin") as copy:
            for row in links:
                copy.write_row(row)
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
    return {"links": len(links), "disputes": sum(1 for r in links if r[2]), "stale": len(stale)}


def _links(docs: list[Any]) -> list[tuple[str, str, bool]]:
    by_url = {d[2]: d[0] for d in docs}
    rows: list[tuple[str, str, bool]] = []
    for doc_id, source, _, body, _ in docs:
        if source != "mattermost":
            continue
        disputes = dispute_line(body) is not None
        targets = {by_url[u] for u in urls(body) if u in by_url} - {doc_id}
        rows.extend((doc_id, target, disputes) for target in sorted(targets))
    return rows
