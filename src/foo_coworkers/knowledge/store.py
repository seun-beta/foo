"""Writes to the ``knowledge`` schema: documents and chunks, memberships, groups,
deletes, the denylist purge and crawl runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from foo_coworkers.contracts import Source
from foo_coworkers.db import fetch_rows, fetch_value, fetch_values
from foo_coworkers.denylist import Denylist
from foo_coworkers.knowledge.embed import Embedder, chunk
from foo_coworkers.knowledge.model import Doc, Identity

Conn = psycopg.Connection[Any]

PRINCIPAL_PREFIX: dict[Source, str] = {
    "bookstack": "bookstack:",
    "redmine": "redmine:",
    "gitea": "gitea:",
    "mattermost": "mm:",
}


@dataclass(frozen=True)
class StoredText:
    doc_id: str
    title: str
    body: str
    updated_at: datetime


@dataclass(frozen=True)
class Located:
    doc_id: str
    source: Source
    container: str


@dataclass(frozen=True)
class Piece:
    """One chunk of a document, before it is embedded."""

    doc_id: str
    number: int  # the chunk's position in the document (column ``n``)
    text: str


def upsert_documents(conn: Conn, docs: list[Doc], embedder: Embedder) -> int:
    """Insert or update ``docs``; re-chunk and re-embed only those whose title or body
    changed. A doc older than the stored one is skipped: older data never overwrites
    newer (a crawl and the sync worker may fetch the same item, D-09). Returns how many
    were (re-)embedded."""
    ids = [doc.doc_id for doc in docs]
    stored = fetch_rows(
        conn,
        StoredText,
        "select doc_id, title, body, updated_at from knowledge.documents where doc_id = any(%s::text[])",
        (ids,),
    )
    stored_at = {row.doc_id: row.updated_at for row in stored}
    docs = [doc for doc in docs if doc.doc_id not in stored_at or doc.updated_at >= stored_at[doc.doc_id]]
    existing = {row.doc_id: (row.title, row.body) for row in stored}
    changed = [doc for doc in docs if existing.get(doc.doc_id) != (doc.title, doc.body)]
    pieces = [
        Piece(doc.doc_id, number, text)
        for doc in changed
        for number, text in enumerate(chunk(doc.title, doc.body, embedder.chunk_chars))
    ]
    vectors = embedder.passages([piece.text for piece in pieces])
    with conn.transaction():
        for doc in docs:
            conn.execute(
                "insert into knowledge.documents (doc_id, source, container, url, title, body,"
                " updated_at, owner, visibility) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
                " on conflict (doc_id) do update set source = excluded.source,"
                " container = excluded.container, url = excluded.url, title = excluded.title,"
                " body = excluded.body, updated_at = excluded.updated_at, owner = excluded.owner,"
                " visibility = excluded.visibility, indexed_at = now()",
                (
                    doc.doc_id,
                    doc.source,
                    doc.container,
                    doc.url,
                    doc.title,
                    doc.body,
                    doc.updated_at,
                    doc.owner,
                    sorted(doc.visibility),
                ),
            )
        conn.execute(
            "delete from knowledge.chunks where doc_id = any(%s::text[])", ([doc.doc_id for doc in changed],)
        )
        with conn.cursor().copy("copy knowledge.chunks (doc_id, n, text, embedding) from stdin") as copy:
            for piece, vector in zip(pieces, vectors, strict=True):
                embedding = "[" + ",".join(map(str, vector.tolist())) + "]"
                copy.write_row((piece.doc_id, piece.number, piece.text, embedding))
    return len(changed)


def delete_missing(conn: Conn, source: Source, seen: set[str]) -> int:
    """Full-crawl cleanup: remove this source's documents the crawl didn't return."""
    with conn.transaction():
        deleted = conn.execute(
            "delete from knowledge.documents where source = %s and not (doc_id = any(%s::text[]))",
            (source, list(seen)),
        )
    return deleted.rowcount


def delete_document(conn: Conn, doc_id: str) -> None:
    with conn.transaction():
        conn.execute("delete from knowledge.documents where doc_id = %s", (doc_id,))


def delete_documents(conn: Conn, doc_ids: list[str]) -> int:
    with conn.transaction():
        deleted = conn.execute("delete from knowledge.documents where doc_id = any(%s::text[])", (doc_ids,))
    return deleted.rowcount


def container_doc_ids(conn: Conn, source: Source, container: str) -> list[str]:
    return fetch_values(
        conn,
        "select doc_id from knowledge.documents where source = %s and container = %s order by doc_id",
        (source, container),
    )


def replace_members(conn: Conn, principal: str, usernames: set[str]) -> None:
    """Replace who holds one principal (a membership event, D-12)."""
    with conn.transaction():
        conn.execute("delete from knowledge.memberships where principal = %s", (principal,))
        with conn.cursor().copy("copy knowledge.memberships (username, principal) from stdin") as copy:
            for username in sorted(usernames):
                copy.write_row((username, principal))


def purge_denied(conn: Conn, denylist: Denylist) -> int:
    """Remove anything that matches the denylist now (it may have changed)."""
    rows = fetch_rows(conn, Located, "select doc_id, source, container from knowledge.documents")
    denied = [row.doc_id for row in rows if denylist.blocks(row.source, row.container)]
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
            for membership in sorted(identity.memberships):
                copy.write_row(membership)
        conn.execute("delete from knowledge.groups where source = %s", (source,))
        with conn.cursor().copy("copy knowledge.groups (source, name) from stdin") as copy:
            for name in sorted(identity.groups):
                copy.write_row((source, name))


def start_run(conn: Conn, source: Source, kind: str, started_at: datetime) -> int:
    with conn.transaction():
        run_id = fetch_value(
            conn,
            "insert into knowledge.crawl_runs (source, kind, started_at) values (%s, %s, %s) returning id",
            (source, kind, started_at),
        )
    return int(run_id)


def finish_run(conn: Conn, run_id: int, *, ok: bool, stats: dict[str, Any], error: str | None) -> None:
    with conn.transaction():
        conn.execute(
            "update knowledge.crawl_runs set finished_at = now(), ok = %s, stats = %s, error = %s"
            " where id = %s",
            (ok, Jsonb(stats), error, run_id),
        )


def last_success(conn: Conn, source: Source) -> datetime | None:
    """Start time of the last successful crawl of ``source`` (any kind)."""
    started: datetime | None = fetch_value(
        conn, "select max(started_at) from knowledge.crawl_runs where source = %s and ok", (source,)
    )
    return started
