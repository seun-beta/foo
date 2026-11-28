"""Writes to the ``knowledge`` schema: documents and chunks, memberships, groups,
deletes, the denylist purge and crawl runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.contracts import Source
from foo_coworkers.denylist import Denylist
from foo_coworkers.knowledge.embed import Embedder, chunk
from foo_coworkers.knowledge.model import Doc, Identity
from foo_coworkers.models import Chunk, CrawlRun, Document, Group, Membership

PRINCIPAL_PREFIX: dict[Source, str] = {
    "bookstack": "bookstack:",
    "redmine": "redmine:",
    "gitea": "gitea:",
    "mattermost": "mm:",
}
DERIVED_LOCK = "knowledge-derived"  # one transaction at a time rewrites links and ownership evidence
DOC_COLUMNS = ("source", "container", "url", "title", "body", "updated_at", "owner", "visibility")


@dataclass(frozen=True)
class Piece:
    """One chunk of a document, before it is embedded."""

    doc_id: str
    number: int  # the chunk's position in the document (column ``n``)
    text: str


def _doc_row(doc: Doc) -> dict[str, Any]:
    return {
        "doc_id": doc.doc_id,
        "source": doc.source,
        "container": doc.container,
        "url": doc.url,
        "title": doc.title,
        "body": doc.body,
        "updated_at": doc.updated_at,
        "owner": doc.owner,
        "visibility": sorted(doc.visibility),
    }


async def lock(session: AsyncSession, key: str) -> None:
    """A transaction-scoped advisory lock: transactions taking the same key wait for each other."""
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))


async def upsert_documents(session: AsyncSession, docs: list[Doc], embedder: Embedder) -> int:
    """Insert or update ``docs``; re-chunk and re-embed only those whose title or body
    changed. A doc older than the stored one is skipped: older data never overwrites
    newer (a crawl and the sync task may fetch the same item, D-09). Returns how many
    were (re-)embedded."""
    if not docs:
        return 0
    stored = (
        await session.execute(
            select(Document.doc_id, Document.title, Document.body, Document.updated_at).where(
                Document.doc_id.in_([doc.doc_id for doc in docs])
            )
        )
    ).all()
    stored_at = {row.doc_id: row.updated_at for row in stored}
    docs = [doc for doc in docs if doc.doc_id not in stored_at or doc.updated_at >= stored_at[doc.doc_id]]
    existing = {row.doc_id: (row.title, row.body) for row in stored}
    changed = [doc for doc in docs if existing.get(doc.doc_id) != (doc.title, doc.body)]
    pieces = [
        Piece(doc.doc_id, number, text)
        for doc in changed
        for number, text in enumerate(chunk(doc.title, doc.body, embedder.chunk_chars))
    ]
    vectors = await embedder.passages([piece.text for piece in pieces])
    if docs:
        upsert = pg_insert(Document)
        upsert = upsert.on_conflict_do_update(
            index_elements=[Document.doc_id],
            set_={**{column: upsert.excluded[column] for column in DOC_COLUMNS}, "indexed_at": func.now()},
        )
        await session.execute(upsert, [_doc_row(doc) for doc in docs])
    await session.execute(delete(Chunk).where(Chunk.doc_id.in_([doc.doc_id for doc in changed])))
    if pieces:
        rows = [
            {"doc_id": piece.doc_id, "n": piece.number, "text": piece.text, "embedding": vector}
            for piece, vector in zip(pieces, vectors, strict=True)
        ]
        await session.execute(insert(Chunk), rows)
    return len(changed)


async def delete_missing(session: AsyncSession, source: Source, seen: set[str]) -> int:
    """Full-crawl cleanup: remove this source's documents the crawl didn't return."""
    result = await session.execute(
        delete(Document).where(Document.source == source, Document.doc_id.not_in(seen))
    )
    return int(result.rowcount)  # type: ignore[attr-defined]  # CursorResult of a DELETE


async def delete_documents(session: AsyncSession, doc_ids: list[str]) -> int:
    result = await session.execute(delete(Document).where(Document.doc_id.in_(doc_ids)))
    return int(result.rowcount)  # type: ignore[attr-defined]  # CursorResult of a DELETE


async def container_doc_ids(session: AsyncSession, source: Source, container: str) -> list[str]:
    found = await session.scalars(
        select(Document.doc_id)
        .where(Document.source == source, Document.container == container)
        .order_by(Document.doc_id)
    )
    return list(found)


async def replace_members(session: AsyncSession, principal: str, usernames: set[str]) -> None:
    """Replace who holds one principal (a membership event, D-12)."""
    await session.execute(delete(Membership).where(Membership.principal == principal))
    if usernames:
        rows = [{"username": username, "principal": principal} for username in sorted(usernames)]
        await session.execute(insert(Membership), rows)


async def purge_denied(session: AsyncSession, denylist: Denylist) -> int:
    """Remove anything that matches the denylist now (it may have changed)."""
    rows = (await session.execute(select(Document.doc_id, Document.source, Document.container))).all()
    denied = [row.doc_id for row in rows if denylist.blocks(row.source, row.container)]
    await session.execute(delete(Document).where(Document.doc_id.in_(denied)))
    return len(denied)


async def replace_identity(session: AsyncSession, source: Source, identity: Identity) -> None:
    """Replace this source's memberships and groups with the identity crawl's result."""
    await session.execute(delete(Membership).where(Membership.principal.startswith(PRINCIPAL_PREFIX[source])))
    if identity.memberships:
        rows = [
            {"username": username, "principal": principal}
            for username, principal in sorted(identity.memberships)
        ]
        await session.execute(insert(Membership), rows)
    await session.execute(delete(Group).where(Group.source == source))
    if identity.groups:
        await session.execute(
            insert(Group), [{"source": source, "name": name} for name in sorted(identity.groups)]
        )


async def start_run(session: AsyncSession, source: Source, kind: str, started_at: datetime) -> int:
    run = CrawlRun(source=source, kind=kind, started_at=started_at)
    session.add(run)
    await session.flush()
    return run.id


async def finish_run(
    session: AsyncSession, run_id: int, *, ok: bool, stats: dict[str, Any], error: str | None
) -> None:
    await session.execute(
        update(CrawlRun)
        .where(CrawlRun.id == run_id)
        .values(finished_at=func.now(), ok=ok, stats=stats, error=error)
    )


async def last_success(session: AsyncSession, source: Source) -> datetime | None:
    """Start time of the last successful crawl of ``source`` (any kind)."""
    started: datetime | None = await session.scalar(
        select(func.max(CrawlRun.started_at)).where(CrawlRun.source == source, CrawlRun.ok.is_(True))
    )
    return started
