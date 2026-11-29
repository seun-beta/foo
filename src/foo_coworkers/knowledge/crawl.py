"""Crawls (D-11): per source an identity crawl, then a full crawl (every item; what the source no
longer returns is deleted) or an incremental one (items changed since the last successful crawl
started). Then the denylist purge, signals and ownership graph run over everything. Each source
runs in its own transaction and records its run in another, so a failed crawl is on record."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

from foo_coworkers.db import Sessions
from foo_coworkers.denylist import Denylist
from foo_coworkers.knowledge import ownership, signals, store
from foo_coworkers.knowledge.connectors import Connector, Connectors
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.settings import Settings


async def crawl(
    sessions: Sessions, connectors: Connectors, embedder: Embedder, settings: Settings, *, full: bool
) -> dict[str, Any]:
    by_source = connectors.by_source()
    # Every source runs to the end and records its run, even when another fails.
    results = await asyncio.gather(
        *(
            crawl_source(sessions, connector, embedder, settings.denylist, full=full)
            for connector in by_source.values()
        ),
        return_exceptions=True,
    )
    errors = [result for result in results if isinstance(result, BaseException)]
    if errors:
        raise errors[0]
    report: dict[str, Any] = dict(zip(by_source, results, strict=True))
    now = datetime.now(UTC)
    async with sessions() as session, session.begin():
        await store.lock(session, store.DERIVED_LOCK)
        report["purged"] = await store.purge_denied(session, settings.denylist)
        report["signals"] = await signals.refresh(session, now, settings.knowledge)
        report["ownership_evidence"] = await ownership.rebuild(session, now, settings.ownership)
    return report


async def crawl_source(
    sessions: Sessions, connector: Connector, embedder: Embedder, denylist: Denylist, *, full: bool
) -> dict[str, Any]:
    source = connector.source
    async with sessions() as session, session.begin():
        since = None if full else await store.last_success(session, source)
        if not full and since is None:
            raise RuntimeError(f"no successful crawl of {source} yet: run a full crawl first")
        run_id = await store.start_run(session, source, "full" if full else "incremental", datetime.now(UTC))
    clock = time.monotonic()
    try:
        async with sessions() as session, session.begin():
            identity = await connector.identity()
            await store.replace_identity(session, source, identity)
            docs = [
                doc async for doc in connector.documents(since) if not denylist.blocks(source, doc.container)
            ]
            embedded = await store.upsert_documents(session, docs, embedder)
            deleted = await store.delete_missing(session, source, {doc.doc_id for doc in docs}) if full else 0
    except Exception as error:
        async with sessions() as session, session.begin():
            await store.finish_run(session, run_id, ok=False, stats={}, error=repr(error))
        raise
    stats = {
        "memberships": len(identity.memberships),
        "principals": len({principal for _, principal in identity.memberships}),
        "people": len({username for username, _ in identity.memberships}),
        "groups": len(identity.groups),
        "documents": len(docs),
        "embedded": embedded,
        "deleted": deleted,
        "seconds": round(time.monotonic() - clock, 1),
    }
    async with sessions() as session, session.begin():
        await store.finish_run(session, run_id, ok=True, stats=stats, error=None)
    return stats
