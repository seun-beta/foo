"""Crawls (D-11). Each source runs its identity crawl, then a full or incremental
content crawl; afterwards the denylist purge and the derived signals and ownership
graph run over everything.

- Full: every item; anything the source no longer returns is deleted (cleanup).
- Incremental: items changed since the last *successful* crawl of that source
  started. Refuses if there has never been one (run a full crawl first).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge import ownership, signals, store
from foo_coworkers.knowledge.connectors import Connector
from foo_coworkers.knowledge.denylist import is_denied
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.knowledge.store import Conn
from foo_coworkers.settings import Settings


def crawl(
    conn: Conn, connectors: dict[Source, Connector], embedder: Embedder, settings: Settings, *, full: bool
) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for source, connector in connectors.items():
        report[source] = crawl_source(conn, connector, embedder, settings, full=full)
    now = datetime.now(UTC)
    report["purged"] = store.purge_denied(conn, settings)
    report["signals"] = signals.refresh(conn, now)
    report["ownership_evidence"] = ownership.rebuild(conn, now)
    return report


def crawl_source(
    conn: Conn, connector: Connector, embedder: Embedder, settings: Settings, *, full: bool
) -> dict[str, Any]:
    source = connector.source
    since = None if full else store.last_success(conn, source)
    if not full and since is None:
        raise RuntimeError(f"no successful crawl of {source} yet: run a full crawl first")
    started = datetime.now(UTC)
    run_id = store.start_run(conn, source, "full" if full else "incremental", started)
    clock = time.monotonic()
    try:
        identity = connector.identity()
        store.replace_identity(conn, source, identity)
        docs = [d for d in connector.documents(since) if not is_denied(settings, source, d.container)]
        embedded = store.upsert_documents(conn, docs, embedder)
        deleted = store.delete_missing(conn, source, {d.doc_id for d in docs}) if full else 0
    except Exception as error:
        store.finish_run(conn, run_id, ok=False, stats={}, error=repr(error))
        raise
    stats = {
        "memberships": len(identity.memberships),
        "principals": len({p for _, p in identity.memberships}),
        "people": len({u for u, _ in identity.memberships}),
        "groups": len(identity.groups),
        "documents": len(docs),
        "embedded": embedded,
        "deleted": deleted,
        "seconds": round(time.monotonic() - clock, 1),
    }
    store.finish_run(conn, run_id, ok=True, stats=stats, error=None)
    return stats
