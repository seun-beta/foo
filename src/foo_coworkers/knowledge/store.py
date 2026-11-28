"""Writes to the ``knowledge`` schema: documents and chunks, memberships, groups,
deletes, the denylist purge and crawl runs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge.denylist import is_denied
from foo_coworkers.knowledge.embed import Embedder, chunk
from foo_coworkers.knowledge.model import Doc, Identity
from foo_coworkers.settings import Settings

Conn = psycopg.Connection[Any]

PRINCIPAL_PREFIX: dict[Source, str] = {
    "bookstack": "bookstack:",
    "redmine": "redmine:",
    "gitea": "gitea:",
    "mattermost": "mm:",
}


def upsert_documents(conn: Conn, docs: list[Doc], embedder: Embedder) -> int:
    """Insert or update ``docs``; re-chunk and re-embed only those whose title or body
    changed. Returns how many were (re-)embedded."""
    ids = [d.doc_id for d in docs]
    rows = conn.execute(
        "select doc_id, title, body from knowledge.documents where doc_id = any(%s::text[])", (ids,)
    ).fetchall()
    existing = {r[0]: (r[1], r[2]) for r in rows}
    changed = [d for d in docs if existing.get(d.doc_id) != (d.title, d.body)]
    pieces = [(d.doc_id, n, text) for d in changed for n, text in enumerate(chunk(d.title, d.body))]
    vectors = embedder.passages([text for _, _, text in pieces])
    with conn.transaction():
        for d in docs:
            conn.execute(
                "insert into knowledge.documents (doc_id, source, container, url, title, body,"
                " updated_at, owner, visibility) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
                " on conflict (doc_id) do update set source = excluded.source,"
                " container = excluded.container, url = excluded.url, title = excluded.title,"
                " body = excluded.body, updated_at = excluded.updated_at, owner = excluded.owner,"
                " visibility = excluded.visibility, indexed_at = now()",
                (
                    d.doc_id,
                    d.source,
                    d.container,
                    d.url,
                    d.title,
                    d.body,
                    d.updated_at,
                    d.owner,
                    sorted(d.visibility),
                ),
            )
        conn.execute(
            "delete from knowledge.chunks where doc_id = any(%s::text[])", ([d.doc_id for d in changed],)
        )
        with conn.cursor().copy("copy knowledge.chunks (doc_id, n, text, embedding) from stdin") as copy:
            for (doc_id, n, text), vector in zip(pieces, vectors, strict=True):
                copy.write_row((doc_id, n, text, "[" + ",".join(map(str, vector.tolist())) + "]"))
    return len(changed)


def delete_missing(conn: Conn, source: Source, seen: set[str]) -> int:
    """Full-crawl cleanup: remove this source's documents the crawl didn't return."""
    with conn.transaction():
        cur = conn.execute(
            "delete from knowledge.documents where source = %s and not (doc_id = any(%s::text[]))",
            (source, list(seen)),
        )
    return cur.rowcount


def delete_document(conn: Conn, doc_id: str) -> None:
    with conn.transaction():
        conn.execute("delete from knowledge.documents where doc_id = %s", (doc_id,))


def purge_denied(conn: Conn, settings: Settings) -> int:
    """Remove anything that matches the denylist now (it may have changed)."""
    rows = conn.execute("select doc_id, source, container from knowledge.documents").fetchall()
    denied = [r[0] for r in rows if is_denied(settings, r[1], r[2])]
    with conn.transaction():
        conn.execute("delete from knowledge.documents where doc_id = any(%s::text[])", (denied,))
    return len(denied)


def replace_identity(conn: Conn, source: Source, identity: Identity) -> None:
    """Replace this source's memberships and groups with the identity crawl's result."""
    with conn.transaction():
        conn.execute(
            "delete from knowledge.memberships where principal like %s", (PRINCIPAL_PREFIX[source] + "%",)
        )
        with conn.cursor().copy("copy knowledge.memberships (username, principal) from stdin") as copy:
            for row in sorted(identity.memberships):
                copy.write_row(row)
        conn.execute("delete from knowledge.groups where source = %s", (source,))
        with conn.cursor().copy("copy knowledge.groups (source, name) from stdin") as copy:
            for name in sorted(identity.groups):
                copy.write_row((source, name))


def start_run(conn: Conn, source: Source, kind: str, started_at: datetime) -> int:
    with conn.transaction():
        row = conn.execute(
            "insert into knowledge.crawl_runs (source, kind, started_at) values (%s, %s, %s) returning id",
            (source, kind, started_at),
        ).fetchone()
    assert row is not None
    return int(row[0])


def finish_run(conn: Conn, run_id: int, *, ok: bool, stats: dict[str, Any], error: str | None) -> None:
    with conn.transaction():
        conn.execute(
            "update knowledge.crawl_runs set finished_at = now(), ok = %s, stats = %s, error = %s"
            " where id = %s",
            (ok, Jsonb(stats), error, run_id),
        )


def last_success(conn: Conn, source: Source) -> datetime | None:
    """Start time of the last successful crawl of ``source`` (any kind)."""
    row = conn.execute(
        "select max(started_at) from knowledge.crawl_runs where source = %s and ok", (source,)
    ).fetchone()
    return row[0] if row else None
