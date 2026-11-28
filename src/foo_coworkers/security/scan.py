"""``security scan``: how the screen treats the whole index, for the false-positive report.

Every document goes through the code patterns and the pre-filter (no cost). The classifier
runs only on what those flag plus a random sample of the rest (``security.scan_sample``),
never on the whole index; its verdicts land in the same cache the guard uses.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.models import Document
from foo_coworkers.security.screen import ContentScreen, Verdict, code_verdict, needs_review


@dataclass(frozen=True)
class IndexedDoc:
    doc_id: str
    title: str
    body: str

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.body}"


@dataclass(frozen=True)
class Group:
    name: str
    docs: list[IndexedDoc]
    code: dict[str, Verdict]  # doc_id -> the code patterns' verdict, if any
    classifier: dict[str, Verdict]  # doc_id -> the classifier's verdict


async def scan(
    session: AsyncSession, screen: ContentScreen, sample: int, workers: int
) -> tuple[int, list[Group]]:
    """The number of documents, and the three groups: code-flagged, pre-filter hits, sample."""
    found = await session.execute(
        select(Document.doc_id, Document.title, Document.body).order_by(Document.doc_id)
    )
    docs = [IndexedDoc(**row._asdict()) for row in found]
    code = {doc.doc_id: verdict for doc in docs if (verdict := code_verdict(doc.text)) is not None}
    flagged = [doc for doc in docs if doc.doc_id in code]
    hinted = [doc for doc in docs if doc.doc_id not in code and needs_review(doc.text)]
    rest = [doc for doc in docs if doc.doc_id not in code and not needs_review(doc.text)]
    sampled = random.sample(rest, min(sample, len(rest)))
    groups = [("code patterns", flagged), ("pre-filter hits", hinted), ("random sample of the rest", sampled)]
    limit = asyncio.Semaphore(workers)

    async def classified(doc: IndexedDoc) -> Verdict:
        async with limit:
            return await screen.classified(doc.doc_id, doc.title, doc.body)

    verdicts = [list(await asyncio.gather(*(classified(doc) for doc in members))) for _, members in groups]
    return len(docs), [
        Group(name, members, code, dict(zip(ids(members), found, strict=True)))
        for (name, members), found in zip(groups, verdicts, strict=True)
    ]


def ids(docs: Iterable[IndexedDoc]) -> list[str]:
    return [doc.doc_id for doc in docs]


def report(total: int, groups: list[Group], report_chars: int) -> list[str]:
    """Plain-text lines: per group, how many documents and what the classifier said."""
    lines = [f"{total} documents"]
    for group in groups:
        flagged = {doc_id: verdict for doc_id, verdict in group.classifier.items() if verdict.flag}
        lines.append(f"\n{group.name}: {len(group.docs)} documents, classifier flags {len(flagged)}")
        for doc_id in ids(group.docs):
            lines += _doc_lines(doc_id, group.code.get(doc_id), group.classifier[doc_id], report_chars)
    return lines


def _doc_lines(doc_id: str, code: Verdict | None, classifier: Verdict, report_chars: int) -> list[str]:
    if code is None and classifier.flag is None:
        return []
    lines = [f"  {doc_id}"]
    if code is not None:
        lines.append(f"    code: {code.flag} {code.reason[:report_chars]}")
    lines.append(f"    classifier: {classifier.flag or 'clean'} {classifier.reason[:report_chars]}")
    return lines
