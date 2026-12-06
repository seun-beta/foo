from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select

from foo_coworkers import db
from foo_coworkers.knowledge import Knowledge, KnowledgeServices, ownership, signals
from foo_coworkers.knowledge.crawl import crawl, crawl_source
from foo_coworkers.knowledge.store import purge_denied
from foo_coworkers.models import Document, Group, Membership
from foo_coworkers.settings import Settings
from tests.conftest import scratch_database
from tests.knowledge.conftest import ALL, dm

LEGAL_PAGES = (
    select(func.count())
    .select_from(Document)
    .where(Document.source == "bookstack", Document.container == "legal")
)


async def test_full_crawl_covers_every_source(crawl_report: dict[str, Any]) -> None:
    for source in ("bookstack", "redmine", "gitea", "mattermost"):
        assert crawl_report[source]["documents"] > 0, source
        assert crawl_report[source]["memberships"] > 0, source
    assert crawl_report["signals"]["disputes"] > 0
    assert crawl_report["ownership_evidence"] > 0


async def test_incremental_after_full(
    crawled: Knowledge, services: KnowledgeServices, index_sessions: db.Sessions, scratch_settings: Settings
) -> None:
    await crawled.index.session.commit()
    report = await crawl(index_sessions, services.connectors, services.embedder, scratch_settings, full=False)
    assert all(report[source]["embedded"] == 0 for source in ("bookstack", "redmine", "gitea"))


async def test_incremental_refuses_without_a_full_crawl(
    services: KnowledgeServices, scratch_settings: Settings
) -> None:
    with scratch_database() as url:
        engine = db.engine(url)
        await db.create_schema(engine)
        with pytest.raises(RuntimeError, match="run a full crawl first"):
            await crawl_source(
                db.sessions(engine),
                services.connectors.bookstack,
                services.embedder,
                scratch_settings.denylist,
                full=False,
            )
        await engine.dispose()


async def test_restricted_content_is_never_indexed(crawled: Knowledge, scratch_settings: Settings) -> None:
    docs = list(await crawled.index.session.scalars(select(Document)))
    assert not [doc for doc in docs if scratch_settings.denylist.blocks(doc.source, doc.container)]
    containers = {(doc.source, doc.container) for doc in docs}
    for channel in ("payroll", "hr-cases", "security-private", "exec-private", "team-exec-staff"):
        assert ("mattermost", channel) not in containers
    assert ("bookstack", "people-ops-confidential") not in containers
    assert ("redmine", "security") not in containers and ("redmine", "people") not in containers
    # The confidential page's text appears nowhere.
    assert not [doc for doc in docs if "Case details live in the case system only" in doc.body]
    # Still indexed: a private channel that isn't restricted, and People Ops' open book.
    assert ("mattermost", "team-legal-ip") in containers and ("bookstack", "people-ops") in containers


async def test_tickets_carry_their_status(crawled: Knowledge) -> None:
    session = crawled.index.session
    with_status = select(Document.source).where(Document.status.is_not(None)).distinct()
    assert set(await session.scalars(with_status)) == {"redmine"}
    status = select(Document.status).where(Document.doc_id == "redmine:issue:20")
    assert await session.scalar(status) == "In Progress"  # as seeded


async def test_restricted_principals_are_never_recorded(crawled: Knowledge) -> None:
    session = crawled.index.session
    principals = set(await session.scalars(select(Membership.principal).distinct()))
    assert "redmine:project:security" not in principals
    assert "redmine:project:people" not in principals
    groups = set(await session.scalars(select(Group.name)))
    assert not groups & {"payroll", "hr-cases", "security-private", "exec-private", "team-exec-staff"}


async def test_people_ops_member_cannot_find_the_confidential_book(crawled: Knowledge) -> None:
    member = await crawled.index.session.scalar(
        select(Membership.username).where(Membership.principal == "bookstack:role:5").limit(1)
    )
    assert member is not None
    hits = await crawled.index.search("employee relations case procedure", ctx=dm(member), scope=ALL, limit=8)
    assert all(hit.container != "people-ops-confidential" for hit in hits)


async def test_purge_removes_newly_denied_content(
    crawled: Knowledge, services: KnowledgeServices, index_sessions: db.Sessions, scratch_settings: Settings
) -> None:
    denylist = scratch_settings.denylist
    stricter = replace(denylist, books=denylist.books | {"legal"})
    session = crawled.index.session
    before = await session.scalar(LEGAL_PAGES)
    assert before
    assert await purge_denied(session, stricter) == before
    await session.commit()
    await crawl_source(index_sessions, services.connectors.bookstack, services.embedder, denylist, full=True)
    # links to the purged pages went with them
    await signals.refresh(session, datetime.now(UTC), scratch_settings.knowledge)
    await ownership.rebuild(session, datetime.now(UTC), scratch_settings.ownership)
    await session.commit()
    assert await session.scalar(LEGAL_PAGES) == before
