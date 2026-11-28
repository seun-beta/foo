"""The sync worker (D-09): claims pending events per item, fetches the item's current
state from its source and re-indexes it, deletes it, or updates the memberships of a
permission or membership change. After a batch it recomputes the derived signals and the
ownership evidence, as a crawl does.

Temporary errors (network, HTTP 5xx and 429) retry with backoff; anything else goes to
the failed queue (``python -m foo_coworkers.sync replay``).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from foo_coworkers.knowledge import ownership, signals, store
from foo_coworkers.knowledge.clients import Clients
from foo_coworkers.knowledge.connectors.bookstack import BookStack
from foo_coworkers.knowledge.connectors.gitea import Gitea
from foo_coworkers.knowledge.connectors.mattermost import Mattermost
from foo_coworkers.knowledge.connectors.redmine import Redmine
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.knowledge.model import Doc
from foo_coworkers.knowledge.store import Conn
from foo_coworkers.settings import Settings
from foo_coworkers.sync import events
from foo_coworkers.sync.events import Claimed

log = logging.getLogger(__name__)

TEMPORARY_STATUS = {429} | set(range(500, 600))


@dataclass(frozen=True)
class Work:
    """What a handler needs: the knowledge connection, fresh connectors (their caches of
    users, channels and projects are read again for every batch) and the embedder."""

    conn: Conn
    bookstack: BookStack
    redmine: Redmine
    gitea: Gitea
    mattermost: Mattermost
    embedder: Embedder


def sync_doc(work: Work, doc_id: str, doc: Doc | None) -> None:
    """Index the item as it is now, or remove it when the source no longer has it."""
    if doc is None:
        store.delete_documents(work.conn, [doc_id])
    else:
        store.upsert_documents(work.conn, [doc], work.embedder)


def bookstack_page(work: Work, item_id: str) -> None:
    sync_doc(work, f"bookstack:page:{item_id}", work.bookstack.page(int(item_id)))


def bookstack_book(work: Work, book_slug: str) -> None:
    """A chapter or book changed (moved, deleted, renamed, permissions): every page the
    book has now, and every page indexed under it."""
    indexed = store.container_doc_ids(work.conn, "bookstack", book_slug)
    page_ids = set(work.bookstack.book_page_ids(book_slug)) | {
        int(doc_id.rsplit(":", 1)[1]) for doc_id in indexed
    }
    for page_id in sorted(page_ids):
        bookstack_page(work, str(page_id))


def bookstack_identity(work: Work, item_id: str) -> None:
    store.replace_identity(work.conn, "bookstack", work.bookstack.identity())


def redmine_issue(work: Work, item_id: str) -> None:
    """The issue, and its project's readers (Redmine has no membership webhooks)."""
    doc = work.redmine.issue(int(item_id))
    readers = work.redmine.project_readers(doc.container) if doc else None
    if readers is not None:
        store.replace_members(work.conn, *readers)
    sync_doc(work, f"redmine:issue:{item_id}", doc)


def gitea_repo(work: Work, name: str) -> None:
    """A push or repository event: the repo's files now; indexed files it no longer has
    leave the index (all of the repo's items if the repo is gone)."""
    indexed = store.container_doc_ids(work.conn, "gitea", name)
    docs = work.gitea.repo_files(name)
    if docs is None:
        store.delete_documents(work.conn, indexed)
        return
    store.upsert_documents(work.conn, docs, work.embedder)
    kept = {doc.doc_id for doc in docs}
    store.delete_documents(
        work.conn, [doc_id for doc_id in indexed if doc_id.startswith("gitea:file:") and doc_id not in kept]
    )


def gitea_pull(work: Work, item_id: str) -> None:
    name, number = item_id.rsplit(":", 1)
    sync_doc(work, f"gitea:pull:{item_id}", work.gitea.pull(name, int(number)))


def mattermost_thread(work: Work, root_id: str) -> None:
    sync_doc(work, f"mattermost:thread:{root_id}", work.mattermost.thread(root_id))


def mattermost_channel(work: Work, channel_id: str) -> None:
    members = work.mattermost.channel_members(channel_id)
    if members is not None:
        store.replace_members(work.conn, *members)


def mattermost_team(work: Work, team_id: str) -> None:
    store.replace_members(work.conn, *work.mattermost.team_members(team_id))


HANDLERS: dict[tuple[str, str], Callable[[Work, str], None]] = {
    ("bookstack", "page"): bookstack_page,
    ("bookstack", "book"): bookstack_book,
    ("bookstack", "identity"): bookstack_identity,
    ("redmine", "issue"): redmine_issue,
    ("gitea", "repo"): gitea_repo,
    ("gitea", "pull"): gitea_pull,
    ("mattermost", "thread"): mattermost_thread,
    ("mattermost", "channel"): mattermost_channel,
    ("mattermost", "team"): mattermost_team,
}
"""(source, item type) -> how to bring that item up to date."""


def is_temporary(error: Exception) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in TEMPORARY_STATUS
    return isinstance(error, httpx.TransportError)


def handle(claim_conn: Conn, work: Work, claimed: Claimed, settings: Settings) -> bool:
    """Bring one item up to date; True if it was."""
    item = claimed.item
    try:
        HANDLERS[(item.source, item.item_type)](work, item.item_id)
    except Exception as error:
        status = events.retry_or_fail(claim_conn, claimed, repr(error), is_temporary(error), settings.sync)
        log.warning("%s %s %s: %r -> %s", item.source, item.item_type, item.item_id, error, status)
        return False
    events.finish(claim_conn, claimed)
    return True


def new_work(conn: Conn, clients: Clients, embedder: Embedder) -> Work:
    return Work(conn, BookStack(clients), Redmine(clients), Gitea(clients), Mattermost(clients), embedder)


def drain(claim_conn: Conn, work: Work, settings: Settings) -> int:
    """Handle every due item; returns how many were brought up to date."""
    done = 0
    while True:
        with claim_conn.transaction():
            claimed = events.claim(claim_conn)
            if claimed is None:
                return done
            done += handle(claim_conn, work, claimed, settings)


def run_batch(claim_conn: Conn, conn: Conn, clients: Clients, embedder: Embedder, settings: Settings) -> int:
    started = time.monotonic()
    done = drain(claim_conn, new_work(conn, clients, embedder), settings)
    if done:
        now = datetime.now(UTC)
        signals.refresh(conn, now, settings.knowledge)
        ownership.rebuild(conn, now, settings.ownership)
        log.info("synced %d item(s) in %.1fs", done, time.monotonic() - started)
    return done


def run(
    claim_conn: Conn, conn: Conn, clients: Clients, embedder: Embedder, settings: Settings, once: bool
) -> None:
    while True:
        run_batch(claim_conn, conn, clients, embedder, settings)
        if once:
            return
        time.sleep(settings.sync.worker_poll_seconds)
