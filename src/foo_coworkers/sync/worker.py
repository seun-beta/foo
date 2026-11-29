"""Bring one changed item up to date (D-09), as the ``sync_item`` Celery task (D-64): fetch
the item's current state from its source and re-index it, delete it, or update the
memberships of a permission or membership change; then recompute the derived signals and
the ownership evidence, as a crawl does.

Temporary errors (network, HTTP 5xx and 429) are retried by the task with backoff; any
other error fails the task (Celery logs it).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.knowledge import ownership, signals, store
from foo_coworkers.knowledge.connectors import Connectors
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.knowledge.model import Doc
from foo_coworkers.observability import tracing
from foo_coworkers.services import Services

log = logging.getLogger(__name__)

TEMPORARY_STATUS = {429} | set(range(500, 600))


@dataclass(frozen=True)
class Work:
    """What a handler needs: the session, fresh connectors (their caches of users, channels
    and projects are read again for every task) and the embedder."""

    session: AsyncSession
    connectors: Connectors
    embedder: Embedder


async def sync_doc(work: Work, doc_id: str, doc: Doc | None) -> None:
    """Index the item as it is now, or remove it when the source no longer has it."""
    if doc is None:
        await store.delete_documents(work.session, [doc_id])
    else:
        await store.upsert_documents(work.session, [doc], work.embedder)


async def bookstack_page(work: Work, item_id: str) -> None:
    await sync_doc(work, f"bookstack:page:{item_id}", await work.connectors.bookstack.page(int(item_id)))


async def bookstack_book(work: Work, book_slug: str) -> None:
    """A chapter or book changed (moved, deleted, renamed, permissions): every page the
    book has now, and every page indexed under it."""
    indexed = await store.container_doc_ids(work.session, "bookstack", book_slug)
    page_ids = set(await work.connectors.bookstack.book_page_ids(book_slug)) | {
        int(doc_id.rsplit(":", 1)[1]) for doc_id in indexed
    }
    for page_id in sorted(page_ids):
        await bookstack_page(work, str(page_id))


async def bookstack_identity(work: Work, item_id: str) -> None:
    await store.replace_identity(work.session, "bookstack", await work.connectors.bookstack.identity())


async def redmine_issue(work: Work, item_id: str) -> None:
    """The issue, and its project's readers (Redmine has no membership webhooks)."""
    doc = await work.connectors.redmine.issue(int(item_id))
    readers = await work.connectors.redmine.project_readers(doc.container) if doc else None
    if readers is not None:
        await store.replace_members(work.session, *readers)
    await sync_doc(work, f"redmine:issue:{item_id}", doc)


async def gitea_repo(work: Work, name: str) -> None:
    """A push or repository event: the repo's files now; indexed files it no longer has
    leave the index (all of the repo's items if the repo is gone)."""
    indexed = await store.container_doc_ids(work.session, "gitea", name)
    docs = await work.connectors.gitea.repo_files(name)
    if docs is None:
        await store.delete_documents(work.session, indexed)
        return
    await store.upsert_documents(work.session, docs, work.embedder)
    kept = {doc.doc_id for doc in docs}
    gone = [doc_id for doc_id in indexed if doc_id.startswith("gitea:file:") and doc_id not in kept]
    await store.delete_documents(work.session, gone)


async def gitea_pull(work: Work, item_id: str) -> None:
    name, number = item_id.rsplit(":", 1)
    await sync_doc(work, f"gitea:pull:{item_id}", await work.connectors.gitea.pull(name, int(number)))


async def mattermost_thread(work: Work, root_id: str) -> None:
    await sync_doc(work, f"mattermost:thread:{root_id}", await work.connectors.mattermost.thread(root_id))


async def mattermost_channel(work: Work, channel_id: str) -> None:
    members = await work.connectors.mattermost.channel_members(channel_id)
    if members is not None:
        await store.replace_members(work.session, *members)


async def mattermost_team(work: Work, team_id: str) -> None:
    await store.replace_members(work.session, *await work.connectors.mattermost.team_members(team_id))


HANDLERS: dict[tuple[str, str], Callable[[Work, str], Awaitable[None]]] = {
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


async def sync_item(services: Services, source: str, item_type: str, item_id: str) -> None:
    connectors = Connectors(services.knowledge.clients)
    item = {"source": source, "item_type": item_type, "item_id": item_id}
    with tracing.span("sync-item", input=item):
        with tracing.span("update-index", input=item):
            async with services.sessions() as session, session.begin():
                await store.lock(session, f"{source}|{item_type}|{item_id}")
                await HANDLERS[(source, item_type)](Work(session, connectors, services.knowledge.embedder), item_id)
        settings = services.settings
        with tracing.span("refresh-signals-and-ownership"):
            async with services.sessions() as session, session.begin():
                await store.lock(session, store.DERIVED_LOCK)
                now = datetime.now(UTC)
                await signals.refresh(session, now, settings.knowledge)
                await ownership.rebuild(session, now, settings.ownership)
    log.info("synced %s %s %s", source, item_type, item_id)
